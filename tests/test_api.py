from hashlib import sha256
from io import BytesIO
import re
from zipfile import ZipFile

from docx import Document
from docx.oxml.ns import qn
from fastapi.testclient import TestClient
import pytest

from app.main import create_app


@pytest.fixture
def local_client(tmp_path, monkeypatch):
    families = {name.casefold(): name for name in ("Arial", "Noto Sans SC", "Times New Roman", "Wingdings", "宋体", "黑体")}
    monkeypatch.setattr("app.api.routes.installed_font_families", lambda: families)
    monkeypatch.setattr("app.api.routes.preferred_font_families",
                        lambda: ({"noto sans sc", "宋体", "黑体"}, {"arial", "times new roman"}))
    app = create_app(temp_dir=tmp_path)
    with TestClient(app, base_url="http://127.0.0.1:9876") as client:
        index = client.get("/")
        token = re.search(r'name="docxwash-token" content="([0-9a-f]+)"', index.text).group(1)
        client.headers["X-DocxWash-Token"] = token
        yield client, app.state.jobs
    assert not app.state.jobs.root.exists()


def upload(client, *paths):
    return client.post("/api/inspect", files=[
        ("files", (path.name, path.read_bytes(), "application/octet-stream")) for path in paths
    ])


def test_offline_assets_and_request_protection(local_client):
    client, _ = local_client
    index = client.get("/")
    paths = set(re.findall(r'(?:href|src)="(/static/[^"#]+)', index.text))
    assert paths == {"/static/css/ios-theme.css", "/static/js/app.js", "/static/icons.svg", "/static/mark.svg"}
    assert all(client.get(path).status_code == 200 for path in paths)
    assert 'accept=".doc,.docx"' in index.text
    assert 'id="presets"' not in index.text and 'id="scan-empty"' not in index.text
    config = client.get("/api/config").json()
    assert set(config) == {"rules", "font_families", "font_choices", "max_files", "max_upload_bytes"}
    assert config["font_families"] == ["Arial", "Noto Sans SC", "Times New Roman", "Wingdings", "宋体", "黑体"]
    assert config["font_choices"] == {
        "east_asia_font": ["宋体", "Noto Sans SC", "黑体", "Arial", "Times New Roman", "Wingdings"],
        "western_font": ["Times New Roman", "Arial", "Noto Sans SC", "Wingdings", "宋体", "黑体"],
    }
    assert config["rules"]["fonts"] is True
    assert {"pdf_runs", "unwrap_lines", "min_line_width"}.isdisjoint(config["rules"])
    assert client.get("/docs").status_code == 404
    assert client.get("/api/config", headers={"Host": "rebinding.invalid"}).status_code == 403
    assert client.post("/api/cleanup", json={}, headers={"Origin": "https://cross-site.invalid"}).status_code == 403
    assert client.post("/api/cleanup", json={}, headers={"X-DocxWash-Token": ""}).status_code == 403
    assert client.post("/api/pulse").status_code == 204
    assert index.headers["Cache-Control"] == "no-store"
    assert "frame-ancestors 'none'" in index.headers["Content-Security-Policy"]


def test_single_document_closed_loop(local_client, mixed_document):
    client, jobs = local_client
    checksum = sha256(mixed_document.read_bytes()).hexdigest()
    response = upload(client, mixed_document)
    assert response.status_code == 200, response.text
    inspection = response.json()
    assert inspection["files"][0]["status"] == "ready"
    assert inspection["files"][0]["counts"]["revisions"] == 1
    body = {"inspection_id": inspection["inspection_id"], "direction": "en-zh"}
    response = client.post("/api/wash", json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["filename"] == "混合译稿_cleaned.docx"
    assert any(change["diff"] for change in result["files"][0]["changes"])
    url = "/api/download/" + result["job_id"]
    downloaded = client.get(url)
    assert downloaded.status_code == 200
    assert "filename*=UTF-8''" in downloaded.headers["Content-Disposition"]
    assert Document(BytesIO(downloaded.content)).paragraphs[0].runs[0].bold
    report = client.get(url, params={"kind": "report"})
    assert report.status_code == 200
    assert "<ins>" in report.text and "<del>" in report.text
    assert "整理报告" in report.text
    assert "比较整理前后" in report.text
    assert "尚未接受或拒绝的修订" in report.text
    assert "https://example.invalid" not in " ".join(re.findall(r'(?:href|src)="[^"]+', report.text))
    assert sha256(mixed_document.read_bytes()).hexdigest() == checksum

    assert client.post("/api/cleanup", json={}).json() == {"cleared": True, "closing": False}
    assert list(jobs.root.iterdir()) == []
    assert client.get(url).status_code == 404
    assert client.post("/api/wash", json=body).status_code == 409


def test_wash_applies_only_installed_fonts(local_client, mixed_document):
    client, _ = local_client
    inspection = upload(client, mixed_document).json()
    body = {
        "inspection_id": inspection["inspection_id"],
        "rules": {"fonts": True, "east_asia_font": "黑体", "western_font": "arial"},
    }
    response = client.post("/api/wash", json=body)
    assert response.status_code == 200, response.text
    export_url = "/api/download/" + response.json()["job_id"]
    document = Document(BytesIO(client.get(export_url).content))
    fonts = document.paragraphs[0].runs[0]._r.rPr.rFonts
    assert fonts.get(qn("w:eastAsia")) == "黑体"
    assert fonts.get(qn("w:ascii")) == "Arial"

    body["rules"]["western_font"] = "Missing Local Family"
    response = client.post("/api/wash", json=body)
    assert response.status_code == 422
    assert "本机已安装" in response.json()["detail"]
    assert client.get(export_url).status_code == 200


def test_wash_works_without_default_fonts(local_client, mixed_document, monkeypatch):
    client, _ = local_client
    monkeypatch.setattr("app.api.routes.installed_font_families", lambda: {})
    config = client.get("/api/config").json()
    assert config["font_families"] == []
    assert config["font_choices"] == {"east_asia_font": [], "western_font": []}
    assert config["rules"]["fonts"] is False
    assert not config["rules"]["east_asia_font"] and not config["rules"]["western_font"]
    inspection = upload(client, mixed_document).json()
    response = client.post("/api/wash", json={"inspection_id": inspection["inspection_id"]})
    assert response.status_code == 200, response.text
    report = response.json()["files"][0]
    assert report["changed"] > 0
    assert "fonts" not in {rule["key"] for rule in report["rules"]}


def test_batch_rejects_unsupported_files_and_exports_word(
    local_client, mixed_document, document_factory, fake_docx, tmp_path,
):
    client, _ = local_client
    paragraphs = [
        "This sufficiently long Word paragraph has an intentional hyphen-\nated line break.",
        "This sufficiently long line forms an independent Word paragraph",
        "even with a lowercase first letter.",
    ]
    document = Document()
    for text in paragraphs:
        document.add_paragraph(text)
    word_with_breaks = document_factory(document, "line-breaks.DOCX")
    pdf = tmp_path / "other.pdf"
    pdf.write_bytes(b"%PDF-1.7\n%%EOF\n")
    disguised_pdf = tmp_path / "other.docx"
    disguised_pdf.write_bytes(pdf.read_bytes())
    wrong_extension = tmp_path / "word.txt"
    wrong_extension.write_bytes(mixed_document.read_bytes())
    inspected = upload(client, mixed_document, word_with_breaks, fake_docx, pdf, disguised_pdf, wrong_extension).json()
    assert [file["status"] for file in inspected["files"]] == ["ready", "ready", "error", "error", "error", "error"]
    assert inspected["files"][2]["format"] == "html"
    assert all("仅支持" in file["error"] for file in inspected["files"][3:])

    response = client.post("/api/wash", json={"inspection_id": inspected["inspection_id"], "direction": "zh-en"})
    assert response.status_code == 200, response.text
    outcome = response.json()
    url = "/api/download/" + outcome["job_id"]
    with ZipFile(BytesIO(client.get(url).content)) as archive:
        assert set(archive.namelist()) == {"混合译稿_cleaned.docx", "line-breaks_cleaned.docx", "wash_report.html"}
        Document(BytesIO(archive.read("混合译稿_cleaned.docx")))
        doc = Document(BytesIO(archive.read("line-breaks_cleaned.docx")))
        assert [paragraph.text for paragraph in doc.paragraphs] == paragraphs
        report = archive.read("wash_report.html")
        assert report == client.get(url, params={"kind": "report"}).content
        assert "标点和空格 · 英文格式".encode() in report
        assert "实际格式为网页（HTML）".encode() in report


def test_replace_and_rerun_revoke_old_results(local_client, mixed_document):
    client, jobs = local_client
    inspected = upload(client, mixed_document).json()
    body = {"inspection_id": inspected["inspection_id"]}
    first = client.post("/api/wash", json=body).json()
    second = client.post("/api/wash", json={**body, "rules": {"fonts": False}}).json()
    assert "fonts" in {rule["key"] for rule in first["files"][0]["rules"]}
    assert "fonts" not in {rule["key"] for rule in second["files"][0]["rules"]}
    assert first["job_id"] != second["job_id"]
    assert client.get("/api/download/" + first["job_id"]).status_code == 404
    assert len(list(jobs.root.iterdir())) == 2
    upload(client, mixed_document)
    assert client.get("/api/download/" + second["job_id"]).status_code == 404
    assert len(list(jobs.root.iterdir())) == 1


def test_document_cleanup_still_reports_locked_export(local_client, mixed_document, monkeypatch):
    from app.api import jobs as jobs_module

    client, jobs = local_client
    inspected = upload(client, mixed_document).json()
    body = {"inspection_id": inspected["inspection_id"]}
    result = client.post("/api/wash", json=body).json()
    download_url = "/api/download/" + result["job_id"]
    result_folder = jobs.result.path.parent
    original_rmtree = jobs_module.rmtree

    def locked_export(path):
        if path == result_folder:
            raise PermissionError("Locked document export")
        original_rmtree(path)

    with monkeypatch.context() as context:
        context.setattr(jobs_module, "rmtree", locked_export)
        with pytest.raises(PermissionError, match="Locked document export"):
            client.post("/api/cleanup", json={"close": True})
    assert client.get(download_url).status_code == 200
    assert client.get(download_url, params={"kind": "report"}).status_code == 200
    assert client.post("/api/cleanup", json={}).json() == {"cleared": True, "closing": False}
    assert not list(jobs.root.iterdir())


def test_untrusted_legacy_error_per_file(local_client, tmp_path, monkeypatch):
    from app.api import jobs as jobs_module
    from app.core.sniffer import DocumentError, FileKind

    client, jobs = local_client
    legacy = tmp_path / "legacy.doc"
    legacy.write_bytes(b"legacy fixture")
    monkeypatch.setattr(jobs_module, "sniff", lambda _: FileKind.DOC)

    def blocked(source, target):
        assert source.is_relative_to(jobs.root) and target.is_relative_to(jobs.root)
        assert source != legacy
        raise DocumentError("请在 Word 或 WPS 中另存为 .docx 后再导入。")

    monkeypatch.setattr(jobs_module, "convert_doc", blocked)
    response = upload(client, legacy)
    assert response.status_code == 200
    inspected = response.json()["files"][0]
    assert inspected["format"] == "doc" and inspected["status"] == "error"
    assert "另存为 .docx" in inspected["error"]
    assert list(jobs.root.glob("*/*")) == []


def test_duplicate_names_and_html_escaping(local_client, document_factory):
    client, _ = local_client
    document = Document()
    document.add_paragraph("<script>unsafe markup</script>\u200b")
    data = document_factory(document).read_bytes()
    files = [("files", ("../same.docx", data, "application/octet-stream"))] * 2
    inspected = client.post("/api/inspect", files=files).json()
    body = {"inspection_id": inspected["inspection_id"]}
    outcome = client.post("/api/wash", json=body).json()
    assert [file["output"] for file in outcome["files"]] == ["same_cleaned.docx", "same_2_cleaned.docx"]
    report = client.get("/api/download/" + outcome["job_id"], params={"kind": "report"}).text
    assert "<script>" not in report
    assert "&lt;script&gt;" in report


@pytest.mark.parametrize("options", [
    {"preset": "pdf"},
    {"rules": {"pdf_runs": True}},
    {"rules": {"unwrap_lines": True}},
    {"rules": {"min_line_width": 52}},
])
def test_wash_rejects_removed_options(local_client, options):
    client, _ = local_client
    response = client.post("/api/wash", json={"inspection_id": "0" * 32, **options})
    assert response.status_code == 422

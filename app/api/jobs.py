"""Own uploaded copies and finished results for one local application window."""

from dataclasses import dataclass
from pathlib import Path
import re
from shutil import copyfileobj, rmtree
from tempfile import TemporaryDirectory
from threading import RLock
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from app.adapters.doc_converter import convert_doc
from app.core.inspector import inspect_document
from app.core.pipeline import wash_document
from app.core.report import render_html
from app.core.settings import Rules
from app.core.sniffer import FILE_SIZE_MESSAGE, MAX_FILE_BYTES, RESAVE_DOCX_TIP, DocumentError, FileKind, sniff

MAX_FILES = 12
MAX_UPLOAD_TOTAL = 72 * 1024 * 1024

_RESERVED = re.compile(r"^(?:con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\.|$)", re.I)


def safe_filename(value):
    leaf = value.replace("\\", "/").rsplit("/", 1)[-1]
    leaf = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]', "_", leaf)
    leaf = leaf.strip(" .")
    if not leaf:
        return "文档"
    return "_" + leaf if _RESERVED.match(leaf) else leaf


def output_name(filename, used):
    stem = Path(filename).stem.rstrip(" .")[:100] or "文档"
    candidate = f"{stem}_cleaned.docx"
    index = 2
    while candidate.casefold() in used:
        candidate = f"{stem}_{index}_cleaned.docx"
        index += 1
    used.add(candidate.casefold())
    return candidate


@dataclass
class Source:
    path: Path | None
    item: dict


@dataclass
class Result:
    id: str
    path: Path
    report: Path
    mime: str


class JobStore:
    def __init__(self, temp_dir=None):
        self._sandbox = TemporaryDirectory(prefix="docxwash-", dir=temp_dir)
        self.root = Path(self._sandbox.name)
        self.lock = RLock()
        self.inspection = None
        self.sources = []
        self.result = None

    def close(self):
        with self.lock:
            self._sandbox.cleanup()
            self.inspection, self.sources, self.result = None, [], None

    def cleanup(self):
        with self.lock:
            if self.result is not None:
                rmtree(self.result.path.parent)
                self.result = None
            if self.inspection is not None:
                rmtree(self.root / self.inspection)
                self.inspection, self.sources = None, []

    def inspect(self, uploads):
        with self.lock:
            inspection_id = uuid4().hex
            folder = self.root / inspection_id
            folder.mkdir()
            try:
                sources = [self._import_file(upload, folder, index) for index, upload in enumerate(uploads, 1)]
                self.cleanup()
            except BaseException:
                rmtree(folder)
                raise
            self.inspection, self.sources = inspection_id, sources
            return {"inspection_id": inspection_id, "files": [source.item for source in sources]}

    def _import_file(self, upload, folder, index):
        name = safe_filename(upload.filename or f"文档 {index}")
        if len(name) > 150:
            name = name[:140] + Path(name).suffix[:10]
        item = {"filename": name, "size": upload.size, "format": "unknown", "status": "error"}
        path = folder / f"source-{index}.upload"
        legacy = folder / f"source-{index}.doc"
        converted = folder / f"source-{index}.docx"
        try:
            if Path(name).suffix.lower() not in {".doc", ".docx"}:
                raise DocumentError("仅支持 .doc 或 .docx 格式的 Word 文档。")
            if not upload.size:
                raise DocumentError("文件为空或导入未完成，请重新选择文件。")
            if upload.size > MAX_FILE_BYTES:
                raise DocumentError(FILE_SIZE_MESSAGE)
            with path.open("xb") as stream:
                copyfileobj(upload.file, stream)
            kind = sniff(path)
            item["format"] = kind.value
            if kind in (FileKind.HTML, FileKind.RTF):
                actual_format = "网页（HTML）" if kind == FileKind.HTML else "富文本（RTF）"
                raise DocumentError(f"此文件的实际格式为{actual_format}。{RESAVE_DOCX_TIP}")
            if kind == FileKind.UNKNOWN:
                raise DocumentError("仅支持有效的 .doc 或 .docx 文档，请检查文件格式。")
            if kind == FileKind.DOC:
                path.rename(legacy)
                path = convert_doc(legacy, converted)
                legacy.unlink()
            item.update(inspect_document(path))
            item["status"] = "ready"
            if kind == FileKind.DOC:
                item["converted"] = True
            return Source(path, item)
        except (DocumentError, OSError) as exc:
            for copy_path in {path, legacy, converted}:
                copy_path.unlink(missing_ok=True)
            item["error"] = str(exc) if isinstance(exc, DocumentError) else "无法导入此文档，请重试。"
            return Source(None, item)

    def wash(self, inspection_id: str, rules: Rules):
        with self.lock:
            if inspection_id != self.inspection:
                raise DocumentError("当前文档已被替换或清除，请重新导入要整理的文档。")
            if not any(source.path for source in self.sources):
                raise DocumentError("请至少导入一个可整理的 Word 文档。")

            job_id = uuid4().hex
            folder = self.root / job_id
            folder.mkdir()
            try:
                result, response = self._wash_into(folder, job_id, rules)
                if self.result is not None:
                    rmtree(self.result.path.parent)
            except BaseException:
                rmtree(folder)
                raise
            self.result = result
            return response

    def _wash_into(self, folder, job_id, rules):
        reports, outputs, names = [], [], set()
        for source in self.sources:
            filename = source.item["filename"]
            if source.path is None:
                reports.append({"filename": filename, "error": source.item["error"]})
                continue
            name = output_name(filename, names)
            target = folder / name
            try:
                report = wash_document(source.path, target, rules, filename).to_dict()
            except (DocumentError, OSError) as exc:
                error = str(exc) if isinstance(exc, DocumentError) else "无法保存整理后的文档副本。"
                reports.append({"filename": filename, "error": error})
                continue
            reports.append({**report, "output": name})
            outputs.append(target)

        if not outputs:
            raise DocumentError("无法导出文档副本。" + reports[0]["error"])
        report_file = folder / "wash_report.html"
        report_file.write_text(render_html(reports, rules.direction), encoding="utf-8")
        if len(self.sources) > 1:
            export = folder / "DocxWash_cleaned.zip"
            with ZipFile(export, "w", ZIP_DEFLATED, compresslevel=4) as archive:
                for output in outputs:
                    archive.write(output, output.name)
                archive.write(report_file, report_file.name)
            for output in outputs:
                output.unlink()
            mime = "application/zip"
        else:
            export = outputs[0]
            mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        result = Result(job_id, export, report_file, mime)
        return result, {
            "job_id": job_id,
            "filename": export.name,
            "report_filename": report_file.name,
            "files": reports,
        }

    def read_result(self, job_id, kind):
        with self.lock:
            result = self.result
            if result is None or result.id != job_id:
                return None
            path = result.report if kind == "report" else result.path
            mime = "text/html" if kind == "report" else result.mime
            return path.name, path.read_bytes(), mime

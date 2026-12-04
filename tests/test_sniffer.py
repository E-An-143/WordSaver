from io import BytesIO
from zipfile import ZipFile

from docx import Document
import pytest

from app.core.sniffer import DocumentError, FileKind, OLE_MAGIC, sniff


def test_uses_file_bytes_not_extension(fake_docx, document_factory, tmp_path):
    real = document_factory(Document(), "wrong.rtf")
    assert sniff(real) == FileKind.DOCX
    assert sniff(fake_docx) == FileKind.HTML
    rtf = tmp_path / "fake.docx"
    rtf.write_bytes(r" {\rtf1\ansi Test}".encode("utf-16"))
    assert sniff(rtf) == FileKind.RTF


def test_random_zip_is_rejected(tmp_path):
    path = tmp_path / "random.docx"
    with ZipFile(path, "w") as package:
        package.writestr("data.txt", "sample")
    with pytest.raises(DocumentError, match="缺少"):
        sniff(path)


def test_zip_traversal_is_rejected(document_factory):
    path = document_factory(Document())
    with ZipFile(path, "a") as package:
        package.writestr("../not-allowed", "sample")
    with pytest.raises(DocumentError, match="不安全"):
        sniff(path)


def test_dtd_is_rejected(tmp_path, document_factory):
    source = document_factory(Document())
    target = tmp_path / "with-dtd.docx"
    with ZipFile(source) as old, ZipFile(target, "w") as new:
        for item in old.infolist():
            content = old.read(item)
            if item.filename == "word/document.xml":
                content = b"<!DOCTYPE document []>" + content.split(b"?>", 1)[1]
            new.writestr(item, content)
    with pytest.raises(DocumentError, match="不受支持的内部格式"):
        sniff(target)


@pytest.mark.parametrize("fib,encrypted,result", [
    (b"\xec\xa5" + b"\0" * 30, False, FileKind.DOC),
    (b"\xec\xa5" + b"\0" * 8 + b"\0\x01" + b"\0" * 20, False, "已加密"),
    (b"\0" * 32, True, "已加密"),
    (b"\0" * 32, False, "有效的旧版 Word 文档"),
])
def test_ole_sniff_checks_word_stream(tmp_path, monkeypatch, fib, encrypted, result):
    class Compound:
        def __init__(self, _path):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def exists(self, name):
            return encrypted if name == "EncryptedPackage" else name == "WordDocument"

        def openstream(self, _):
            return BytesIO(fib)

    monkeypatch.setattr("app.core.sniffer.olefile.OleFileIO", Compound)
    path = tmp_path / "legacy.docx"
    path.write_bytes(OLE_MAGIC + b"\0" * 512)
    if isinstance(result, FileKind):
        assert sniff(path) == result
    else:
        with pytest.raises(DocumentError, match=result):
            sniff(path)

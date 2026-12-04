"""Validate the package before Office or any document rule sees it."""

from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath
import re
from zipfile import BadZipFile, LargeZipFile, ZipFile
from zlib import error as CompressionError

from lxml import etree
import olefile

MAX_FILE_BYTES = 24 * 1024 * 1024
MAX_EXPANDED_BYTES = 192 * 1024 * 1024
MAX_XML_BYTES = 16 * 1024 * 1024
MAX_ENTRIES = 4000
FILE_SIZE_MESSAGE = "单个文件不能超过 24 MB。"
RESAVE_DOCX_TIP = "请在 Word 或 WPS 中打开原文件，另存为 .docx 后再导入。"
OLE_MAGIC = bytes.fromhex("D0 CF 11 E0 A1 B1 1A E1")
TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
WORD_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml"
MAIN_TYPE = f"{WORD_TYPE}.document.main+xml"
MAIN_XML = "word/document.xml"


class DocumentError(ValueError):
    """An actionable, safe-to-display import or processing error."""


class FileKind(StrEnum):
    DOCX = "docx"
    DOC = "doc"
    RTF = "rtf"
    HTML = "html"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Story:
    name: str
    kind: str


@dataclass(frozen=True)
class Package:
    stories: tuple[Story, ...]
    styles: str | None


def xml_part(archive: ZipFile, name: str) -> etree._Element:
    if archive.getinfo(name).file_size > MAX_XML_BYTES:
        raise DocumentError("文档中的部分内容过大，无法整理。")
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    root = etree.fromstring(archive.read(name), parser)
    if root.getroottree().docinfo.doctype:
        raise DocumentError("此文档包含不受支持的内部格式。" + RESAVE_DOCX_TIP)
    return root


def _package(archive: ZipFile) -> Package:
    entries = archive.infolist()
    if len(entries) > MAX_ENTRIES or sum(item.file_size for item in entries) > MAX_EXPANDED_BYTES:
        raise DocumentError("文档内容超过处理上限，无法整理。")
    seen = set()
    for item in entries:
        name = item.filename
        if (
            name.casefold() in seen
            or "\\" in name
            or ":" in name
            or name.startswith("/")
            or ".." in PurePosixPath(name).parts
            or item.flag_bits & 1
        ):
            raise DocumentError("文档中有重复或不安全的内部文件名，或含有加密内容。")
        seen.add(name.casefold())
    if {"[Content_Types].xml", MAIN_XML, "_rels/.rels"} - set(archive.namelist()):
        raise DocumentError("此文件缺少 Word 文档所需的内容，请检查文件格式。")
    types = xml_part(archive, "[Content_Types].xml")
    if types.tag != f"{{{TYPES}}}Types":
        raise DocumentError("文档的格式信息有误。" + RESAVE_DOCX_TIP)
    overrides = {}
    for entry in types.findall(f"{{{TYPES}}}Override"):
        name, kind = entry.get("PartName", ""), entry.get("ContentType", "")
        if not name.startswith("/") or name[1:] in overrides:
            raise DocumentError("文档的格式信息有误。" + RESAVE_DOCX_TIP)
        overrides[name[1:]] = kind
    if overrides.get(MAIN_XML) != MAIN_TYPE or any(
        "macroenabled" in kind.casefold() or "vbaproject" in kind.casefold()
        for kind in overrides.values()
    ) or any(PurePosixPath(name).name in {"vbaproject.bin", "vbadata.xml"} for name in seen):
        raise DocumentError("文档含有宏或采用了不受支持的格式。" + RESAVE_DOCX_TIP)
    relationships = xml_part(archive, "_rels/.rels")
    office_suffix = "/officeDocument"
    if not any(
        rel.get("Type", "").endswith(office_suffix)
        and rel.get("Target", "").lstrip("/") == MAIN_XML
        and rel.get("TargetMode", "Internal") == "Internal"
        for rel in relationships
    ):
        raise DocumentError("无法读取文档的正文。" + RESAVE_DOCX_TIP)

    stories = [Story(MAIN_XML, "body")]
    styles = None
    for name, kind in overrides.items():
        if kind in (f"{WORD_TYPE}.header+xml", f"{WORD_TYPE}.footer+xml"):
            role = "header" if kind.endswith(".header+xml") else "footer"
            stories.append(Story(name, role))
        if kind == f"{WORD_TYPE}.styles+xml":
            styles = name
    return Package(tuple(stories), styles)


@contextmanager
def open_package(path: Path):
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            raise DocumentError(FILE_SIZE_MESSAGE)
        with ZipFile(path) as archive:
            yield archive, _package(archive)
    except (BadZipFile, LargeZipFile, CompressionError, etree.XMLSyntaxError, KeyError,
            NotImplementedError) as exc:
        raise DocumentError("无法读取 .docx 文档。文件可能已损坏，或采用了不受支持的格式。") from exc


def validate_payloads(archive: ZipFile):
    if archive.testzip() is not None:
        raise DocumentError("此 Word 文档中的部分内容已损坏。")


def story_root(archive: ZipFile, story: Story) -> etree._Element:
    root = xml_part(archive, story.name)
    tag = {"body": "document", "header": "hdr", "footer": "ftr"}[story.kind]
    if root.tag != f"{{{W}}}{tag}" or (tag == "document" and root.find(f"{{{W}}}body") is None):
        raise DocumentError("无法读取文档的正文、页眉或页脚。" + RESAVE_DOCX_TIP)
    return root


def sniff(path: Path) -> FileKind:
    if path.stat().st_size > MAX_FILE_BYTES:
        raise DocumentError(FILE_SIZE_MESSAGE)
    with path.open("rb") as stream:
        header = stream.read(4096)
    if header.startswith(b"PK\x03\x04"):
        with open_package(path) as (archive, package):
            story_root(archive, package.stories[0])
        return FileKind.DOCX
    if header.startswith(OLE_MAGIC):
        try:
            with olefile.OleFileIO(path) as compound:
                if compound.exists("EncryptedPackage"):
                    raise DocumentError("此文件已加密。请在 Word 或 WPS 中取消密码保护，另存为 .docx 后再导入。")
                if not compound.exists("WordDocument"):
                    raise DocumentError("此文件缺少旧版 Word 文档所需的内容，请检查文件格式。")
                with compound.openstream("WordDocument") as word_stream:
                    fib = word_stream.read(32)
        except OSError as exc:
            raise DocumentError("无法读取旧版 Word 文档，文件可能已损坏。") from exc
        if len(fib) < 32 or fib[:2] not in (b"\xec\xa5", b"\xdc\xa5"):
            raise DocumentError("无法识别为有效的旧版 Word 文档，请检查文件格式。")
        flags = int.from_bytes(fib[10:12], "little")
        if flags & 0x8101:
            raise DocumentError("旧版 Word 文件已加密、受保护或属于模板。" + RESAVE_DOCX_TIP)
        return FileKind.DOC
    if header.startswith((b"\xff\xfe", b"\xfe\xff")):
        sample = header.decode("utf-16", errors="ignore")
    else:
        sample = header.decode("utf-8-sig", errors="ignore")
    sample = sample.lstrip().lower()
    if re.match(r"\{\\rtf[0-9]", sample):
        return FileKind.RTF
    if re.search(r"<!doctype\s+html\b|<html\b|<head\b|<body\b|<meta\b", sample):
        return FileKind.HTML
    return FileKind.UNKNOWN

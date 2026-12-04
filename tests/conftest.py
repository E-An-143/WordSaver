import base64
from io import BytesIO

import pytest
from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, RGBColor


def xml(tag, **attributes):
    element = OxmlElement(tag)
    for name, value in attributes.items():
        element.set(qn(f"w:{name}"), str(value))
    return element


def add_note(document, paragraph, kind):
    namespace = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    content = (
        f'<w:{kind}s xmlns:w="{namespace}"><w:{kind} w:id="1">'
        f"<w:p><w:r><w:t>{kind} body</w:t></w:r></w:p></w:{kind}></w:{kind}s>"
    )
    part = Part(
        PackURI(f"/word/{kind}s.xml"),
        f"application/vnd.openxmlformats-officedocument.wordprocessingml.{kind}s+xml",
        content.encode(),
        document.part.package,
    )
    document.part.relate_to(part, getattr(RT, f"{kind.upper()}S"))
    paragraph.add_run()._r.append(xml(f"w:{kind}Reference", id=1))


@pytest.fixture
def document_factory(tmp_path):
    def save(document, name="sample.docx"):
        path = tmp_path / name
        document.save(path)
        return path

    return save


@pytest.fixture
def mixed_document(tmp_path, document_factory):
    document = Document()
    paragraph = document.add_paragraph()
    paragraph.add_run(" 译稿\u200b").bold = True
    italic = paragraph.add_run("AI")
    italic.italic = True
    italic.font.color.rgb = RGBColor.from_string("213C85")
    paragraph.add_run("2").font.superscript = True
    paragraph.add_run("n").font.subscript = True
    paragraph._p.append(xml("w:bookmarkStart", id=1, name="anchor"))
    link = xml("w:hyperlink")
    link.set(qn("r:id"), document.part.relate_to("https://example.invalid/a", RT.HYPERLINK, True))
    link_run = xml("w:r")
    link_text = xml("w:t")
    link_text.text = "https://example.invalid/a"
    link_run.append(link_text)
    link.append(link_run)
    paragraph._p.append(link)
    paragraph._p.append(xml("w:bookmarkEnd", id=1))
    add_note(document, paragraph, "footnote")
    add_note(document, paragraph, "endnote")
    commented = paragraph.add_run(" 混排123。  ")
    document.add_comment(commented, text="核对术语", author="Reviewer")
    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+fH8sAAAAASUVORK5CYII="
    )
    paragraph.add_run().add_picture(BytesIO(png), width=Inches(0.1))

    revised = document.add_paragraph(" 保留修订\u200b ")
    for tag, text in [("ins", "新增\u200b"), ("del", "原稿")]:
        change = xml(f"w:{tag}", id=2 if tag == "ins" else 3, author="Reviewer")
        run = xml("w:r")
        item = xml("w:t" if tag == "ins" else "w:delText")
        item.text = text
        run.append(item)
        change.append(run)
        revised._p.append(change)

    equation = document.add_paragraph(" 公式\u200b ")
    math = xml("m:oMath")
    math_run = xml("m:r")
    math_text = xml("m:t")
    math_text.text = "x"
    math_run.append(math_text)
    math.append(math_run)
    equation._p.append(math)

    field = document.add_paragraph()
    field.add_run()._r.append(xml("w:fldChar", fldCharType="begin"))
    instruction = xml("w:instrText")
    instruction.text = " PAGE "
    field.add_run()._r.append(instruction)
    field.add_run()._r.append(xml("w:fldChar", fldCharType="separate"))
    document.add_paragraph(" 1\u200b ")
    document.add_paragraph().add_run()._r.append(xml("w:fldChar", fldCharType="end"))

    document.add_heading(" 标题AI  ", 1)
    document.add_paragraph(" 列表AI ", "List Bullet")
    center = document.add_paragraph(" 居中AI ")
    center.alignment = WD_ALIGN_PARAGRAPH.CENTER
    cell = document.add_table(rows=1, cols=1).cell(0, 0)
    cell.paragraphs[0].add_run(" 表格AI\u200b ")
    cell.add_table(rows=1, cols=1).cell(0, 0).paragraphs[0].add_run(" 嵌套AI\u200b ")
    document.sections[0].header.paragraphs[0].add_run(" 页眉AI\u200b ")
    document.sections[0].footer.paragraphs[0].add_run(" 页脚AI\u200b ")
    section = document.add_section(WD_SECTION.NEW_PAGE)
    section.header.is_linked_to_previous = False
    section.header.paragraphs[0].add_run(" 次页AI\u200b ")
    document.add_paragraph(" 版本v1.2.0，{name} %s {{var}} <tag> 14:30 Dr. e.g. U.S. 3.14 3:1 ")
    for _ in range(4):
        document.add_paragraph()
    document.add_paragraph("尾段")
    return document_factory(document, "混合译稿.docx")


@pytest.fixture
def fake_docx(tmp_path):
    target = tmp_path / "not-word.docx"
    target.write_bytes(b"\xef\xbb\xbf  <!DOCTYPE html><html><body>not a DOCX</body></html>")
    return target

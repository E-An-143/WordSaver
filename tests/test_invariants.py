from zipfile import ZipFile

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_BREAK
from docx.oxml.ns import qn
from docx.shared import Pt
from lxml import etree
import pytest

from app.core.inspector import inspect_document
from app.core.oxml_helpers import XML_SPACE
from app.core.pipeline import wash_document
from app.core.run_rewriter import rewrite_paragraph
from app.core.settings import DEFAULT_RULES, Rules
from conftest import xml


def part(path, name="word/document.xml"):
    with ZipFile(path) as archive:
        return etree.fromstring(archive.read(name))


def xml_bytes(element):
    return etree.tostring(element, method="c14n", exclusive=True)


def test_compound_document_round_trip(mixed_document, tmp_path):
    original = mixed_document.read_bytes()
    out = tmp_path / "cleaned.docx"
    findings = inspect_document(mixed_document)
    assert findings["counts"]["revisions"] == 1
    assert findings["counts"]["comments"] == 1
    assert findings["counts"]["formulas"] == 1
    assert findings["counts"]["fields"] == 3
    assert findings["counts"]["images"] == 1
    assert findings["counts"]["tables"] == 2
    assert findings["counts"]["headers"] == 2
    result = wash_document(mixed_document, out, DEFAULT_RULES).to_dict()

    before, after = part(mixed_document), part(out)
    preserve = ("w:hyperlink", "w:drawing", "w:bookmarkStart", "w:bookmarkEnd", "w:footnoteReference",
                "w:endnoteReference", "w:commentRangeStart", "w:commentRangeEnd", "w:commentReference",
                "w:sectPr")
    for tag in preserve:
        a, b = before.findall(f".//{qn(tag)}"), after.findall(f".//{qn(tag)}")
        assert a and [xml_bytes(node) for node in a] == [xml_bytes(node) for node in b], tag
    for index in range(1, 6):
        assert xml_bytes(before.find(qn("w:body"))[index]) == xml_bytes(after.find(qn("w:body"))[index])

    doc = Document(out)
    assert doc.paragraphs[0].runs[0].bold
    assert doc.paragraphs[0].runs[1].italic
    assert doc.paragraphs[0].runs[1].font.color.rgb == Document(mixed_document).paragraphs[0].runs[1].font.color.rgb
    assert doc.paragraphs[0].runs[2].font.superscript
    assert doc.paragraphs[0].runs[3].font.subscript
    visible = doc.paragraphs[0].text
    assert "译稿 AI" in visible and "混排 123" in visible
    assert len(doc.inline_shapes) == 1
    assert len(doc.comments) == 1
    assert doc.sections[0].header.paragraphs[0].text == "页眉 AI"
    assert doc.sections[0].footer.paragraphs[0].text == "页脚 AI"
    assert doc.sections[1].header.paragraphs[0].text == "次页 AI"
    assert doc.tables[0].cell(0, 0).tables[0].cell(0, 0).text == " 嵌套 AI"

    for paragraph in doc.paragraphs:
        if paragraph.text.lstrip().startswith(("标题", "列表", "居中")):
            assert not paragraph._p.xpath("./w:pPr/w:ind/@w:firstLineChars")
    assert not doc.tables[0].cell(0, 0).paragraphs[0]._p.xpath("./w:pPr/w:ind")
    assert doc.paragraphs[0]._p.xpath("./w:pPr/w:ind/@w:firstLineChars") == ["200"]
    fonts = doc.paragraphs[0].runs[0]._r.find(f'./{qn("w:rPr")}/{qn("w:rFonts")}')
    assert fonts.get(qn("w:eastAsia")) == "宋体"
    assert [fonts.get(qn("w:" + name)) for name in ("ascii", "hAnsi", "cs")] == ["Times New Roman"] * 3
    assert doc.paragraphs[0].runs[0]._r.find(qn("w:t")).get(XML_SPACE) == "preserve"

    literal = "v1.2.0，{name} %s {{var}} <tag> 14:30 Dr. e.g. U.S. 3.14 3:1"
    assert any(literal in p.text for p in doc.paragraphs)
    assert result["warning_counts"] == {"revision": 1, "formula": 1, "field": 3}
    assert result["changed"] > 0
    assert mixed_document.read_bytes() == original

    with ZipFile(mixed_document) as old, ZipFile(out) as new:
        assert old.namelist() == new.namelist()
        for name in ("word/_rels/document.xml.rels", "word/footnotes.xml", "word/endnotes.xml",
                     "word/comments.xml", "word/styles.xml", "word/media/image1.png"):
            assert old.read(name) == new.read(name)


def test_markdown_bold_splits_runs_at_character_bounds(document_factory, tmp_path):
    doc = Document()
    paragraph = doc.add_paragraph()
    paragraph.add_run("## 前 **单")
    paragraph.add_run("词** 后 ").italic = True
    paragraph.add_run("**x**")
    source = document_factory(doc)
    out = tmp_path / "markdown_cleaned.docx"
    wash_document(source, out, Rules(markdown="bold"))
    result = Document(out).paragraphs[0]
    assert result.text == "前 单词 后 x"
    assert [(run.text, bool(run.bold), bool(run.italic)) for run in result.runs if run.text] == [
        ("前 ", False, False), ("单", True, False), ("词", True, True),
        (" 后 ", False, True), ("x", True, False),
    ]


def test_whitespace_cleanup_leaves_styles_and_required_break_paragraphs(document_factory, tmp_path):
    doc = Document()
    paragraph = doc.add_paragraph()
    paragraph.add_run("　 ＡＩ\u00a0短语\u200b  ").italic = True
    paragraph._p.get_or_add_pPr().append(xml("w:ind", firstLine=360))
    for _ in range(4):
        doc.add_paragraph()
    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    doc.add_paragraph().add_run().add_break(WD_BREAK.COLUMN)
    doc.add_section()
    doc.add_paragraph("结束")
    source = document_factory(doc)
    out = tmp_path / "whitespace_cleaned.docx"
    rules = Rules(hidden_chars=True, trim_tail=True, blank_paragraphs=True, max_blank=2)
    report = wash_document(source, out, rules).to_dict()
    result = Document(out)
    assert result.paragraphs[0].text == "　 ＡＩ\u00a0短语"
    assert result.paragraphs[0].runs[0].italic
    assert result.paragraphs[0]._p.xpath("./w:pPr/w:ind/@w:firstLine") == ["360"]
    assert len(result.paragraphs) == 7
    assert result._element.xpath(".//w:br/@w:type") == ["page", "column"]
    assert len(result.sections) == 2
    assert {item["key"] for item in report["rules"]} == {"hidden_chars", "trim_tail", "blank_paragraphs"}


@pytest.mark.parametrize("properties", ["style", "spacing", "ordinary_layout"])
def test_default_cleanup_collapses_empty_paragraphs_with_ordinary_properties(properties, document_factory, tmp_path):
    doc = Document()
    doc.add_paragraph("上文")
    blanks = [doc.add_paragraph(style="Body Text" if properties == "style" else None) for _ in range(4)]
    for paragraph in blanks:
        if properties == "spacing":
            paragraph.paragraph_format.space_after = Pt(6)
        elif properties == "ordinary_layout":
            props = paragraph._p.get_or_add_pPr()
            for name in ("keepNext", "widowControl", "tabs", "ind", "jc", "rPr"):
                props.append(xml(f"w:{name}"))
    doc.add_paragraph("下文")
    original_properties = xml_bytes(blanks[0]._p.pPr)
    target = tmp_path / "blank_cleaned.docx"
    report = wash_document(document_factory(doc), target, DEFAULT_RULES).to_dict()
    cleaned = Document(target).paragraphs
    assert [paragraph.text for paragraph in cleaned] == ["上文", "", "下文"]
    assert xml_bytes(cleaned[1]._p.pPr) == original_properties
    assert next(rule["count"] for rule in report["rules"] if rule["key"] == "blank_paragraphs") == 3


@pytest.mark.parametrize("protected_property", [
    "sectPr", "pageBreakBefore", "numPr", "framePr", "pBdr", "shd", "pPrChange", "attribute",
    "inherited_page_break", "inherited_list", "inherited_shading", "mark_shading",
])
def test_empty_paragraph_with_layout_structure_is_preserved(protected_property, document_factory, tmp_path):
    doc = Document()
    doc.add_paragraph()
    protected = doc.add_paragraph()
    if protected_property in {"inherited_page_break", "inherited_shading"}:
        style = doc.styles.add_style("Blank Layout", WD_STYLE_TYPE.PARAGRAPH)
        if protected_property == "inherited_page_break":
            style.paragraph_format.page_break_before = True
        else:
            style.element.get_or_add_pPr().append(xml("w:shd", val="clear", fill="FFC000"))
        protected.style = style
    elif protected_property == "inherited_list":
        protected.style = "List Bullet"
    elif protected_property == "attribute":
        protected._p.get_or_add_pPr().set(qn("w:rsidR"), "00112233")
    elif protected_property == "mark_shading":
        mark = xml("w:rPr")
        mark.append(xml("w:shd", val="clear", fill="FFC000"))
        protected._p.get_or_add_pPr().append(mark)
    else:
        protected._p.get_or_add_pPr().append(xml(f"w:{protected_property}"))
    doc.add_paragraph().paragraph_format.space_after = Pt(6)
    doc.add_paragraph().paragraph_format.space_after = Pt(6)

    target = tmp_path / "protected.docx"
    wash_document(document_factory(doc), target, Rules(blank_paragraphs=True))
    paragraphs = Document(target).paragraphs
    assert len(paragraphs) == 3
    assert xml_bytes(paragraphs[1]._p) == xml_bytes(protected._p)


def test_cleanup_keeps_cell_paragraph_after_nested_table(document_factory, tmp_path):
    doc = Document()
    cell = doc.add_table(rows=1, cols=1).cell(0, 0)
    cell.add_table(rows=1, cols=1)
    cell.paragraphs[-1].style = "Body Text"
    target = tmp_path / "cell_cleaned.docx"
    wash_document(document_factory(doc), target, Rules(blank_paragraphs=True, max_blank=0))
    result = Document(target).tables[0].cell(0, 0)
    assert len(result.tables) == 1
    assert result._tc[-1].tag == qn("w:p")
    assert result.paragraphs[-1].style.name == "Body Text"


def test_default_cleanup_keeps_title_run_and_inherited_fonts(document_factory, tmp_path):
    doc = Document()
    heading_style = doc.styles["Heading 1"]
    heading_style.font.name = "Calibri"
    custom = doc.styles.add_style("Custom Section", WD_STYLE_TYPE.PARAGRAPH)
    custom.base_style = heading_style
    title = doc.add_paragraph(style=custom)
    title.add_run("标题AI")
    explicit = title.add_run("加粗")
    explicit.bold = True
    explicit.font.name = "Georgia"
    explicit._r.rPr.rFonts.set(qn("w:eastAsia"), "黑体")
    doc.add_paragraph("正文AI")
    target = tmp_path / "title_cleaned.docx"
    report = wash_document(document_factory(doc), target, DEFAULT_RULES).to_dict()

    cleaned = Document(target)
    new_title, body = cleaned.paragraphs
    assert new_title.text == "标题 AI 加粗"
    assert new_title.runs[0]._r.rPr is None
    assert xml_bytes(new_title.runs[1]._r.rPr) == xml_bytes(explicit._r.rPr)
    assert new_title.style.base_style.font.name == "Calibri"
    assert body.runs[0].font.name == "Times New Roman"
    assert {rule["key"] for rule in report["changes"][0]["rules"]} == {"spacing"}


def test_adaptive_indent_removes_manual_space_tab_and_fixed_value(document_factory, tmp_path):
    doc = Document()
    paragraph = doc.add_paragraph()
    paragraph._p.get_or_add_pPr().append(xml("w:ind", firstLine=720, left=120))
    paragraph.add_run("　 \t 测试")
    output = tmp_path / "indent.docx"
    wash_document(document_factory(doc), output, Rules(indent=True))
    result = Document(output).paragraphs[0]
    assert result.text == "测试"
    assert result._p.xpath("./w:pPr/w:ind/@w:firstLineChars") == ["200"]
    assert not result._p.xpath("./w:pPr/w:ind/@w:firstLine")
    assert result._p.xpath("./w:pPr/w:ind/@w:left") == ["120"]


def test_exact_spacing_inherited_without_mutating_style(document_factory, tmp_path):
    doc = Document()
    style = doc.styles.add_style("Fixed height", WD_STYLE_TYPE.PARAGRAPH)
    style.paragraph_format.line_spacing = Pt(5)
    doc.add_paragraph("Fixed height", style)
    target = tmp_path / "line.docx"
    wash_document(document_factory(doc), target, Rules(exact_line_spacing=True))
    clean = Document(target)
    assert clean.styles["Fixed height"].paragraph_format.line_spacing == Pt(5)
    assert clean.paragraphs[0].paragraph_format.line_spacing == 1.5


def test_guard_rolls_back_all_paragraph_changes(tmp_path, document_factory, monkeypatch):
    from app.core.rules import punctuation

    doc = Document()
    p = doc.add_paragraph()
    p.add_run("保留\u200b https://example.invalid 文本").bold = True
    source = document_factory(doc)
    out = tmp_path / "rollback.docx"
    monkeypatch.setattr(punctuation, "to_chinese", lambda value: value.replace(chr(0xF0000), ""))
    report = wash_document(source, out, DEFAULT_RULES).to_dict()
    assert out.read_bytes() == source.read_bytes()
    assert report["warning_counts"] == {"guard": 1}


def test_no_output_overwrite(mixed_document):
    with pytest.raises(ValueError, match="新文件"):
        wash_document(mixed_document, mixed_document, DEFAULT_RULES)


def test_run_anchors_are_boundaries_during_text_rewrite():
    paragraph = Document().add_paragraph()
    paragraph.add_run("甲**")
    paragraph._p.append(xml("w:bookmarkStart", id=1, name="anchor"))
    paragraph.add_run("内容**")
    paragraph._p.append(xml("w:bookmarkEnd", id=1))
    assert rewrite_paragraph(paragraph._p, Rules(markdown="bold")) == []
    assert paragraph.text == "甲**内容**"


def test_placeholder_crossing_a_bookmark_rolls_back(tmp_path, document_factory):
    doc = Document()
    paragraph = doc.add_paragraph(" 文\u200b本 {{segment")
    paragraph._p.append(xml("w:bookmarkStart", id=1, name="anchor"))
    paragraph.add_run("_id}}")
    paragraph._p.append(xml("w:bookmarkEnd", id=1))
    source = document_factory(doc)
    output = tmp_path / "guarded.docx"
    report = wash_document(source, output, DEFAULT_RULES).to_dict()
    assert report["warning_counts"] == {"guard": 1}
    assert output.read_bytes() == source.read_bytes()

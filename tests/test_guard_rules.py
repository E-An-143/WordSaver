from docx import Document
import pytest

from app.core.guard import GuardError, mask_text, protected_spans
from app.core.settings import Rules
from app.core.run_rewriter import rewrite_paragraph


@pytest.mark.parametrize("value", [
    "https://example.invalid/x?q=1.2&f=v3.4", "foo.bar+test@example.invalid",
    r"C:\译稿\work.docx", r"\\server\share\file.doc", "/home/me/notes.docx",
    r"C:\Program Files\Drafts\July v2.docx",
    "{0}", "{name}", "%s", "{{var}}", '<tag key="value">', "</tag>",
    "v1.2.0", "3.14", "14:30", "3:1", "e.g.", "i.e.", "Dr.", "U.S.",
])
def test_placeholder_categories(value):
    original = f"前缀 {value}，结尾"
    mask = mask_text(original)
    assert list(mask.slots.values()) == [value]
    restored, _ = mask.restore(mask.text, [False] * len(mask.text))
    assert restored == original


def test_sentinel_distinguishes_repetition_and_existing_private_text():
    raw = chr(0xF0000) + "{same} {same}"
    mask = mask_text(raw)
    assert list(mask.slots) == [chr(0xF0001), chr(0xF0002)]
    with pytest.raises(GuardError):
        mask.restore(mask.text[::-1], [False] * len(mask.text))


def test_en_zh_normalization():
    p = Document().add_paragraph('他说:"你好,欢迎ＡＩ123!"\u00a0FranÃ§ais\u200b\ufeff\u00ad')
    changed = rewrite_paragraph(p._p, Rules(
        encoding=True, hidden_chars=True, normalize_width=True, punctuation=True, spacing=True,
    ))
    assert p.text == "他说：“你好，欢迎 AI123！” Français"
    assert set(changed) == {"encoding", "hidden_chars", "normalize_width", "punctuation", "spacing"}


def test_zh_en_normalization():
    p = Document().add_paragraph("Hello，world！　Meet Dr. Smith at 14:30.  Use v1.2.0，then 3:1。")
    rewrite_paragraph(p._p, Rules(direction="zh-en", punctuation=True, spacing=True))
    assert p.text == "Hello, world! Meet Dr. Smith at 14:30. Use v1.2.0, then 3:1."


def test_meaningful_unicode_stays():
    p = Document().add_paragraph("a\u200b\u2060\u200d\u200c\u200f\u00a0 b")
    rewrite_paragraph(p._p, Rules(hidden_chars=True))
    assert p.text == "a\u200d\u200c\u200f\u00a0 b"


def test_abbreviation_and_markdown_url_boundaries():
    p = Document().add_paragraph("e.g.test,**https://example.invalid/a**")
    rewrite_paragraph(p._p, Rules(direction="zh-en", spacing=True, markdown="bold"))
    assert p.text == "e.g. test, https://example.invalid/a"
    assert [r.text for r in p.runs if r.bold] == ["https://example.invalid/a"]


@pytest.mark.parametrize(("source", "expected"), [
    ("中文(备注)如下", "中文（备注）如下"),
    ("这是(AI)测试", "这是（AI）测试"),
    ("请看第1章(附录)的内容", "请看第 1 章（附录）的内容"),
    ("见（外层(AI)说明)之后", "见（外层（AI）说明）之后"),
    ("型号X（AI)后续", "型号 X（AI）后续"),
    ("中文(未闭合", "中文(未闭合"),
    ("中文)没有左括号", "中文)没有左括号"),
    ("调用func(arg)计算(x + 1)的值", "调用 func(arg)计算(x + 1)的值"),
    ("详见(https://example.com/a)如下", "详见（https://example.com/a）如下"),
])
def test_en_zh_parentheses_convert_only_as_pairs(source, expected):
    paragraph = Document().add_paragraph(source)
    rewrite_paragraph(paragraph._p, Rules(punctuation=True, spacing=True))
    assert paragraph.text == expected


@pytest.mark.parametrize(("source", "literal"), [
    ("详见https://example.com/a,请查收.", "https://example.com/a"),
    ("见https://example.com/a,and more", "https://example.com/a"),
    ("See https://example.invalid/x?q=1.2&f=v3.4,then continue", "https://example.invalid/x?q=1.2&f=v3.4"),
    ("见https://example.com/a?x=1,请查收", "https://example.com/a?x=1"),
    ("See https://example.com/译文?q=a%2Cb,then continue", "https://example.com/译文?q=a%2Cb"),
    ("见 /home/me/notes.docx,请查收", "/home/me/notes.docx"),
    (r"见 C:\译稿\目录,请确认", r"C:\译稿\目录"),
    (r'见 "C:\译稿\稿件,终版.docx",请查收', r"C:\译稿\稿件,终版.docx"),
    ("见(https://example.com/Example_(film))如下", "https://example.com/Example_(film)"),
])
def test_literal_span_stops_before_prose(source, literal):
    start = source.index(literal)
    assert list(protected_spans(source)) == [(start, start + len(literal), literal)]


def test_en_zh_gap_and_punctuation_after_url():
    paragraph = Document().add_paragraph("详见https://example.com/a,请查收.")
    rewrite_paragraph(paragraph._p, Rules(punctuation=True, spacing=True))
    assert paragraph.text == "详见 https://example.com/a，请查收。"


@pytest.mark.parametrize(("source", "expected"), [
    ("Hello，world！See（Appendix A）at 14:30。", "Hello, world! See (Appendix A) at 14:30."),
    ("He said：“Hello，world！”", "He said: “Hello, world!”"),
    ('He said:"Hello, world!"', 'He said: "Hello, world!"'),
    ("He said:'It's fine.'", "He said: 'It's fine.'"),
    ('He said: “Hello, world!”', 'He said: “Hello, world!”'),
    ('He wrote "key:" before exiting.', 'He wrote "key:" before exiting.'),
    ("Keep the literal 'key:'.", "Keep the literal 'key:'."),
    ("He said：「See（Appendix A）。」", 'He said: "See (Appendix A)."'),
    ("See (Appendix A)at 14:30.", "See (Appendix A) at 14:30."),
    ("Use func(arg) and word(s).", "Use func(arg) and word(s)."),
])
def test_zh_en_spaces_at_parentheses_and_opening_quotes(source, expected):
    paragraph = Document().add_paragraph(source)
    rewrite_paragraph(paragraph._p, Rules(direction="zh-en", punctuation=True, spacing=True))
    assert paragraph.text == expected

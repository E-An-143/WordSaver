from collections import Counter
from copy import copy
from dataclasses import dataclass, field
from pathlib import Path
from shutil import copyfileobj
from zipfile import ZipFile

from lxml import etree

from app.core.guard import GuardError
from app.core.inspector import styles_for
from app.core.oxml_helpers import (
    P, R, T, TC, ParagraphRisk, ParagraphStyle, is_empty, paragraph_risks,
    paragraph_text, set_fonts,
)
from app.core.report import STORY_LABELS, WashReport
from app.core.rules import layout
from app.core.run_rewriter import rewrite_paragraph
from app.core.settings import Rules
from app.core.sniffer import open_package, story_root, validate_payloads

_TEXT_RULES = ("encoding", "hidden_chars", "normalize_width", "punctuation", "spacing", "trim_tail")


@dataclass
class State:
    paragraph: etree._Element
    location: str
    before: str
    style: ParagraphStyle
    risk: ParagraphRisk
    rules: list[str] = field(default_factory=list)
    details: list[str] = field(default_factory=list)
    removed: bool = False
    rolled_back: bool = False

    @property
    def editable(self):
        return not (self.removed or self.rolled_back or self.risk.protected)


def _location(story_label, paragraph, index):
    if any(True for _ in paragraph.iterancestors(TC)):
        story_label += " › 表格"
    return f"{story_label} · 第 {index} 段"


def _record_protection(state, report):
    messages = (
        ("revision", "此段落包含尚未接受或拒绝的修订，已保留原样。"),
        ("field", "此段落包含域代码或域结果，已保留原样。"),
        ("formula", "此段落包含公式，已保留原样。"),
        ("unsupported", "此段落包含内容控件、文本框等内容，已保留原样。"),
    )
    for code, message in messages:
        if getattr(state.risk, code):
            report.warn(state.location, code, message)


def _clean_text(state, rules, report):
    if any(getattr(rules, name) for name in _TEXT_RULES) or rules.markdown != "off":
        try:
            state.rules.extend(rewrite_paragraph(state.paragraph, rules))
        except GuardError as exc:
            state.rolled_back = True
            report.warn(state.location, "guard", str(exc))


def _format(state, rules):
    paragraph = state.paragraph
    if rules.indent and layout.apply_indent(paragraph, state.style):
        state.rules.append("indent")
    if rules.fonts and not state.style.title:
        changed = False
        for run in paragraph:
            if run.tag == R and any(node.text for node in run.findall(T)):
                changed |= set_fonts(run, rules.east_asia_font, rules.western_font)
        if changed:
            state.rules.append("fonts")
            state.details.append(f"中文字体为 {rules.east_asia_font}，西文字体为 {rules.western_font}。")
    if rules.exact_line_spacing and layout.fix_exact_spacing(paragraph, state.style):
        state.rules.append("exact_line_spacing")
        state.details.append("已将固定值行距改为 1.5 倍行距。")


def _trim_blanks(states, max_blank):
    previous = None
    streak = 0
    for state in states:
        paragraph = state.paragraph
        if not state.editable:
            previous, streak = None, 0
            continue
        style = state.style
        if (
            not is_empty(paragraph) or not style.known or style.page_break_before
            or style.numbered or style.visible_blank_layout
        ):
            previous, streak = None, 0
            continue
        if previous is None or previous.getnext() is not paragraph:
            streak = 0
        streak += 1
        if streak > max_blank:
            prior_sibling = paragraph.getprevious()
            if (
                paragraph.getparent().tag == TC and paragraph.getnext() is None
                and (prior_sibling is None or prior_sibling.tag != P)
            ):
                # A Word cell ends in a paragraph, even after a nested table.
                previous = paragraph
                continue
            paragraph.getparent().remove(paragraph)
            state.removed = True
            state.rules.append("blank_paragraphs")
            state.details.append("已删除一个多余的空白段落。")
        else:
            previous = paragraph


def _wash_story(root, story_label, styles, rules, report):
    paragraphs = list(root.iter(P))
    states = []
    for index, (paragraph, risk) in enumerate(
        zip(paragraphs, paragraph_risks(paragraphs), strict=True), 1
    ):
        state = State(paragraph, _location(story_label, paragraph, index), paragraph_text(paragraph),
                      styles.resolve(paragraph), risk)
        states.append(state)
        if state.editable:
            _clean_text(state, rules, report)
        else:
            _record_protection(state, report)
    for state in states:
        if state.editable:
            _format(state, rules)
    if rules.blank_paragraphs:
        _trim_blanks(states, rules.max_blank)
    modified = False
    for state in states:
        if state.rules:
            after = "" if state.removed else paragraph_text(state.paragraph)
            report.record(state.location, state.before, after, state.rules, state.details)
            modified = True
    return modified


def wash_document(source: Path, target: Path, rules: Rules, filename: str | None = None) -> WashReport:
    if source.resolve() == target.resolve() or target.exists():
        raise ValueError("请选择新文件保存整理后的副本。")
    report = WashReport(filename or source.name)
    written = False
    try:
        with open_package(source) as (archive, package):
            styles = styles_for(archive, package)
            replacements = {}
            story_counts = Counter()
            for story in package.stories:
                label = STORY_LABELS[story.kind]
                if story.kind != "body":
                    story_counts[story.kind] += 1
                    label += f" {story_counts[story.kind]}"
                root = story_root(archive, story)
                if _wash_story(root, label, styles, rules, report):
                    replacements[story.name] = etree.tostring(
                        root.getroottree(), encoding="UTF-8", xml_declaration=True, standalone=True
                    )
            if replacements:
                with target.open("xb") as stream, ZipFile(stream, "w") as output:
                    written = True
                    for item in archive.infolist():
                        if item.filename in replacements:
                            output.writestr(copy(item), replacements[item.filename])
                        else:
                            with archive.open(item) as part, output.open(copy(item), "w") as destination:
                                copyfileobj(part, destination)
            else:
                # Bit-for-bit copy when there is no change.
                validate_payloads(archive)
                with target.open("xb") as destination, source.open("rb") as original:
                    written = True
                    copyfileobj(original, destination)
    except BaseException:
        if written:
            target.unlink(missing_ok=True)
        raise
    return report

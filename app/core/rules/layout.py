from docx.oxml.ns import qn

from app.core.oxml_helpers import (
    BLANK_SPACE, P_ORDER, PPR, R, RPR, T, TAB, TC,
    ensure_property, paragraph_text, set_first_indent, set_text,
)


def apply_indent(paragraph, style) -> bool:
    if (
        not style.known or style.title or style.numbered
        or style.alignment == "center" or style.page_break_before
        or paragraph.find(f'./{PPR}/{qn("w:sectPr")}') is not None
        or any(True for _ in paragraph.iterancestors(TC))
        or not paragraph_text(paragraph).strip()
    ):
        return False
    changed = _remove_manual_padding(paragraph)
    return set_first_indent(paragraph) or changed


def _remove_manual_padding(paragraph) -> bool:
    changed = False
    for run in paragraph:
        if run.tag == PPR:
            continue
        if run.tag != R:
            break
        for item in list(run):
            if item.tag == RPR:
                continue
            if item.tag == TAB:
                run.remove(item)
                changed = True
                continue
            if item.tag != T:
                return changed
            old = item.text or ""
            value = old.lstrip(BLANK_SPACE)
            if value != old:
                set_text(item, value)
                changed = True
            if value:
                return changed
    return changed


def fix_exact_spacing(paragraph, style) -> bool:
    if not style.exact_line_spacing:
        return False
    spacing = ensure_property(paragraph, PPR, "spacing", P_ORDER)
    spacing.set(qn("w:lineRule"), "auto")
    spacing.set(qn("w:line"), "360")
    return True

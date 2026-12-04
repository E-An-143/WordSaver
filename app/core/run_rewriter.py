"""Apply text edits in place, with character owners tied to original w:t nodes."""

from bisect import bisect_right
from collections import defaultdict
from copy import deepcopy
from difflib import SequenceMatcher
from itertools import groupby

from docx.oxml.ns import qn
from lxml import etree

from app.core.guard import GuardError, mask_text, protected_spans
from app.core.oxml_helpers import COMMENTS, PPR, R, RPR, R_ORDER, T, ensure_property, set_text
from app.core.rules import invisible_chars, markdown_clean, punctuation, spacing

MAX_EDIT_CHARS = 8192
_MARKER = COMMENTS | frozenset(map(qn, ("w:bookmarkStart", "w:bookmarkEnd", "w:proofErr")))
_ATOM = object()


def editable_groups(paragraph):
    # A hyperlink, marker, note, break or drawing is a barrier. Only direct
    # paragraph runs participate, so a rewrite cannot cross an inline anchor.
    tokens = []
    for item in paragraph:
        if item.tag == R:
            tokens.extend(
                node if node.tag == T else None if node.tag in _MARKER else _ATOM
                for node in item if node.tag != RPR
            )
        elif item.tag != PPR:
            tokens.append(None if item.tag in _MARKER else _ATOM)

    _check_literals_at_markers(tokens)
    visible = [index for index, token in enumerate(tokens)
               if token is _ATOM or (token is not None and token.text)]
    leading = visible[0] if visible else -1
    trailing = visible[-1] if visible else -1
    cursor = 0
    for is_text, stretch in groupby(tokens, key=lambda node: node is not None and node is not _ATOM):
        group = list(stretch)
        if is_text:
            yield group, cursor <= leading, cursor + len(group) > trailing
        cursor += len(group)


def _check_literals_at_markers(tokens):
    for hard_break, group in groupby(tokens, key=lambda token: token is _ATOM):
        if hard_break:
            continue
        parts, boundaries = [], []
        length = 0
        for item in group:
            if item is None:
                boundaries.append(length)
            elif item.text:
                parts.append(item.text)
                length += len(item.text)
        if any(0 < boundary < length for boundary in boundaries):
            if length > MAX_EDIT_CHARS:
                raise GuardError(f"此段落的连续文字超过 {MAX_EDIT_CHARS} 个字符，已保留原样。")
            for start, end, _ in protected_spans("".join(parts)):
                next_boundary = bisect_right(boundaries, start)
                if next_boundary < len(boundaries) and boundaries[next_boundary] < end:
                    raise GuardError("为保留书签、批注等标记的位置，已跳过此段落。")


def _text_changes(value, flags, nodes):
    original_parts = [node.text or "" for node in nodes]
    original = "".join(original_parts)
    owners = [index for index, part in enumerate(original_parts) for _ in part]
    pieces = [[] for _ in nodes]
    emphasis = [[] for _ in nodes]
    matcher = SequenceMatcher(None, original, value, autojunk=False)
    for opcode, start, end, result_start, result_end in matcher.get_opcodes():
        old_length = end - start
        new_length = result_end - result_start
        for offset in range(new_length):
            if opcode == "insert":
                # Prefer the preceding visible owner. At a group's start use
                # the first visible run, never a run over an anchor.
                owner = owners[max(0, start - 1)] if owners else 0
            else:
                owner = owners[start + offset * old_length // new_length]
            pieces[owner].append(value[result_start + offset])
            emphasis[owner].append(flags[result_start + offset])
    return [(node, "".join(part), marks) for node, part, marks in zip(nodes, pieces, emphasis, strict=True)]


def _bold_run(run, replacements):
    properties = run.find(RPR)
    siblings = []
    for item in list(run):
        if item is properties:
            continue
        if item in replacements:
            value, flags = replacements[item]
            for index, (bold, group) in enumerate(groupby(zip(value, flags, strict=True), key=lambda pair: pair[1])):
                node = item if index == 0 else deepcopy(item)
                set_text(node, "".join(char for char, _ in group))
                siblings.append((bold, node))
        else:
            siblings.append((False, item))
    parent = run.getparent()
    position = parent.index(run)
    for bold, segment in groupby(siblings, key=lambda pair: pair[0]):
        new_run = etree.Element(R, attrib=dict(run.attrib))
        if properties is not None:
            new_run.append(deepcopy(properties))
        if bold:
            ensure_property(new_run, RPR, "b", R_ORDER).attrib.clear()
        for _, node in segment:
            new_run.append(node)
        parent.insert(position, new_run)
        position += 1
    parent.remove(run)


def _remap_bold(marked, value, flags):
    if not any(flags):
        return [False] * len(value)
    if marked == value:
        return flags
    remapped = []
    for operation, a, b, c, d in SequenceMatcher(None, marked, value, autojunk=False).get_opcodes():
        if operation == "equal":
            remapped.extend(flags[a:b])
        elif operation == "insert":
            inherited = 0 < a < len(flags) and flags[a - 1] and flags[a]
            remapped.extend([inherited] * (d - c))
        elif operation == "replace":
            remapped.extend(flags[a + i * (b - a) // (d - c)] for i in range(d - c))
    return remapped


def rewrite_paragraph(paragraph, rules) -> list[str]:
    """Plan every group first. Guard failure leaves all paragraph XML intact."""
    planned = []
    changed = set()
    for nodes, at_start, at_end in editable_groups(paragraph):
        original = "".join(node.text or "" for node in nodes)
        if not original:
            continue
        if len(original) > MAX_EDIT_CHARS:
            raise GuardError(f"此段落的连续文字超过 {MAX_EDIT_CHARS} 个字符，已保留原样。")
        mask = mask_text(original)
        value = mask.text
        def apply(value, transforms):
            for key, enabled, transform in transforms:
                if enabled:
                    next_value = transform(value)
                    if next_value != value:
                        changed.add(key)
                    value = next_value
            return value

        cleaned = apply(value, (
            ("encoding", rules.encoding, invisible_chars.fix_encoding),
            ("hidden_chars", rules.hidden_chars, invisible_chars.remove_invisible),
            ("normalize_width", rules.normalize_width, invisible_chars.normalize_width),
        ))
        marked, flags = markdown_clean.clean_markdown(cleaned, rules.markdown, at_start)
        if cleaned != marked or any(flags):
            changed.add("markdown")
        value = apply(marked, (
            ("punctuation", rules.punctuation,
             punctuation.to_chinese if rules.direction == "en-zh" else punctuation.to_english),
            ("spacing", rules.spacing, lambda text: (
                spacing.chinese_spacing(text, mask) if rules.direction == "en-zh"
                else spacing.english_spacing(text, mask, unconverted=marked)
            )),
            ("trim_tail", rules.trim_tail and at_end, lambda text: text.rstrip(" \t\u00a0\u3000")),
        ))
        value, flags = mask.restore(value, _remap_bold(marked, value, flags))
        if value != original or any(flags):
            planned.extend(_text_changes(value, flags, nodes))

    bold_runs = defaultdict(dict)
    for node, value, flags in planned:
        if any(flags):
            bold_runs[node.getparent()][node] = (value, flags)
        elif value != (node.text or ""):
            set_text(node, value)
    for run, replacements in bold_runs.items():
        _bold_run(run, replacements)
    order = ("encoding", "hidden_chars", "normalize_width", "markdown", "punctuation", "spacing", "trim_tail")
    return [rule for rule in order if rule in changed]

import re

_HEADING = re.compile(r"^[ \t]{0,3}#{1,6}[ \t]+(?=\S)")
_BOLD = re.compile(r"(?<![\\*])\*\*(?=\S)([^*]*?[^*\s])\*\*(?!\*)")


def clean_markdown(value: str, mode: str, at_start: bool) -> tuple[str, list[bool]]:
    if mode == "off":
        return value, [False] * len(value)
    if at_start:
        value = _HEADING.sub("", value)
    chunks = []
    flags = []
    cursor = 0
    for match in _BOLD.finditer(value):
        before = value[cursor:match.start()]
        inner = match.group(1)
        chunks.extend((before, inner))
        flags.extend([False] * len(before))
        flags.extend([mode == "bold"] * len(inner))
        cursor = match.end()
    chunks.append(value[cursor:])
    flags.extend([False] * (len(value) - cursor))
    return "".join(chunks), flags

"""Mask literals using one private-use code point per occurrence."""

from dataclasses import dataclass
import re

# Bare commas delimit prose. Quoted file names can contain literal commas.
_TARGETS = re.compile(
    r"""(?P<url>(?<![a-z0-9+.-])(?:[a-z][a-z0-9+.-]*://|www\.)[^\s,<>"'“”‘’，。！？；、：（）【】《》{}\[\]]+)"""
    r"""|(?P<quoted_path>(?<=")(?:[a-z]:[\\/]|\\\\|/)[^"\r\n]+(?="))"""
    r"""|(?P<windows_file>(?:[a-z]:[\\/]|\\\\)"""
    r"""(?:[^<>:"\r\n|?*\\/\t,，。！？；、：（）【】《》{}\[\]]+[\\/])*"""
    r"""[^<>:"\r\n|?*\\/\t,，。！？；、：（）【】《》{}\[\]]+?(?:\.[a-z0-9]{1,12})+(?![a-z0-9_.-]))"""
    r"""|(?P<path>(?:[a-z]:[\\/]|\\\\|\.{1,2}[\\/]|(?<![\w/])/(?=[a-z0-9._-]))"""
    r"""[^\s,<>"'“”‘’，。！？；、：（）【】《》{}\[\]]+)"""
    r"|(?P<email>(?<![a-z0-9.!#$%&'*+/=?^_\x60{|}~-])[a-z0-9.!#$%&'*+/=?^_\x60{|}~-]+"
    r"@[a-z0-9-]+(?:\.[a-z0-9-]+)+)"
    r"""|(?P<cat>\{\{[^{}\r\n]+\}\}|\{[a-z0-9_][a-z0-9_.:-]*\}"""
    r"""|%%|%(?:\d+\$|\([a-z_]\w*\))?[-+ #0]*(?:\d+|\*)?(?:\.(?:\d+|\*))?[a-z]"""
    r"""|</?[a-z_][\w:.-]*(?:\s+[^<>\r\n]*?)?\s*/?>)"""
    r"|(?P<number>(?<![a-z0-9_])(?:v?\d+(?:\.\d+)+|\d+:\d+(?::\d+)?)(?![a-z0-9_]))"
    r"|(?P<abbreviation>(?<![a-z0-9_])(?:(?:[a-z]\.){2,}|"
    r"(?:mr|mrs|ms|dr|prof|st|sr|jr|vs|etc|fig|no|approx|dept|inc|ltd|jan|feb|"
    r"mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\.))",
    re.IGNORECASE,
)
_ASCII_WORD = re.compile(r"[a-z0-9]", re.IGNORECASE)
_START, _END = 0xF0000, 0xFFFFD


class GuardError(ValueError):
    pass


def _unquoted_end(value):
    depth = 0
    for index, char in enumerate(value):
        if char == "(":
            depth += 1
        elif char == ")":
            if depth == 0:
                return index
            depth -= 1
    return len(value)


def protected_spans(text):
    cursor = 0
    while (match := _TARGETS.search(text, cursor)) is not None:
        start, cursor = match.span()
        value = match.group()
        if match.lastgroup in {"url", "path"}:
            value = value[:_unquoted_end(value)].rstrip(".,!?;:")
            if start >= 2 and text[start - 2:start] == "**":
                value = value.removesuffix("**")
        if value:
            cursor = start + len(value)
            yield start, cursor, value


@dataclass(frozen=True)
class Mask:
    text: str
    slots: dict[str, str]

    @property
    def leading_words(self):
        return "".join(key for key, value in self.slots.items() if _ASCII_WORD.fullmatch(value[0]))

    @property
    def trailing_words(self):
        return "".join(key for key, value in self.slots.items() if _ASCII_WORD.fullmatch(value[-1]))

    @property
    def trailing_periods(self):
        return "".join(key for key, value in self.slots.items() if value.endswith("."))

    def restore(self, text: str, bold: list[bool]) -> tuple[str, list[bool]]:
        if len(text) != len(bold) or [char for char in text if char in self.slots] != list(self.slots):
            raise GuardError("为保留网址、文件路径等内容，已跳过此段落。")
        # A newly forged or transformed sentinel is also a reason to roll back.
        original_private = [char for char in self.text if _START <= ord(char) <= _END]
        processed_private = [char for char in text if _START <= ord(char) <= _END]
        if original_private != processed_private:
            raise GuardError("为保留网址、文件路径等内容，已跳过此段落。")
        parts = []
        flags = []
        for char, is_bold in zip(text, bold, strict=True):
            restored = self.slots.get(char, char)
            parts.append(restored)
            flags.extend([is_bold] * len(restored))
        return "".join(parts), flags


def mask_text(text: str) -> Mask:
    occupied = set(text)
    candidates = (chr(value) for value in range(_START, _END + 1) if chr(value) not in occupied)
    slots = {}
    chunks = []
    cursor = 0
    for start, end, value in protected_spans(text):
        try:
            token = next(candidates)
        except StopIteration as exc:
            raise GuardError("此段落有过多需要保留的内容，已跳过。") from exc
        chunks.extend((text[cursor:start], token))
        slots[token] = value
        cursor = end
    chunks.append(text[cursor:])
    return Mask("".join(chunks), slots)

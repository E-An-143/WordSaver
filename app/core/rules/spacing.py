import re

from app.core.guard import Mask
from app.core.rules.punctuation import HAN, parenthesis_pairs

_ASCII = "A-Za-z0-9"
_STRAIGHT_QUOTES = re.compile(
    r"""(?<!\\)"(?:[^"\\\r\n]|\\.)*"|(?<![\w\\])'(?:[^'\\\r\n]|\\.|(?<=\w)'(?=\w))*'(?!\w)"""
)


def chinese_spacing(value: str, mask: Mask) -> str:
    leading = re.escape(mask.leading_words)
    trailing = re.escape(mask.trailing_words)
    value = re.sub(r"(?<=[，。！？；：、])[ \u3000]+(?=\S)", "", value)
    value = re.sub(rf"([{HAN}])[ \u3000]*(?=[{_ASCII}{leading}])", r"\1 ", value)
    return re.sub(rf"([{_ASCII}{trailing}])[ \u3000]*(?=[{HAN}])", r"\1 ", value)


def _space_parentheses(value, source, lexical):
    word = re.compile(rf"[{_ASCII}{HAN}{lexical}]")
    positions = set()
    for start, end in parenthesis_pairs(source):
        localized = source[start] == "（" or source[end] == "）"
        # Adjacent ASCII parentheses may be function calls or suffixes like word(s).
        before = value[start - 1:start] if start else ""
        if not localized and before and not before.isspace():
            continue
        if word.fullmatch(before):
            positions.add(start)
        if word.fullmatch(value[end + 1:end + 2]):
            positions.add(end + 1)
    if positions:
        return "".join((" " if index in positions else "") + char for index, char in enumerate(value))
    return value


def english_spacing(value: str, mask: Mask, *, unconverted: str | None = None) -> str:
    lexical = re.escape("".join(mask.slots))
    # Chinese-to-English character translation preserves character positions.
    source = unconverted if unconverted is not None and len(unconverted) == len(value) else value
    value = _space_parentheses(value, source, lexical)
    value = value.replace("\u3000", " ")
    value = re.sub(r" {2,}", " ", value)
    value = re.sub(r" +(?=[,.;:!?])", "", value)
    value = _STRAIGHT_QUOTES.sub(
        lambda match: (" " if match.start() and value[match.start() - 1] in ":：" else "") + match[0],
        value,
    )
    value = re.sub(r"([:：])(?=[“‘「『])", r"\1 ", value)
    if mask.trailing_periods:
        abbreviations = re.escape(mask.trailing_periods)
        value = re.sub(rf"([{abbreviations}])(?=[{_ASCII}{HAN}])", r"\1 ", value)
    value = re.sub(
        rf"(?<=[{_ASCII}{HAN}{lexical}\])])([,;:!?]|\.(?!\.))"
        rf'(["”’\])]*)(?=[{_ASCII}{HAN}{lexical}])',
        r"\1\2 ", value,
    )
    return value

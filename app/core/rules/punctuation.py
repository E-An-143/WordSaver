import re

HAN = r"\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af"
HAN_CHAR = re.compile(f"[{HAN}]")
_HAN = rf"[{HAN}]"
_CHINESE_CONTEXT = rf"[{HAN}，。！？；：、）】》」』”’]"
_TO_ZH = dict(zip(",.!?;:", "，。！？；：", strict=True))
_TO_EN = str.maketrans({
    "，": ",", "。": ".", "．": ".", "！": "!", "？": "?", "；": ";", "：": ":",
    "、": ",", "（": "(", "）": ")", "【": "[", "】": "]", "［": "[", "］": "]",
    "「": '"', "」": '"', "『": "'", "』": "'", "《": "<", "》": ">",
    "｛": "{", "｝": "}", "　": " ", "＂": '"', "＇": "'",
})
_CONTEXTUAL_PUNCT = re.compile(r"(?<!\.)[,!?;:]|\.(?!\.)")
_WORD = re.compile(r"[A-Za-z0-9]")
_PARENTHESIS = re.compile(r"[()（）]")
_CALL_PREFIX = re.compile(r"[A-Za-z0-9_)\]]")
_OPERAND = r"(?:[A-Za-z]|[0-9]+(?:\.[0-9]+)?)"
_ARITHMETIC = re.compile(rf"\s*{_OPERAND}(?:\s*[+*/^=<>-]\s*{_OPERAND})+\s*")


def _quotes(value: str, glyphs: str, opening: str, closing: str) -> str:
    chars = list(value)
    pending = None
    for match in re.finditer(f"[{glyphs}]", value):
        index = match.start()
        prev = value[index - 1:index] if index else ""
        following = value[index + 1:index + 2]
        if glyphs.startswith("'") and _WORD.fullmatch(prev) and _WORD.fullmatch(following):
            continue
        char = match.group()
        if pending is None:
            if char != closing and following and not following.isspace():
                pending = index
            continue
        if char != opening and prev and not prev.isspace():
            context = value[max(0, pending - 8):index + 9]
            if HAN_CHAR.search(context):
                chars[pending], chars[index] = opening, closing
            pending = None
    return "".join(chars)


def parenthesis_pairs(value: str):
    pending = []
    for match in _PARENTHESIS.finditer(value):
        if match.group() in "(（":
            pending.append(match.start())
        elif pending:
            yield pending.pop(), match.start()


def _chinese_parentheses(value: str) -> str:
    chars = list(value)
    for start, end in parenthesis_pairs(value):
        if value[start] == "（" and value[end] == "）":
            continue
        if not HAN_CHAR.search(value, start + 1, end):
            ascii_call = (
                value[start] == "(" and value[end] == ")"
                and start > 0 and _CALL_PREFIX.fullmatch(value[start - 1])
            )
            if ascii_call or _ARITHMETIC.fullmatch(value, start + 1, end):
                continue
            before = value[:start].rstrip(" \t\u3000")[-1:]
            after = value[end + 1:].lstrip(" \t\u3000")[:1]
            if not any(re.fullmatch(_CHINESE_CONTEXT, edge) for edge in (before, after)):
                continue
        chars[start], chars[end] = "（", "）"
    return "".join(chars)


def to_chinese(value: str) -> str:
    if not HAN_CHAR.search(value):
        return value
    value = _chinese_parentheses(_quotes(_quotes(value, '"“”', "“", "”"), "'‘’", "‘", "’"))

    def punctuation(match):
        index = match.start()
        prev = value[:index].rstrip(" \t")
        following = value[index + 1:].lstrip(" \t")
        char = match.group()
        if char == "." and (prev.endswith(".") or following.startswith(".")):
            return char
        left = prev[-1:]
        right = following[:1]
        if re.fullmatch(_CHINESE_CONTEXT, left) or re.fullmatch(_HAN, right):
            return _TO_ZH[char]
        if char in ".!?" and (not right or right in "”’"):
            # An English phrase may end a Chinese sentence.
            clause = re.split(r"[。！？!?]|\.(?:\s|$)", prev)[-1]
            if HAN_CHAR.search(clause):
                return _TO_ZH[char]
        return char

    # Avoid doing unbounded prefix scans for individual punctuation marks.
    value = _CONTEXTUAL_PUNCT.sub(punctuation, value)
    value = re.sub(r"[ \u3000]+(?=[，。！？；：、）】》」』”’])", "", value)
    return re.sub(r"(?<=[（【《「『“‘])[ \u3000]+", "", value)


def to_english(value: str) -> str:
    return value.translate(_TO_EN)

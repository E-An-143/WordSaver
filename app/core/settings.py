from dataclasses import dataclass, replace

from app.schemas.models import Direction, MarkdownMode, WashRequest


@dataclass(frozen=True)
class Rules:
    direction: Direction = "en-zh"
    encoding: bool = False
    hidden_chars: bool = False
    normalize_width: bool = False
    markdown: MarkdownMode = "off"
    punctuation: bool = False
    spacing: bool = False
    trim_tail: bool = False
    indent: bool = False
    blank_paragraphs: bool = False
    max_blank: int = 1
    fonts: bool = False
    exact_line_spacing: bool = False
    east_asia_font: str = "宋体"
    western_font: str = "Times New Roman"


DEFAULT_RULES = Rules(
    encoding=True, hidden_chars=True, normalize_width=True, punctuation=True,
    spacing=True, trim_tail=True, indent=True, blank_paragraphs=True, fonts=True,
)

RULE_LABELS = {
    "encoding": "修复乱码",
    "hidden_chars": "删除不可见字符",
    "normalize_width": "字符宽度和空格",
    "markdown": "标题和加粗标记",
    "punctuation": "统一标点格式",
    "spacing": "调整文字中的空格",
    "trim_tail": "删除段落末尾的空格",
    "indent": "首行缩进",
    "blank_paragraphs": "删除多余的空白段落",
    "fonts": "中文字体和西文字体",
    "exact_line_spacing": "1.5 倍行距",
}


class FontSelectionError(ValueError):
    pass


def defaults_for_fonts(families: dict[str, str]) -> Rules:
    east_asia = families.get(DEFAULT_RULES.east_asia_font.casefold(), families.get("simsun", ""))
    western = families.get(DEFAULT_RULES.western_font.casefold(), "")
    return replace(DEFAULT_RULES, fonts=bool(east_asia and western),
                   east_asia_font=east_asia, western_font=western)


def configure(request: WashRequest, families: dict[str, str]) -> Rules:
    rules = replace(defaults_for_fonts(families), direction=request.direction,
                    **request.rules.model_dump(exclude_none=True))
    if request.rules.fonts is False:
        return rules
    east_asia = families.get(rules.east_asia_font.casefold())
    western = families.get(rules.western_font.casefold())
    if east_asia and western:
        return replace(rules, fonts=True, east_asia_font=east_asia, western_font=western)
    if request.rules.fonts or request.rules.east_asia_font or request.rules.western_font:
        raise FontSelectionError("请在「高级选项」中选择本机已安装的中文字体和西文字体。")
    return rules

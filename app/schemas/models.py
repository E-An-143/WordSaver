from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from typing_extensions import Annotated

Direction = Literal["en-zh", "zh-en"]
MarkdownMode = Literal["off", "remove", "bold"]
FontName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60,
                                            pattern=r"^[^\x00-\x1f\x7f]+$")]


class RuleOverrides(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    encoding: bool | None = None
    hidden_chars: bool | None = None
    normalize_width: bool | None = None
    markdown: MarkdownMode | None = None
    punctuation: bool | None = None
    spacing: bool | None = None
    trim_tail: bool | None = None
    indent: bool | None = None
    blank_paragraphs: bool | None = None
    fonts: bool | None = None
    exact_line_spacing: bool | None = None
    east_asia_font: FontName | None = None
    western_font: FontName | None = None


class WashRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    inspection_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    direction: Direction = "en-zh"
    rules: RuleOverrides = Field(default_factory=RuleOverrides)


class CleanupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    close: bool = False

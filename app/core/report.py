from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from html import escape
from pathlib import Path

from app.core.settings import RULE_LABELS

MAX_ENTRIES = 180
MAX_WARNINGS = 120
EXCERPT = 640
STORY_LABELS = {"body": "正文", "header": "页眉", "footer": "页脚"}
REPORT_CSS = Path(__file__).resolve().parents[1] / "static" / "css" / "report.css"


def _excerpt(value):
    return value if len(value) <= EXCERPT else value[:EXCERPT] + "…"


def diff_tokens(before, after):
    before, after = _excerpt(before), _excerpt(after)
    matcher = SequenceMatcher(None, before, after, autojunk=False)
    tokens = []
    for opcode, a, b, c, d in matcher.get_opcodes():
        if opcode == "equal":
            tokens.append({"type": "equal", "text": before[a:b]})
        if opcode in {"replace", "delete"}:
            tokens.append({"type": "remove", "text": before[a:b]})
        if opcode in {"replace", "insert"}:
            tokens.append({"type": "add", "text": after[c:d]})
    return tokens


@dataclass
class WashReport:
    filename: str
    changes: list = field(default_factory=list)
    rules: Counter = field(default_factory=Counter)
    warning_counts: Counter = field(default_factory=Counter)
    warnings: list = field(default_factory=list)
    changed: int = 0

    def warn(self, location, code, message):
        self.warning_counts[code] += 1
        if len(self.warnings) < MAX_WARNINGS:
            self.warnings.append({"location": location, "code": code, "message": message})

    def record(self, location, before, after, rule_keys, details=()):
        self.changed += 1
        keys = list(dict.fromkeys(rule_keys))
        self.rules.update(keys)
        if len(self.changes) < MAX_ENTRIES:
            self.changes.append({
                "location": location,
                "rules": [{"key": key, "label": RULE_LABELS[key]} for key in keys],
                "before": _excerpt(before),
                "after": _excerpt(after),
                "diff": diff_tokens(before, after) if before != after else [],
                "details": list(details),
                "excerpt": len(before) > EXCERPT or len(after) > EXCERPT,
            })

    def to_dict(self):
        return {
            "filename": self.filename,
            "changed": self.changed,
            "rules": [{"key": key, "label": RULE_LABELS[key], "count": count}
                      for key, count in self.rules.items()],
            "warning_count": sum(self.warning_counts.values()),
            "warning_counts": dict(self.warning_counts),
            "warnings": self.warnings,
            "changes": self.changes,
            "omitted_changes": self.changed - len(self.changes),
            "omitted_warnings": sum(self.warning_counts.values()) - len(self.warnings),
        }


def _visible(value):
    return value.translate(str.maketrans({
        "\u200b": "⟦零宽空格⟧", "\u00ad": "⟦可选连字符⟧", "\ufeff": "⟦零宽不间断空格⟧",
        "\u2060": "⟦不换行连接符⟧", "\u00a0": "⟦不间断空格⟧", "\t": "⟦制表符⟧",
    }))


def _entry(change):
    delta = []
    tags = {"equal": "span", "remove": "del", "add": "ins"}
    for token in change["diff"]:
        tag = tags[token["type"]]
        text = _visible(token["text"])
        if tag != "span":
            text = text.replace("\n", "↵")
            if text and not text.strip(" "):
                text = "␠" * len(text)
        delta.append(f"<{tag}>{escape(text)}</{tag}>")
    rules = "".join(f"<span>{escape(rule['label'])}</span>" for rule in change["rules"])
    note = "".join(f"<li>{escape(item)}</li>" for item in change["details"])
    compare = "".join(
        f"<div><strong>{label}</strong><pre>{escape(_visible(change[key])) or '（空）'}</pre></div>"
        for key, label in (("before", "整理前"), ("after", "整理后"))
    )
    inline = f'<pre class="diff">{"".join(delta)}</pre>' if delta else ""
    excerpt = "<p class='meta'>仅显示段落开头。</p>" if change["excerpt"] else ""
    return (
        f'<article><h3>{escape(change["location"])}</h3><div class="rules">{rules}</div>'
        f'{f"<ul>{note}</ul>" if note else ""}{inline}'
        f'<details><summary>比较整理前后</summary><div class="compare">{compare}</div></details>'
        f'{excerpt}</article>'
    )


def render_html(reports, direction):
    language = "中文格式" if direction == "en-zh" else "英文格式"
    chunks = [
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">""",
        "<title>Word 格式整理报告</title>",
        f"<style>{REPORT_CSS.read_text(encoding='utf-8')}</style></head><body><main>",
        "<header><p class='product'>Word 格式整理</p><h1>整理报告</h1>",
        f"<p>标点和空格 · {language}</p></header>",
    ]
    for report in reports:
        chunks.append(f'<section><h2>{escape(report["filename"])}</h2>')
        if "error" in report:
            chunks.append(f'<p class="warning">{escape(report["error"])}</p></section>')
            continue
        chunks.append(f'<p class="meta">{report["changed"]} 个段落已更改 · {report["warning_count"]} 条提示</p>')
        for item in report["warnings"]:
            chunks.append(f'<p class="warning">{escape(item["location"])} · {escape(item["message"])}</p>')
        chunks.extend(_entry(change) for change in report["changes"])
        if report["omitted_changes"]:
            chunks.append(f'<p class="meta">另有 {report["omitted_changes"]} 个已更改的段落未显示。</p>')
        if report["omitted_warnings"]:
            chunks.append(f'<p class="meta">另有 {report["omitted_warnings"]} 条提示未显示。</p>')
        chunks.append("</section>")
    chunks.append("</main></body></html>")
    return "".join(chunks)

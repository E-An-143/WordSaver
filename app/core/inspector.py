from pathlib import Path

from docx.oxml.ns import qn

from app.core.oxml_helpers import P, StyleIndex, own_elements, paragraph_risks, paragraph_text
from app.core.sniffer import open_package, story_root, validate_payloads, xml_part

RISK_MESSAGES = {
    "revisions": "有 {count} 个段落包含尚未接受或拒绝的修订，整理时会保留这些段落。",
    "comments": "有 {count} 个段落含有批注，整理时会保留批注和它标记的范围。",
    "formulas": "有 {count} 个段落含有公式，整理时会保留这些段落。",
    "fields": "有 {count} 个段落包含域代码或域结果，整理时会保留这些段落。",
    "unsupported": "有 {count} 个段落含有内容控件、文本框等内容，整理时会保留这些段落。",
}


def styles_for(archive, package):
    return StyleIndex(xml_part(archive, package.styles) if package.styles else None)


def inspect_document(path: Path):
    counts = dict.fromkeys((
        "paragraphs", "characters", "tables", "headers", "footers", "revisions",
        "comments", "formulas", "fields", "unsupported", "images", "exact_spacing", "soft_breaks",
    ), 0)
    with open_package(path) as (archive, package):
        validate_payloads(archive)
        styles = styles_for(archive, package)
        for story in package.stories:
            root = story_root(archive, story)
            if story.kind != "body":
                counts[f"{story.kind}s"] += 1
            counts["tables"] += sum(1 for _ in root.iter(qn("w:tbl")))
            paragraphs = list(root.iter(P))
            counts["paragraphs"] += len(paragraphs)
            for paragraph, risk in zip(paragraphs, paragraph_risks(paragraphs), strict=True):
                counts["characters"] += len(paragraph_text(paragraph))
                counts["revisions"] += risk.revision
                counts["comments"] += risk.comment
                counts["formulas"] += risk.formula
                counts["fields"] += risk.field
                counts["unsupported"] += risk.unsupported
                counts["exact_spacing"] += styles.resolve(paragraph).exact_line_spacing
                for node in own_elements(paragraph):
                    counts["images"] += node.tag == qn("w:drawing")
                    counts["soft_breaks"] += node.tag == qn("w:cr") or (
                        node.tag == qn("w:br")
                        and node.get(qn("w:type"), "textWrapping") == "textWrapping"
                    )
    warnings = [
        {"code": key, "message": message.format(count=counts[key]), "count": counts[key]}
        for key, message in RISK_MESSAGES.items() if counts[key]
    ]
    return {"counts": dict(counts), "warnings": warnings}

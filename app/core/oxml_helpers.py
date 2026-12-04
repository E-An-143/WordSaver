"""Read WordprocessingML constraints without rewriting paragraph objects."""

from dataclasses import dataclass

from docx.oxml.ns import qn
from lxml import etree

P, PPR, R, RPR, T = map(qn, ("w:p", "w:pPr", "w:r", "w:rPr", "w:t"))
TC, TAB, BR = map(qn, ("w:tc", "w:tab", "w:br"))
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"

REVISIONS = frozenset(map(qn, (
    "w:ins", "w:del", "w:moveFrom", "w:moveTo", "w:moveFromRangeStart", "w:moveFromRangeEnd",
    "w:moveToRangeStart", "w:moveToRangeEnd", "w:pPrChange", "w:rPrChange", "w:delText",
    "w:cellIns", "w:cellDel", "w:cellMerge", "w:customXmlInsRangeStart",
    "w:tblPrChange", "w:tblGridChange", "w:trPrChange", "w:tcPrChange", "w:sectPrChange",
    "w:numberingChange",
    "w:customXmlInsRangeEnd", "w:customXmlDelRangeStart", "w:customXmlDelRangeEnd",
    "w:customXmlMoveFromRangeStart", "w:customXmlMoveFromRangeEnd",
    "w:customXmlMoveToRangeStart", "w:customXmlMoveToRangeEnd",
)))
COMMENTS = frozenset(map(qn, ("w:commentRangeStart", "w:commentRangeEnd", "w:commentReference")))
MATH = frozenset(map(qn, ("m:oMath", "m:oMathPara")))
FIELDS = frozenset(map(qn, ("w:instrText", "w:fldChar", "w:fldSimple")))
UNSUPPORTED = frozenset(map(qn, (
    "w:sdt", "w:customXml", "w:txbxContent", "w:altChunk",
    "w:permStart", "w:permEnd",
))) | {"{http://schemas.openxmlformats.org/markup-compatibility/2006}AlternateContent"}
P_ORDER = """pStyle keepNext keepLines pageBreakBefore framePr widowControl numPr suppressLineNumbers
pBdr shd tabs suppressAutoHyphens kinsoku wordWrap overflowPunct topLinePunct autoSpaceDE autoSpaceDN
bidi adjustRightInd snapToGrid spacing ind contextualSpacing mirrorIndents suppressOverlap jc textDirection
textAlignment textboxTightWrap outlineLvl divId cnfStyle rPr sectPr pPrChange""".split()
R_ORDER = """rStyle rFonts b bCs i iCs caps smallCaps strike dstrike outline shadow emboss imprint
noProof snapToGrid vanish webHidden color spacing w kern position sz szCs highlight u effect bdr shd fitText
vertAlign rtl cs em lang eastAsianLayout specVanish oMath rPrChange""".split()
BLANK_SPACE = " \t\u00a0\u3000"
_BLANK_LAYOUT_PROPS = frozenset(qn(f"w:{name}") for name in (
    "pStyle", "keepNext", "keepLines", "widowControl", "suppressLineNumbers",
    "tabs", "suppressAutoHyphens", "kinsoku", "wordWrap", "overflowPunct", "topLinePunct",
    "autoSpaceDE", "autoSpaceDN", "bidi", "adjustRightInd", "snapToGrid",
    "spacing", "ind", "contextualSpacing", "mirrorIndents", "suppressOverlap",
    "jc", "textDirection", "textAlignment", "textboxTightWrap", "rPr",
))
_VISIBLE_BLANK_LAYOUT = ("framePr", "pBdr", "shd")
_BLANK_PROTECTED_DESCENDANTS = REVISIONS | frozenset(map(qn, ("w:bdr", "w:shd", "w:highlight")))


def own_elements(paragraph):
    for child in paragraph:
        if child.tag != P:
            yield child
            yield from _non_paragraph_descendants(child)


def _non_paragraph_descendants(parent):
    for child in parent:
        if child.tag != P:
            yield child
            yield from _non_paragraph_descendants(child)


def paragraph_text(paragraph) -> str:
    values = []
    for node in own_elements(paragraph):
        if node.tag == T:
            values.append(node.text or "")
        elif node.tag == TAB and node.getparent().tag == R:
            values.append("\t")
        elif node.tag in (BR, qn("w:cr")):
            values.append("\n")
    return "".join(values)


def set_text(node, value: str):
    node.text = value
    if value and (value[0].isspace() or value[-1].isspace()):
        node.set(XML_SPACE, "preserve")
    else:
        node.attrib.pop(XML_SPACE, None)


def ensure_property(owner, container_tag, name, order):
    props = owner.find(container_tag)
    if props is None:
        props = etree.Element(container_tag)
        owner.insert(0, props)
    found = props.find(qn(f"w:{name}"))
    if found is not None:
        return found
    target = order.index(name)
    found = etree.Element(qn(f"w:{name}"))
    for index, child in enumerate(props):
        local = child.tag.rsplit("}", 1)[-1] if isinstance(child.tag, str) else ""
        if local in order and order.index(local) > target:
            props.insert(index, found)
            break
    else:
        props.append(found)
    return found


def set_fonts(run, east_asia: str, western: str) -> bool:
    fonts = ensure_property(run, RPR, "rFonts", R_ORDER)
    before = dict(fonts.attrib)
    for slot, name in (("eastAsia", east_asia), ("ascii", western), ("hAnsi", western), ("cs", western)):
        fonts.set(qn(f"w:{slot}"), name)
    for slot in ("eastAsiaTheme", "asciiTheme", "hAnsiTheme", "cstheme", "csTheme"):
        fonts.attrib.pop(qn(f"w:{slot}"), None)
    return before != dict(fonts.attrib)


def set_first_indent(paragraph) -> bool:
    indent = ensure_property(paragraph, PPR, "ind", P_ORDER)
    before = dict(indent.attrib)
    for attr in ("firstLine", "hanging", "hangingChars"):
        indent.attrib.pop(qn(f"w:{attr}"), None)
    indent.set(qn("w:firstLineChars"), "200")
    return before != dict(indent.attrib)


def is_empty(paragraph) -> bool:
    # Word copies ordinary formatting onto blank paragraphs. Keep structural
    # and unknown properties, as well as any inline content besides spaces.
    for child in paragraph:
        if child.tag == PPR:
            if child.attrib or any(prop.tag not in _BLANK_LAYOUT_PROPS for prop in child):
                return False
            if any(node.tag in _BLANK_PROTECTED_DESCENDANTS for node in child.iterdescendants()):
                return False
        elif child.tag != R or any(
            node.tag not in (RPR, T) or (node.tag == T and (node.text or "").strip(BLANK_SPACE))
            for node in child
        ):
            return False
    return True


def on(element) -> bool:
    return element is not None and element.get(qn("w:val"), "1") not in {"0", "false", "off"}


def _value(block, name):
    node = block.find(qn(f"w:{name}")) if block is not None else None
    return node.get(qn("w:val")) if node is not None else None


@dataclass(frozen=True)
class ParagraphStyle:
    title: bool
    numbered: bool
    alignment: str
    page_break_before: bool
    exact_line_spacing: bool
    known: bool
    visible_blank_layout: bool = False


class StyleIndex:
    def __init__(self, root):
        self.styles = {}
        self.default_id = ""
        self._chains = {}
        self.defaults = None
        if root is not None:
            self.defaults = root.find(f'./{qn("w:docDefaults")}/{qn("w:pPrDefault")}/{PPR}')
            for style in root.findall(qn("w:style")):
                if style.get(qn("w:type")) == "paragraph":
                    key = style.get(qn("w:styleId"), "")
                    self.styles[key] = style
                    if style.get(qn("w:default"), "0") in {"1", "true", "on"}:
                        self.default_id = key

    def style_id(self, paragraph):
        return _value(paragraph.find(PPR), "pStyle") or self.default_id

    def _based_on(self, style_id):
        if style_id in self._chains:
            return self._chains[style_id]
        key = style_id
        chain = []
        names = []
        visited = set()
        while style_id in self.styles and style_id not in visited:
            visited.add(style_id)
            style = self.styles[style_id]
            chain.append(style.find(PPR))
            names.append(_value(style, "name") or style_id)
            style_id = _value(style, "basedOn") or ""
        self._chains[key] = chain, names
        return chain, names

    def resolve(self, paragraph) -> ParagraphStyle:
        style_id = self.style_id(paragraph)
        chain, names = self._based_on(style_id)
        blocks = [paragraph.find(PPR), *chain, self.defaults]

        def first(name):
            key = qn(f"w:{name}")
            for block in blocks:
                node = block.find(key) if block is not None else None
                if node is not None:
                    return node
            return None

        outline = first("outlineLvl")
        title = outline is not None and outline.get(qn("w:val"), "9") != "9"
        roles = ("heading", "title", "subtitle", "caption", "toc", "标题", "题注", "目录")
        title = title or any(name.casefold().startswith(roles) for name in [style_id, *names])
        numbered = first("numPr") is not None or any(
            name.casefold().startswith(("list", "列表")) for name in [style_id, *names]
        )
        align = first("jc")
        # Word inherits spacing attributes individually.
        line_rule = next(
            (value for block in blocks if block is not None
             and (spacing := block.find(qn("w:spacing"))) is not None
             and (value := spacing.get(qn("w:lineRule"))) is not None),
            "",
        )
        return ParagraphStyle(
            title, numbered, align.get(qn("w:val"), "left") if align is not None else "left",
            on(first("pageBreakBefore")), line_rule == "exact", not style_id or bool(chain),
            visible_blank_layout=any(first(name) is not None for name in _VISIBLE_BLANK_LAYOUT),
        )


@dataclass(frozen=True)
class ParagraphRisk:
    revision: bool = False
    field: bool = False
    formula: bool = False
    comment: bool = False
    unsupported: bool = False

    @property
    def protected(self):
        return self.revision or self.field or self.formula or self.unsupported


def paragraph_risks(paragraphs):
    """Track complex field and move ranges between paragraphs in the same story."""
    fields = {}
    revisions = {}
    structural_changes = {}
    tracked_properties = frozenset(map(qn, ("w:tblPr", "w:tblGrid", "w:trPr", "w:tcPr")))
    for paragraph in paragraphs:
        # A field or move cannot extend out of its own story or into a nested cell.
        container = paragraph.getparent()
        depth = fields.get(container, 0)
        ranges = revisions.setdefault(container, set())
        nodes = list(own_elements(paragraph))
        tags = {node.tag for node in nodes}
        ancestry = list(paragraph.iterancestors())
        ancestors = {node.tag for node in ancestry}
        for ancestor in ancestry:
            if ancestor.tag in {TC, qn("w:tr"), qn("w:tbl")} and ancestor not in structural_changes:
                structural_changes[ancestor] = any(
                    node.tag in REVISIONS for props in ancestor if props.tag in tracked_properties
                    for node in props.iter()
                )
        field = depth > 0 or bool(tags & FIELDS)
        revision = bool(ranges or (tags | ancestors) & REVISIONS
                        or any(structural_changes.get(ancestor) for ancestor in ancestry))
        for node in nodes:
            if node.tag == qn("w:fldChar"):
                kind = node.get(qn("w:fldCharType"))
                if kind == "begin":
                    depth += 1
                elif kind == "end":
                    depth = max(0, depth - 1)
            if node.tag in REVISIONS:
                local = node.tag.rsplit("}", 1)[-1]
                identifier = node.get(qn("w:id"))
                if local.endswith("RangeStart"):
                    ranges.add((local.removesuffix("Start"), identifier))
                elif local.endswith("RangeEnd"):
                    ranges.discard((local.removesuffix("End"), identifier))
        fields[container] = depth
        yield ParagraphRisk(
            revision, field, bool(tags & MATH), bool(tags & COMMENTS),
            bool((tags | ancestors) & UNSUPPORTED),
        )

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field


def _style_from_usermark(usermark: str | None) -> str:
    if not usermark:
        return ""
    styles: list[str] = []
    for tok in usermark.replace("!", "").split():
        up = tok.upper()
        if up == "B":
            styles.append("font-weight:bold")
        elif up == "I":
            styles.append("font-style:italic")
        elif up == "U":
            styles.append("text-decoration:underline")
        elif up in ("A-L", "AL"):
            styles.append("text-align:left")
        elif up in ("A-C", "AC"):
            styles.append("text-align:center")
        elif up in ("A-R", "AR"):
            styles.append("text-align:right")
        elif up.startswith("BC0X") and len(up) >= 10:
            styles.append(f"background-color:#{up[4:10]}")
        elif up.startswith("0X") and len(up) >= 8:
            styles.append(f"color:#{up[2:8]}")
        elif up.startswith("F-"):
            n = up[2:].strip()
            if n.isdigit():
                styles.append(f"font-size:{n}pt")
    return ";".join(styles)


_STYLE_ALLOW = {
    "text-align", "vertical-align", "width", "height", "min-width", "max-width",
    "font-size", "font-weight", "font-style", "font-family", "color",
    "background-color", "line-height", "letter-spacing", "white-space",
    "padding", "padding-top", "padding-bottom", "padding-left", "padding-right",
    "margin", "margin-top", "margin-bottom", "margin-left", "margin-right",
    "border", "border-top", "border-bottom", "border-left", "border-right",
    "border-color", "border-width", "border-style", "text-decoration",
}
_STYLE_BAD = ("url(", "expression", "javascript:", "@import", "\\")


def attr(el, name: str) -> str:
    v = el.get(name)
    if v is not None:
        return v
    lower = name.lower()
    for k, val in el.attrib.items():
        if _strip_ns(k).lower() == lower:
            return val
    return ""


def sanitize_style(raw: str) -> str:
    out = []
    for decl in str(raw or "").split(";"):
        if ":" not in decl:
            continue
        prop, _, val = decl.partition(":")
        prop, val = prop.strip().lower(), val.strip()
        if prop not in _STYLE_ALLOW or not val:
            continue
        low = val.lower()
        if any(b in low for b in _STYLE_BAD):
            continue
        out.append(f"{prop}:{val}")
    return ";".join(out)


def source_classes(el) -> list[str]:
    raw = attr(el, "class")
    return [c for c in re.split(r"\s+", str(raw or "").strip()) if c][:4]


_ALIGN_CLASS = {"LEFT": "ta-l", "CENTER": "ta-c", "RIGHT": "ta-r", "JUSTIFY": "ta-j"}
_VALIGN_CLASS = {"TOP": "va-t", "BOTTOM": "va-b"}


def _cell_style(el: ET.Element) -> tuple[str, list[str]]:
    styles: list[str] = []
    classes: list[str] = []
    align = (attr(el, "ALIGN")).upper()
    if align in _ALIGN_CLASS:
        classes.append(_ALIGN_CLASS[align])
    valign = (attr(el, "VALIGN")).upper()
    if valign in _VALIGN_CLASS:
        classes.append(_VALIGN_CLASS[valign])
    width = attr(el, "WIDTH")
    if width and width.isdigit():
        styles.append(f"width:{width}px")
    um = _style_from_usermark(attr(el, "USERMARK"))
    if um:
        styles.append(um)
    inline = sanitize_style(attr(el, "style"))
    if inline:
        styles.append(inline)
    classes.extend(source_classes(el))
    return ";".join(styles), classes


_SUBHEAD_RE = re.compile(r"^[가나다라마바사아자차카타파하]\.\s+\S")


def _cr_to_html(text: str) -> str:
    parts = re.split(r"&cr;|&#13;", text)
    return "<br>".join(html.escape(p) for p in parts)


_PLACEHOLDER_RE = re.compile(r"\[\[(\*{3,}|O{3,}|o{3,}|ㅇ{3,})\]\]")


def mark_placeholders(escaped_html: str, counter: dict | None = None) -> str:
    def rep(m):
        kind = "num" if m.group(1).startswith("*") else "text"
        n = 0
        if counter is not None:
            counter[kind] = counter.get(kind, 0) + 1
            counter["n"] = n = counter.get("n", 0) + 1
        title = "숫자 칸" if kind == "num" else "문구 칸"
        return (f'<span class="dsd-ph dsd-ph-{kind}" id="dsd-ph-{n}" data-ph="{kind}" '
                f'title="{title}">{m.group(0)}</span>')
    return _PLACEHOLDER_RE.sub(rep, escaped_html)


@dataclass
class RenderResult:
    html: str
    cells: dict[str, dict] = field(default_factory=dict)
    toc: list[dict] = field(default_factory=list)
    doc_name: str = ""
    placeholders: dict = field(default_factory=dict)


from html.parser import HTMLParser


def _strip_ns(tag: str) -> str:
    if "}" in tag:
        tag = tag.rsplit("}", 1)[-1]
    return tag.rsplit(":", 1)[-1] if ":" in tag else tag


class HTMLToETBuilder(HTMLParser):
    def __init__(self):
        super().__init__()
        self.root = ET.Element("DOCUMENT")
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        tag_upper = _strip_ns(tag).upper()
        elem = ET.Element(tag_upper, {k: str(v or "") for k, v in attrs})
        self.stack[-1].append(elem)
        if tag_upper not in ("BR", "IMG", "HR", "INPUT", "COL", "META", "LINK", "PGBRK"):
            self.stack.append(elem)

    def handle_endtag(self, tag):
        tag_upper = _strip_ns(tag).upper()
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag_upper:
                self.stack = self.stack[:i]
                break

    def handle_data(self, data):
        if self.stack and data:
            if len(self.stack[-1]) == 0:
                self.stack[-1].text = (self.stack[-1].text or "") + data
            else:
                self.stack[-1][-1].tail = (self.stack[-1][-1].tail or "") + data


_ADDR_ATTR = re.compile(r' data-(?:cell|para)-id="[^"]*"')


class Renderer:

    _TRANSPARENT = {
        "DOCUMENT",
        "DOCUMENT-HEADER",
        "BODY",
        "TBODY",
        "THEAD",
        "APPENDIX",
        "EXTRACTION",
        "LIBRARY",
        "INSERTION",
    }
    _HIDDEN = {
        "COMPANY-NAME",
        "COMMENT",
        "WARNING",
        "SUMMARY",
        "FORMULA-VERSION",
        "FILENAME",
        "LIBRARYLIST",
    }

    def __init__(self, resolve_image=None, manifest_index=None, slots=False, form_notes=None):
        self._form_notes = form_notes
        self._slots = slots
        self._slot_index: dict = {}
        self._resolve_image = resolve_image or (lambda n: "")
        self._manifest = manifest_index
        self._out: list[str] = []
        self._cells: dict[str, dict] = {}
        self._toc: list[dict] = []
        self._table_idx = -1
        self._tbl_depth = 0
        self._p_depth = 0
        self._para_seq = -1
        self._assoc_titles: dict[str, str] = {}
        self._row_idx = 0
        self._col_idx = 0
        self._doc_name = ""

    def render(self, xml_text: str) -> RenderResult:
        try:
            root = ET.fromstring(xml_text)
        except Exception:
            builder = HTMLToETBuilder()
            builder.feed(xml_text)
            root = builder.root
        parents = {child: parent for parent in root.iter() for child in parent}
        if self._slots:
            self._slot_index = {e: i for i, e in enumerate(
                x for x in root.iter() if isinstance(x.tag, str) and _strip_ns(x.tag).upper() == "INSERTION")}
        self._note_slots = {}
        self._note_blocks = []
        self._ph = {}
        assigned = set()
        for node in root.iter():
            aid = attr(node, "AASSOCNOTE")
            if not aid or aid in assigned:
                continue
            target = node
            ancestor = node
            in_note = False
            while ancestor in parents:
                ancestor = parents[ancestor]
                if _strip_ns(ancestor.tag).upper() == "NOTE":
                    in_note = True
                if _strip_ns(ancestor.tag).upper() == "TABLE":
                    target = ancestor
            if not in_note:
                assigned.add(aid)
                self._note_slots.setdefault(target, []).append(aid)
        self._walk(root)
        if self._form_notes and assigned and not any(
                isinstance(x.tag, str) and _strip_ns(x.tag).upper() == "NOTE" for x in root.iter()):
            self._borrow_notes(assigned)
        output = "".join(self._out)
        for aid, marker, block in self._note_blocks:
            slot = self._note_slot(aid)
            if slot in output:
                output = output.replace(slot, block, 1).replace(marker, "")
            else:
                output = output.replace(marker, block)
        for aids in self._note_slots.values():
            for aid in aids:
                output = output.replace(self._note_slot(aid), "")
        return RenderResult(
            html=output,
            cells=self._cells,
            toc=self._toc,
            doc_name=self._doc_name,
            placeholders={"num": self._ph.get("num", 0), "text": self._ph.get("text", 0),
                          "n": self._ph.get("n", 0)},
        )


    def _borrow_notes(self, wanted: set) -> None:
        try:
            try:
                froot = ET.fromstring(self._form_notes)
            except Exception:
                b = HTMLToETBuilder()
                b.feed(self._form_notes)
                froot = b.root
        except Exception:
            return
        seen = set()
        for note in froot.iter():
            if not (isinstance(note.tag, str) and _strip_ns(note.tag).upper() == "NOTE"):
                continue
            aid = attr(note, "AID")
            if not aid or aid not in wanted or aid in seen:
                continue
            seen.add(aid)
            sub = Renderer()
            sub._assoc_titles = self._assoc_titles
            sub._note_blocks, sub._note_slots, sub._ph = [], {}, {}
            sub._h_NOTE(note)
            if not sub._note_blocks:
                continue
            block = _ADDR_ATTR.sub("", sub._note_blocks[0][2])
            marker = f"<!--note-body:{len(self._note_blocks)}-->"
            self._note_blocks.append((aid, marker, block))
            self._emit(marker)

    def _emit(self, s: str) -> None:
        self._out.append(s)

    def _text(self, s: str | None) -> None:
        if s:
            out = _cr_to_html(s)
            if "[[" in s:
                out = mark_placeholders(out, self._ph)
            self._emit(out)

    def _children(self, el: ET.Element) -> None:
        for child in el:
            self._walk(child)
            self._text(child.tail)

    @staticmethod
    def _note_slot(aid):
        return "<!--note-slot:" + aid.encode().hex() + "-->"

    def _walk(self, el: ET.Element) -> None:
        self._walk_element(el)
        for aid in self._note_slots.get(el, []):
            self._emit(self._note_slot(aid))

    def _walk_element(self, el: ET.Element) -> None:
        if not isinstance(el.tag, str):
            return
        tag = _strip_ns(el.tag).upper()
        handler = getattr(self, f"_h_{tag.replace('-', '_')}", None)
        if handler is not None:
            handler(el)
            return
        if tag in self._HIDDEN:
            return
        if tag in self._TRANSPARENT:
            self._text(el.text)
            self._children(el)
            return
        cls = " ".join(["dsd-unknown"] + source_classes(el))
        self._emit(f'<span class="{html.escape(cls)}" data-tag="{html.escape(tag)}">')
        self._text(el.text)
        self._children(el)
        self._emit("</span>")

    def _h_INSERTION(self, el):
        if not self._slots:
            self._text(el.text)
            self._children(el)
            return
        name = lambda c: _strip_ns(c.tag).upper() if isinstance(c.tag, str) else ""
        kids = list(el)
        comment = next((c for c in kids if name(c) == "COMMENT"), None)
        liblist = next((c for c in kids if name(c) == "LIBRARYLIST"), None)
        is_slot = liblist is not None and bool((liblist.text or "").strip())
        idx = self._slot_index.get(el, -1)
        text = "".join(comment.itertext()).strip() if comment is not None else ""
        if text:
            if is_slot:
                units = sum(1 for c in kids if name(c) == "LIBRARY")
                multi = 1 if attr(el, "ADUPLICATION") == "Y" else 0
                self._emit(f'<div class="dsd-slot" data-slot="{idx}" data-multi="{multi}" data-count="{units}">'
                           f'{_cr_to_html(text)}</div>')
            else:
                self._emit(f'<div class="dsd-slot-note">{_cr_to_html(text)}</div>')
        self._text(el.text)
        k = 0
        for child in kids:
            if name(child) == "LIBRARY":
                fn = next((c for c in child if name(c) == "FILENAME"), None)
                stem = (fn.text or "").strip() if fn is not None else ""
                label = re.sub(r"^[0-9_]+", "", stem).strip() or stem
                label = f" [{html.escape(label)}]" if label else ""
                self._emit(f'<div class="dsd-unit-del" data-slot="{idx}" data-k="{k}">◆click◆{label} 단위서식 삭제</div>')
                k += 1
            self._walk(child)
            if name(child) == "LIBRARY":
                self._emit(f'<span class="dsd-unit-end" data-slot="{idx}" data-k="{k - 1}"></span>')
            self._text(child.tail)

    def _h_STYLE(self, el):
        css = el.text or ""
        if css.strip():
            self._emit(f"<style>{css}</style>")

    def _h_DOCUMENT_NAME(self, el):
        self._doc_name = (el.text or "").strip()
        self._emit(
            f'<div class="dsd-docname" data-acode="{html.escape(el.get("ACODE",""))}">'
            f"{_cr_to_html(el.text or '')}</div>"
        )

    def _h_COVER(self, el):
        self._emit('<div class="dsd-cover">')
        self._text(el.text)
        self._children(el)
        self._emit("</div>")

    def _h_COVER_TITLE(self, el):
        toc_id = self._push_toc(el, level=0)
        self._emit(f'<h1{self._format_attrs(el, "dsd-cover-title")} id="{toc_id}">')
        self._text(el.text)
        self._children(el)
        self._emit("</h1>")

    def _h_TOC(self, el):
        self._emit(f'<nav{self._format_attrs(el, "dsd-toc")}><div class="dsd-toc-head">목 차</div>')
        self._text(el.text)
        self._children(el)
        self._emit("</nav>")

    def _section(self, el, level):
        aid = el.get("AID", "")
        self._emit(
            f'<section class="dsd-section dsd-section-{level}"'
            f'{f" data-aid={aid!r}" if aid else ""}>'
        )
        self._text(el.text)
        self._children(el)
        self._emit("</section>")

    def _h_SECTION_1(self, el):
        self._section(el, 1)

    def _h_SECTION_2(self, el):
        self._section(el, 2)

    def _h_SECTION_3(self, el):
        self._section(el, 3)

    def _push_toc(self, el, level):
        text = "".join(el.itertext()).strip()
        toc_id = el.get("ATOCID")
        anchor = f"toc-{toc_id}" if toc_id else f"h-{len(self._toc)}"
        if el.get("ATOC", "Y").upper() != "N":
            self._toc.append({"id": anchor, "level": level, "text": text})
        return anchor

    def _h_TITLE(self, el):
        anchor = self._push_toc(el, level=1)
        cls = "dsd-title"
        assoc = el.get("AASSOCNOTE", "")
        if assoc:
            self._assoc_titles[assoc] = "".join(el.itertext()).strip()
        if assoc and (re.fullmatch(r"D(-0)+", assoc) or assoc == "D-0-0-1-0"):
            cls += " dsd-doctitle"
        tag = "p" if attr(el, "ATOC").upper() == "N" else "h3"
        if tag == "p":
            cls = "dsd-p"
        self._emit(f'<{tag}{self._format_attrs(el, cls)} id="{anchor}">')
        self._text(el.text)
        self._children(el)
        self._emit(f"</{tag}>")

    def _format_attrs(self, el, cls):
        style, classes = _cell_style(el)
        return (f' class="{html.escape(" ".join([cls, *classes]), quote=True)}"'
                + (f' style="{html.escape(style, quote=True)}"' if style else ''))

    def _h_NOTE_GROUP(self, el):
        self._text(el.text)
        self._children(el)

    def _h_NOTE(self, el):
        start = len(self._out)
        aid = el.get("AID", "")
        where = self._assoc_titles.get(aid, "")
        label = "기재상의 주의" + (f" · {html.escape(where)}" if where else "")
        self._emit(f'<details class="dsd-note"><summary>{label}</summary>')
        self._text(el.text)
        self._children(el)
        self._emit("</details>")
        block = "".join(self._out[start:])
        del self._out[start:]
        marker = f"<!--note-body:{len(self._note_blocks)}-->"
        self._note_blocks.append((aid, marker, block))
        self._emit(marker)

    def _h_P(self, el):
        style = ";".join(x for x in (_style_from_usermark(attr(el, "USERMARK")),
                                     sanitize_style(attr(el, "style"))) if x)
        style_attr = f' style="{style}"' if style else ""
        cls = " ".join(["dsd-p"] + source_classes(el))
        align = (attr(el, "ALIGN")).upper()
        if align in _ALIGN_CLASS:
            cls += " " + _ALIGN_CLASS[align]
        if not style:
            txt = "".join(el.itertext()).strip()
            if len(txt) <= 40 and _SUBHEAD_RE.match(txt):
                cls += " dsd-subhead"
        pid = ""
        if self._tbl_depth == 0 and self._p_depth == 0:
            self._para_seq += 1
            pid = f' data-para-id="p{self._para_seq}"'
        self._emit(f'<p class="{cls}"{style_attr}{pid}>')
        self._text(el.text)
        self._p_depth += 1
        try:
            self._children(el)
        finally:
            self._p_depth -= 1
        self._emit("</p>")

    def _h_SPAN(self, el):
        style = ";".join(x for x in (_style_from_usermark(attr(el, "USERMARK")),
                                     sanitize_style(attr(el, "style"))) if x)
        style_attr = f' style="{style}"' if style else ""
        cls = " ".join(["dsd-span"] + source_classes(el))
        self._emit(f'<span class="{html.escape(cls)}"{style_attr}>')
        self._text(el.text)
        self._children(el)
        self._emit("</span>")

    def _h_BR(self, el):
        self._emit("<br/>")

    def _h_B(self, el):
        self._emit("<strong>")
        self._text(el.text)
        self._children(el)
        self._emit("</strong>")

    _h_STRONG = _h_B

    def _h_A(self, el):
        self._emit('<span class="dsd-anchor">')
        self._text(el.text)
        self._children(el)
        self._emit("</span>")

    def _h_PGBRK(self, el):
        self._emit('<div class="dsd-pgbrk" role="separator" aria-label="페이지 구분"></div>')

    def _h_TABLE_GROUP(self, el):
        aclass = (el.get("ACLASS") or "").upper()
        cls = "dsd-table-group"
        if aclass:
            cls += f" dsd-tg-{aclass.lower()}"
        self._emit(f'<div class="{cls}">')
        self._text(el.text)
        self._children(el)
        self._emit("</div>")

    def _h_TABLE(self, el):
        self._table_idx += 1
        self._tbl_depth += 1
        outer = self._tbl_depth == 1
        if outer:
            self._emit('<div class="dsd-table-scroll" tabindex="0" role="region" aria-label="표 가로 스크롤">')
        try:
            return self._h_TABLE_body(el)
        finally:
            self._tbl_depth -= 1
            if outer:self._emit('</div>')

    def _h_TABLE_body(self, el):
        self._row_idx = -1
        aclass = (el.get("ACLASS") or "").upper()
        cls = "dsd-table"
        border = (el.get("BORDER") or "").strip()
        cls += " dsd-bordered" if border == "1" else " dsd-guide"
        if aclass == "EXTRACTION":
            cls += " dsd-extraction"
        self._emit(
            f'<table{self._format_attrs(el, cls)} data-table-index="{self._table_idx}"'
            f' data-aclass="{html.escape(aclass)}"'
            f' data-border="{html.escape(border or "unset")}">'
        )
        self._text(el.text)
        self._children(el)
        self._emit("</table>")

    def _h_COLGROUP(self, el):
        self._emit("<colgroup>")
        self._children(el)
        self._emit("</colgroup>")

    def _h_COL(self, el):
        width = attr(el, "WIDTH")
        style = f' style="width:{width}px"' if width and width.isdigit() else ""
        self._emit(f"<col{style}>")

    def _h_TR(self, el):
        self._row_idx += 1
        self._col_idx = -1
        height = el.get("HEIGHT")
        style = f' style="height:{height}px"' if height and height.isdigit() else ""
        self._emit(f"<tr{style}>")
        self._text(el.text)
        self._children(el)
        self._emit("</tr>")

    def _spanattrs(self, el) -> str:
        out = ""
        for a, k in (("ROWSPAN", "rowspan"), ("COLSPAN", "colspan")):
            v = attr(el, a)
            if v and v.isdigit() and int(v) > 1:
                out += f' {k}="{v}"'
        return out

    def _value_cell(self, el, tagname, header: bool):
        self._col_idx += 1
        cell_id = f"t{self._table_idx}-r{self._row_idx}-c{self._col_idx}"
        acode = el.get("ACODE", "")
        aunit = el.get("AUNIT", "")
        text = "".join(el.itertext())
        self._cells[cell_id] = {
            "acode": acode,
            "aunit": aunit,
            "aunitvalue": el.get("AUNITVALUE", ""),
            "table": self._table_idx,
            "row": self._row_idx,
            "col": self._col_idx,
            "text": text.strip(),
            "tag": tagname,
        }
        classes = ["dsd-cell", f"dsd-{tagname.lower()}"]
        if header:
            classes.append("dsd-headcell")
        src = None
        if self._manifest is not None:
            src = self._manifest.for_cell(cell_id, acode)
        data = f' data-cell-id="{cell_id}"'
        if acode:
            data += f' data-acode="{html.escape(acode)}"'
        if aunit:
            data += f' data-aunit="{html.escape(aunit)}"'
        if src:
            classes.append("dsd-has-source")
            data += (
                f' data-manifest-id="{html.escape(src["manifest_id"])}"'
                f' data-source="{html.escape(src["source_label"])}"'
            )
        style, extra_classes = _cell_style(el)
        classes.extend(extra_classes)
        style_attr = f' style="{style}"' if style else ""
        tag = "th" if header else "td"
        self._emit(
            f'<{tag} class="{" ".join(classes)}"{data}'
            f"{self._spanattrs(el)}{style_attr}>"
        )
        if src:
            self._emit('<span class="dsd-badge" aria-hidden="true"></span>')
        self._text(el.text)
        self._children(el)
        self._emit(f"</{tag}>")

    def _h_TD(self, el):
        self._value_cell(el, "TD", header=False)

    def _h_TU(self, el):
        self._value_cell(el, "TU", header=False)

    def _h_TE(self, el):
        self._value_cell(el, "TE", header=False)

    def _h_TH(self, el):
        self._value_cell(el, "TH", header=True)

    def _h_IMAGE(self, el):
        self._emit('<figure class="dsd-figure">')
        self._children(el)
        self._emit("</figure>")

    def _h_IMG(self, el):
        name = (el.text or "").strip()
        url = self._resolve_image(name) if name else ""
        w = el.get("WIDTH")
        h = el.get("HEIGHT")
        attrs = ""
        if w and w.isdigit():
            attrs += f' width="{w}"'
        if h and h.isdigit():
            attrs += f' height="{h}"'
        align = (el.get("ALIGN") or "").lower()
        cls = "dsd-img" + (f" dsd-img-{align}" if align else "")
        self._emit(
            f'<img class="{cls}" src="{html.escape(url)}"'
            f' alt="{html.escape(name)}"{attrs} loading="lazy">'
        )

    def _h_IMG_CAPTION(self, el):
        self._emit('<figcaption class="dsd-caption">')
        self._text(el.text)
        self._children(el)
        self._emit("</figcaption>")


def render(xml_text, resolve_image=None, manifest_index=None, slots=False, form_notes=None) -> RenderResult:
    return Renderer(resolve_image=resolve_image, manifest_index=manifest_index, slots=slots,
                    form_notes=form_notes).render(xml_text)

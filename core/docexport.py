from __future__ import annotations

import html
import io
import re
import zipfile

_H = re.compile(r"^(#{1,4})\s+(.*)$")
_HR = re.compile(r"^\s*(?:---|___|\*\*\*)\s*$")
_LI = re.compile(r"^\s*[-*]\s+(.*)$")
_OL = re.compile(r"^\s*(\d+)[.)]\s+(.*)$")
_QUOTE = re.compile(r"^\s*>\s?(.*)$")
_ROW = re.compile(r"^\s*\|(.+)\|\s*$")
_SEP = re.compile(r"^[\s|:-]+$")
_LINK = re.compile(r"\[([^\]\n]+)\]\(([^)\s]+)\)")
_BOLD = re.compile(r"\*\*(.+?)\*\*")
_CODE = re.compile(r"`([^`\n]+)`")
_ANCHOR = re.compile(r"<a id=\"[^\"]+\"></a>")
_IMAGE = re.compile(r"!\[([^\]\n]*)\]\(([^)\n]+)\)")


def blocks(md: str) -> list[dict]:
    out: list[dict] = []
    lines = _ANCHOR.sub("", md or "").splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.strip().startswith("```"):
            body = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                body.append(lines[i])
                i += 1
            out.append({"kind": "code", "text": "\n".join(body)})
            i += 1
            continue
        m = _H.match(line)
        if m:
            out.append({"kind": "heading", "level": len(m.group(1)), "text": m.group(2).strip()})
            i += 1
            continue
        if _HR.match(line):
            out.append({"kind": "hr"})
            i += 1
            continue
        if _ROW.match(line):
            rows = []
            while i < len(lines) and _ROW.match(lines[i]):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not _SEP.match(lines[i]):
                    rows.append(cells)
                i += 1
            if rows:
                out.append({"kind": "table", "rows": rows})
            continue
        if _LI.match(line) or _OL.match(line):
            items = []
            ordered = bool(_OL.match(line))
            while i < len(lines) and (_LI.match(lines[i]) or _OL.match(lines[i])):
                mm = _OL.match(lines[i]) or _LI.match(lines[i])
                items.append(mm.group(2) if mm.re is _OL else mm.group(1))
                i += 1
            out.append({"kind": "list", "items": items, "ordered": ordered})
            continue
        if _QUOTE.match(line):
            body = []
            while i < len(lines) and _QUOTE.match(lines[i]):
                body.append(_QUOTE.match(lines[i]).group(1))
                i += 1
            out.append({"kind": "quote", "text": "\n".join(body)})
            continue
        if line.strip():
            body = [line.strip()]
            i += 1
            while i < len(lines) and lines[i].strip() and not (
                    _H.match(lines[i]) or _ROW.match(lines[i]) or _LI.match(lines[i])
                    or _OL.match(lines[i]) or _QUOTE.match(lines[i]) or _HR.match(lines[i])
                    or lines[i].strip().startswith("```")):
                body.append(lines[i].strip())
                i += 1
            out.append({"kind": "para", "text": " ".join(body)})
            continue
        i += 1
    return out


_PRINT_CSS = """
@page { size: A4; margin: 18mm 16mm; }
body { font-family: 'Malgun Gothic','맑은 고딕','Apple SD Gothic Neo','Noto Sans KR',sans-serif;
       font-size: 10.5pt; line-height: 1.6; color: #111; margin: 0 auto; max-width: 800px; padding: 24px; }
h1 { font-size: 17pt; border-bottom: 2px solid #1f3b73; padding-bottom: 6px; margin: 0 0 14px; color: #1f3b73; }
h2 { font-size: 14pt; border-bottom: 1px solid #ccc; padding-bottom: 4px; margin: 20px 0 8px; color: #1f3b73; }
h3 { font-size: 12pt; margin: 16px 0 6px; color: #1f3b73; }
h4 { font-size: 11pt; margin: 14px 0 6px; }
p { margin: 6px 0; }
ul, ol { margin: 6px 0 6px 22px; padding: 0; }
li { margin: 2px 0; }
table { border-collapse: collapse; width: 100%; margin: 10px 0; font-size: 9.5pt; }
th, td { border: 1px solid #bbb; padding: 5px 7px; vertical-align: top; text-align: left; }
th { background: #f2f4f8; }
blockquote { border-left: 3px solid #ccd; margin: 8px 0; padding: 2px 10px; color: #444; }
pre { background: #f6f7f9; border: 1px solid #ddd; padding: 8px 10px; overflow-x: auto; font-size: 9pt; }
code { background: #f2f4f8; border: 1px solid #e2e5ea; border-radius: 3px; padding: 0 3px; font-size: 9.5pt; }
hr { border: 0; border-top: 1px solid #ddd; margin: 14px 0; }
a { color: #1f3b73; }
h1, h2, h3, h4 { page-break-after: avoid; }
table, blockquote, pre { page-break-inside: avoid; }
.hint { background: #fff6d8; border: 1px solid #e6d28a; padding: 8px 12px; border-radius: 6px;
        font-size: 9.5pt; margin-bottom: 16px; }
img { max-width: 100%; height: auto; display: block; margin: 8px 0; }
@media print { .hint { display: none; } body { padding: 0; max-width: none; } img { break-inside: avoid; } }
"""


def _inline_html(text: str, image_url=None) -> str:
    out = html.escape(text)

    def picture(m):
        url = image_url(html.unescape(m.group(2)).strip()) if image_url else None
        if not url:
            return f"[{m.group(1)}]"
        return f'<img src="{html.escape(url, quote=True)}" alt="{m.group(1)}">'
    out = _IMAGE.sub(picture, out)
    out = re.sub(r"\[([^\]\n]+)\]\(((?:https?|file)://[^)\s]+)\)",
                 lambda m: f'<a href="{html.escape(m.group(2), quote=True)}">{m.group(1)}</a>', out)
    out = re.sub(r"\[([^\]\n]+)\]\(#[^)\s]+\)", r"[\1]", out)
    out = _BOLD.sub(r"<b>\1</b>", out)
    out = _CODE.sub(r"<code>\1</code>", out)
    return out


def to_print_html(md: str, title: str = "", image_url=None) -> str:
    parts = []
    for b in blocks(md):
        k = b["kind"]
        if k == "heading":
            lvl = min(4, b["level"])
            parts.append(f"<h{lvl}>{_inline_html(b['text'])}</h{lvl}>")
        elif k == "para":
            parts.append(f"<p>{_inline_html(b['text'], image_url)}</p>")
        elif k == "list":
            tag = "ol" if b["ordered"] else "ul"
            items = "".join(f"<li>{_inline_html(x)}</li>" for x in b["items"])
            parts.append(f"<{tag}>{items}</{tag}>")
        elif k == "table":
            head, *body = b["rows"]
            th = "".join(f"<th>{_inline_html(c)}</th>" for c in head)
            tr = "".join("<tr>" + "".join(f"<td>{_inline_html(c)}</td>" for c in row) + "</tr>" for row in body)
            parts.append(f"<table><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table>")
        elif k == "quote":
            parts.append("<blockquote>" + "<br>".join(_inline_html(x) for x in b["text"].split("\n")) + "</blockquote>")
        elif k == "code":
            parts.append(f"<pre>{html.escape(b['text'])}</pre>")
        elif k == "hr":
            parts.append("<hr>")
    name = html.escape(title or "보고서")
    return ("<!doctype html><html lang=\"ko\"><head><meta charset=\"utf-8\">"
            f"<title>{name}</title><style>{_PRINT_CSS}</style></head><body>"
            "<div class=\"hint\">브라우저 인쇄(Ctrl/⌘+P)에서 대상을 'PDF로 저장'으로 고르면 PDF 파일이 됩니다.</div>"
            + "".join(parts) + "</body></html>")


def _t(text: str) -> str:
    return html.escape(text).replace("\t", " ")


def _runs(text: str, rels: dict) -> str:
    out = []
    pos = 0
    pattern = re.compile(r"\*\*(.+?)\*\*|`([^`\n]+)`|\[([^\]\n]+)\]\(((?:https?|file)://[^)\s]+)\)|\[([^\]\n]+)\]\(#[^)\s]+\)")
    for m in pattern.finditer(text):
        if m.start() > pos:
            out.append(f'<w:r><w:t xml:space="preserve">{_t(text[pos:m.start()])}</w:t></w:r>')
        if m.group(1):
            out.append(f'<w:r><w:rPr><w:b/></w:rPr><w:t xml:space="preserve">{_t(m.group(1))}</w:t></w:r>')
        elif m.group(2):
            out.append('<w:r><w:rPr><w:rFonts w:ascii="Consolas" w:hAnsi="Consolas"/></w:rPr>'
                       f'<w:t xml:space="preserve">{_t(m.group(2))}</w:t></w:r>')
        elif m.group(3):
            rid = "rId%d" % (100 + len(rels))
            rels[rid] = m.group(4)
            out.append(f'<w:hyperlink r:id="{rid}"><w:r><w:rPr><w:color w:val="1F3B73"/><w:u w:val="single"/></w:rPr>'
                       f'<w:t xml:space="preserve">{_t(m.group(3))}</w:t></w:r></w:hyperlink>')
        else:
            out.append(f'<w:r><w:t xml:space="preserve">[{_t(m.group(5))}]</w:t></w:r>')
        pos = m.end()
    if pos < len(text):
        out.append(f'<w:r><w:t xml:space="preserve">{_t(text[pos:])}</w:t></w:r>')
    return "".join(out) or '<w:r><w:t/></w:r>'


def _para(text: str, rels: dict, style: str = "", spacing: str = "") -> str:
    pr = ""
    if style or spacing:
        pr = "<w:pPr>" + (f'<w:pStyle w:val="{style}"/>' if style else "") + (spacing or "") + "</w:pPr>"
    return f"<w:p>{pr}{_runs(text, rels)}</w:p>"


def _png_size(data: bytes) -> tuple[int, int] | None:
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) > 24:
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    return None


_EMU_PER_PX = 9525
_MAX_WIDTH_EMU = 5_900_000


def _picture(rid: str, n: int, name: str, width: int, height: int) -> str:
    cx = min(width * _EMU_PER_PX, _MAX_WIDTH_EMU)
    cy = int(height * _EMU_PER_PX * cx / (width * _EMU_PER_PX))
    return ('<w:p><w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0">'
            f'<wp:extent cx="{cx}" cy="{cy}"/><wp:docPr id="{n}" name="{_t(name)}"/>'
            '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            f'<pic:pic><pic:nvPicPr><pic:cNvPr id="{n}" name="{_t(name)}"/><pic:cNvPicPr/></pic:nvPicPr>'
            f'<pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
            f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic>'
            '</a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>')


def to_docx(md: str, title: str = "", image_bytes=None) -> bytes:
    rels: dict = {}
    media: dict = {}
    body = []
    if title:
        body.append(_para(title, rels, "Heading1"))
    for b in blocks(md):
        k = b["kind"]
        if k == "heading":
            body.append(_para(b["text"], rels, "Heading%d" % min(4, b["level"])))
        elif k == "para":
            only = _IMAGE.fullmatch(b["text"].strip())
            data = image_bytes(only.group(2).strip()) if only and image_bytes else None
            size = _png_size(data) if data else None
            if size:
                rid = "rId%d" % (500 + len(media))
                media[rid] = data
                body.append(_picture(rid, len(media), only.group(1) or "그림", *size))
            else:
                body.append(_para(_IMAGE.sub(lambda m: f"[{m.group(1)}]", b["text"]), rels))
        elif k == "list":
            for n, item in enumerate(b["items"], 1):
                bullet = f"{n}. " if b["ordered"] else "· "
                body.append(_para(bullet + item, rels, spacing='<w:ind w:left="360"/>'))
        elif k == "quote":
            for line in b["text"].split("\n"):
                body.append(_para(line, rels, spacing='<w:ind w:left="360"/>'))
        elif k == "code":
            for line in b["text"].split("\n"):
                body.append('<w:p><w:pPr><w:ind w:left="360"/></w:pPr><w:r>'
                            '<w:rPr><w:rFonts w:ascii="Consolas" w:hAnsi="Consolas"/></w:rPr>'
                            f'<w:t xml:space="preserve">{_t(line)}</w:t></w:r></w:p>')
        elif k == "hr":
            body.append('<w:p><w:pPr><w:pBdr><w:bottom w:val="single" w:sz="6" w:color="CCCCCC"/></w:pBdr></w:pPr></w:p>')
        elif k == "table":
            head, *rows = b["rows"]
            width = max(len(head), *(len(r) for r in rows)) if rows else len(head)
            cells = []
            for ri, row in enumerate([head] + rows):
                tcs = []
                for ci in range(width):
                    txt = row[ci] if ci < len(row) else ""
                    shade = '<w:shd w:val="clear" w:fill="F2F4F8"/>' if ri == 0 else ""
                    tcs.append(f'<w:tc><w:tcPr><w:tcW w:w="{int(9000 / max(1, width))}" w:type="dxa"/>{shade}</w:tcPr>'
                               f'{_para(txt, rels)}</w:tc>')
                cells.append("<w:tr>" + "".join(tcs) + "</w:tr>")
            body.append('<w:tbl><w:tblPr><w:tblStyle w:val="TableGrid"/><w:tblW w:w="0" w:type="auto"/>'
                        '<w:tblBorders>' + "".join(
                            f'<w:{e} w:val="single" w:sz="4" w:color="BBBBBB"/>'
                            for e in ("top", "left", "bottom", "right", "insideH", "insideV")) +
                        "</w:tblBorders></w:tblPr>" + "".join(cells) + "</w:tbl>")
    document = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
                'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
                'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
                "<w:body>" + "".join(body) +
                '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
                '<w:pgMar w:top="1134" w:right="1021" w:bottom="1134" w:left="1021"/></w:sectPr>'
                "</w:body></w:document>")
    styles = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
              '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Malgun Gothic" w:eastAsia="Malgun Gothic" '
              'w:hAnsi="Malgun Gothic"/><w:sz w:val="21"/></w:rPr></w:rPrDefault></w:docDefaults>'
              '<w:style w:type="paragraph" w:styleId="Normal" w:default="1"><w:name w:val="Normal"/></w:style>']
    for lvl, size, color in ((1, 34, "1F3B73"), (2, 28, "1F3B73"), (3, 24, "1F3B73"), (4, 22, "333333")):
        styles.append(f'<w:style w:type="paragraph" w:styleId="Heading{lvl}"><w:name w:val="heading {lvl}"/>'
                      f'<w:basedOn w:val="Normal"/><w:pPr><w:outlineLvl w:val="{lvl - 1}"/>'
                      '<w:spacing w:before="240" w:after="120"/></w:pPr>'
                      f'<w:rPr><w:b/><w:sz w:val="{size}"/><w:color w:val="{color}"/></w:rPr></w:style>')
    styles.append("</w:styles>")
    doc_rels = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>']
    for rid, target in rels.items():
        doc_rels.append(f'<Relationship Id="{rid}" '
                        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" '
                        f'Target="{html.escape(target, quote=True)}" TargetMode="External"/>')
    for i, rid in enumerate(media, 1):
        doc_rels.append(f'<Relationship Id="{rid}" '
                        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
                        f'Target="media/image{i}.png"/>')
    doc_rels.append("</Relationships>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Default Extension="png" ContentType="image/png"/>'
                   '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                   '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
                   "</Types>")
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
                   "</Relationships>")
        z.writestr("word/document.xml", document)
        z.writestr("word/styles.xml", "".join(styles))
        z.writestr("word/_rels/document.xml.rels", "".join(doc_rels))
        for i, data in enumerate(media.values(), 1):
            z.writestr(f"word/media/image{i}.png", data)
    return buf.getvalue()

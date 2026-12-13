from __future__ import annotations

import io
import math
import re
import unicodedata
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape, unescape

UNIT_MM = 25.4 / 7200
SAFETY = 0.97
_TOKEN = re.compile(r"<(/?)hp:(tbl|tr|tc|subList)\b[^>]*?(/?)>")
_ATTR = re.compile(r'([A-Za-z:]+)="([^"]*)"')
_TEXT = re.compile(r"<hp:t\b[^>]*>(.*?)</hp:t>", re.S)
_TAG = re.compile(r"<[^>]+>")


class HwpxError(ValueError):
    pass


def _attrs(tag: str) -> dict:
    return dict(_ATTR.findall(tag))


def _num(v, default=0) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


def _read(path) -> tuple[dict, list[str]]:
    p = Path(path)
    if p.suffix.lower() == ".hwp":
        raise HwpxError("이 도구는 .hwpx 만 다룹니다. .hwp 는 한글에서 '다른 이름으로 저장 → 한글 표준 문서(.hwpx)'로 바꾼 뒤 쓰세요.")
    try:
        z = zipfile.ZipFile(p)
    except (zipfile.BadZipFile, OSError):
        raise HwpxError(f"한글(.hwpx) 파일을 열지 못했습니다: {p.name}") from None
    with z:
        names = sorted((n for n in z.namelist() if re.fullmatch(r"Contents/section\d+\.xml", n)),
                       key=lambda n: int(re.search(r"\d+", n.rsplit("/", 1)[1]).group()))
        if not names:
            raise HwpxError(f"본문(Contents/section*.xml)이 없는 파일입니다: {p.name}")
        files = {n: z.read(n).decode("utf-8") for n in names}
        if "Contents/header.xml" in z.namelist():
            files["Contents/header.xml"] = z.read("Contents/header.xml").decode("utf-8")
    return files, names


def _styles(header: str) -> tuple[dict, dict]:
    chars, paras = {}, {}
    for m in re.finditer(r"<hh:charPr\b[^>]*>", header):
        a = _attrs(m.group())
        if "id" in a:
            chars[a["id"]] = {"height": _num(a.get("height"), 1000), "color": a.get("textColor", "#000000")}
    for m in re.finditer(r'<hh:paraPr\b[^>]*\bid="(\d+)".*?</hh:paraPr>', header, re.S):
        s = re.search(r'<hh:lineSpacing\b[^>]*\btype="(\w+)"[^>]*\bvalue="(-?\d+)"', m.group())
        paras[m.group(1)] = {"type": s.group(1), "value": int(s.group(2))} if s else {"type": "PERCENT", "value": 160}
    return chars, paras


def _page_body(xml: str) -> int:
    m = re.search(r"<hp:pagePr\b[^>]*>", xml)
    if not m:
        return 0
    a = _attrs(m.group())
    w, h = _num(a.get("width")), _num(a.get("height"))
    if a.get("landscape") == "NARROWLY":
        h = w
    g = re.search(r"<hp:margin\b[^>]*>", xml[m.end():m.end() + 2000])
    if not g or not h:
        return 0
    k = _attrs(g.group())
    return h - sum(_num(k.get(x)) for x in ("top", "bottom", "header", "footer"))


def _scan(xml: str, section: int) -> list[dict]:
    tables, stack = [], []
    for m in _TOKEN.finditer(xml):
        closing, kind, selfclose = m.group(1) == "/", m.group(2), m.group(3) == "/"
        if selfclose:
            continue
        if not closing:
            node = {"kind": kind, "start": m.start(), "open_end": m.end(), "tag": m.group()}
            if kind == "tbl":
                node.update(cells=[], section=section)
                for up in stack:
                    if up["kind"] == "tc":
                        up["nested"] = True
                tables.append(node)
            elif kind == "subList" and stack and stack[-1]["kind"] == "tc" and "sub" not in stack[-1]:
                stack[-1]["sub"] = node
            stack.append(node)
            continue
        if not any(x["kind"] == kind for x in stack):
            continue
        while stack[-1]["kind"] != kind:
            stack.pop()
        node = stack.pop()
        node["end"] = m.end()
        node["close_start"] = m.start()
        if kind == "tc":
            owner = next((x for x in reversed(stack) if x["kind"] == "tbl"), None)
            if owner is not None and "sub" in node and "close_start" in node["sub"]:
                owner["cells"].append(node)
    out = []
    for t in tables:
        if "end" not in t:
            continue
        head = xml[t["open_end"]:t["open_end"] + 1500]
        a = _attrs(t["tag"])
        sz = re.search(r"<hp:sz\b[^>]*>", head)
        pos = re.search(r"<hp:pos\b[^>]*>", head)
        inm = re.search(r"<hp:inMargin\b[^>]*>", head)
        t.update(height=_num(_attrs(sz.group()).get("height")) if sz else 0,
                 inline=(_attrs(pos.group()).get("treatAsChar") == "1") if pos else False,
                 page_break=a.get("pageBreak", "CELL"),
                 in_margin=_attrs(inm.group()) if inm else {})
        for c in t["cells"]:
            tail = xml[c["sub"]["end"]:c["end"]]
            get = lambda name: _attrs((re.search(rf"<hp:{name}\b[^>]*>", tail) or re.match("", "")).group() or "")
            addr, span, size, margin = get("cellAddr"), get("cellSpan"), get("cellSz"), get("cellMargin")
            if not margin:
                margin = t["in_margin"]
            inner = xml[c["sub"]["open_end"]:c["sub"]["close_start"]]
            para = re.search(r"<hp:p\b[^>]*>", inner)
            run = re.search(r'<hp:run\b[^>]*\bcharPrIDRef="(\d+)"', inner)
            seg = re.search(r"<hp:lineseg\b[^>]*>", inner)
            c.update(row=_num(addr.get("rowAddr")), col=_num(addr.get("colAddr")),
                     rowspan=max(1, _num(span.get("rowSpan"), 1)), colspan=max(1, _num(span.get("colSpan"), 1)),
                     width=_num(size.get("width")), cell_height=_num(size.get("height")),
                     margin={k: _num(margin.get(k), 141) for k in ("left", "right", "top", "bottom")},
                     para_tag=para.group() if para else "", char=run.group(1) if run else "",
                     seg=_attrs(seg.group()) if seg else {},
                     text=_plain(inner) if c.get("nested")
                     else "\n".join(_plain(p) for p in re.findall(r"<hp:p\b.*?</hp:p>", inner, re.S)))
        out.append(t)
    return out


def _plain(fragment: str) -> str:
    return "".join(unescape(_TAG.sub("", x)) for x in _TEXT.findall(fragment))


def _load(path) -> dict:
    files, names = _read(path)
    chars, paras = _styles(files.get("Contents/header.xml", ""))
    tables = []
    for i, n in enumerate(names):
        body = _page_body(files[n]) or (tables and tables[-1]["page_body"]) or 0
        for t in _scan(files[n], i):
            t.update(file=n, page_body=body, index=len(tables))
            tables.append(t)
    return {"files": files, "names": names, "chars": chars, "paras": paras, "tables": tables}


def _metrics(doc: dict, cell: dict, style: dict | None = None) -> dict:
    style = style or cell
    same = style is cell
    para_id = _attrs(style.get("para_tag") or "").get("paraPrIDRef", "")
    size = doc["chars"].get(style.get("char"), {}).get("height") or _num(style.get("seg", {}).get("textheight"), 1000)
    seg = style.get("seg") or {}
    if seg.get("spacing") is not None and _num(seg.get("textheight")) == size:
        gap = _num(seg.get("spacing"))
    else:
        ls = doc["paras"].get(para_id, {"type": "PERCENT", "value": 160})
        if ls["type"] == "PERCENT":
            gap = size * (ls["value"] - 100) // 100
        elif ls["type"] in ("FIXED", "AT_LEAST"):
            gap = max(0, ls["value"] - size)
        else:
            gap = size * 6 // 10
        gap = max(0, gap)
    m = cell["margin"]
    width = _num(cell["seg"].get("horzsize")) if same and cell["seg"].get("horzsize") else cell["width"] - m["left"] - m["right"]
    width = max(size, width)
    inner = cell["cell_height"] - m["top"] - m["bottom"]
    lines = max(1, (inner + gap) // (size + gap))
    return {"size": size, "gap": gap, "width": width, "lines": int(lines),
            "per_line": max(1, int(width * SAFETY // size))}


def _char_width(ch: str, size: int) -> float:
    if ch == " ":
        return size * 0.35
    if unicodedata.east_asian_width(ch) in ("W", "F") or "가" <= ch <= "힣":
        return float(size)
    return size * 0.55


def _line_count(text: str, m: dict) -> int:
    limit = m["width"] * SAFETY
    lines, used = 1, 0.0
    for word in re.findall(r"\S+|\s+", text):
        w = sum(_char_width(ch, m["size"]) for ch in word)
        if word.isspace():
            used += w
            continue
        if used + w <= limit:
            used += w
            continue
        if w <= limit:
            lines += 1
            used = w
            continue
        for ch in word:
            cw = _char_width(ch, m["size"])
            if used + cw > limit:
                lines += 1
                used = 0.0
            used += cw
    return lines


def _need(paragraphs: list[str], m: dict) -> int:
    return sum(_line_count(p, m) for p in paragraphs) or 1


def _mm(v) -> int:
    return int(round(v * UNIT_MM))


def _split_mode(t: dict) -> str:
    if t["inline"] or t["page_break"] == "NONE":
        return "none"
    return "cell" if t["page_break"] == "CELL" else "table"


_SPLIT_TEXT = {"none": "쪽을 넘지 못함", "cell": "행 사이에서만 쪽을 넘음", "table": "칸 안에서도 쪽을 넘음"}


def _cell_id(t: dict, c: dict) -> str:
    return f"{t['index']}-{c['row']}-{c['col']}"


def inspect(path, table: int | None = None, empty_only: bool = False, limit: int = 18000) -> str:
    doc = _load(path)
    if not doc["tables"]:
        return f"{Path(path).name}: 표가 없습니다. 표 밖 글자는 hwpx_fill 의 replace 로 바꿉니다."
    out = [f"{Path(path).name} · 표 {len(doc['tables'])}개 · 칸 번호는 표-행-열(0부터). 분량은 추정이며 한두 줄 다를 수 있음"]
    for t in doc["tables"]:
        if table is not None and t["index"] != table:
            continue
        a = _attrs(t["tag"])
        body = f" · 쪽 본문 높이 {_mm(t['page_body'])}mm" if t["page_body"] else ""
        out.append(f"\n표 {t['index']} · {a.get('rowCnt', '?')}행×{a.get('colCnt', '?')}열 · 높이 {_mm(t['height'])}mm · "
                   f"{_SPLIT_TEXT[_split_mode(t)]}{body}")
        for c in sorted(t["cells"], key=lambda x: (x["row"], x["col"])):
            if c.get("nested"):
                out.append(f"{_cell_id(t, c)} | 안에 다른 표가 있는 칸(채우지 않음)")
                continue
            text = c["text"].strip()
            if empty_only and text:
                continue
            m = _metrics(doc, c)
            color = doc["chars"].get(c["char"], {}).get("color", "#000000")
            look = f"{m['size'] / 100:g}pt" + (f" {color}" if color.upper() not in ("#000000", "NONE") else "")
            span = f" · {c['rowspan']}×{c['colspan']}칸 병합" if c["rowspan"] > 1 or c["colspan"] > 1 else ""
            shown = text.replace("\n", " ⏎ ")
            out.append(f"{_cell_id(t, c)} | {_mm(c['width'])}×{_mm(c['cell_height'])}mm · {m['lines']}줄·약 {m['lines'] * m['per_line']}자 · "
                       f"{look}{span} | {(shown[:60] + '…') if len(shown) > 60 else shown or '(빈 칸)'}")
    text = "\n".join(out)
    if len(text) > limit:
        text = text[:limit] + f"\n… 잘림({len(text):,}자). table 로 표 하나만 보거나 empty_only 로 빈 칸만 보세요."
    return text


def _paragraphs(value) -> list[str]:
    if isinstance(value, (list, tuple)):
        parts = [str(x) for x in value]
    else:
        parts = str(value if value is not None else "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return [p.strip("\n") for p in parts] or [""]


def _para_xml(tag: str, char: str, text: str) -> str:
    tag = tag or '<hp:p id="2147483648" paraPrIDRef="0" styleIDRef="0" pageBreak="0" columnBreak="0" merged="0">'
    run = f'<hp:run charPrIDRef="{char or "0"}">' + (f"<hp:t>{escape(text)}</hp:t></hp:run>" if text else "</hp:run>")
    return tag + run + "</hp:p>"


def _find_cell(doc: dict, ident) -> tuple[dict, dict]:
    m = re.fullmatch(r"\s*(\d+)\s*-\s*(\d+)\s*-\s*(\d+)\s*", str(ident or ""))
    if not m:
        raise HwpxError(f"칸 번호는 표-행-열 꼴입니다(예: 0-8-2). 받은 값: {ident!r}")
    ti, r, c = (int(x) for x in m.groups())
    if ti >= len(doc["tables"]):
        raise HwpxError(f"표 {ti} 은 없습니다(표는 0~{len(doc['tables']) - 1}). hwpx_inspect 로 번호를 확인하세요.")
    t = doc["tables"][ti]
    for cell in t["cells"]:
        if cell["row"] == r and cell["col"] == c:
            return t, cell
    raise HwpxError(f"칸 {ti}-{r}-{c} 은 없습니다(병합된 칸은 왼쪽 위 칸 번호로 가리킵니다). hwpx_inspect 로 확인하세요.")


def fill(path, out, cells=None, replace=None, grow: bool = False) -> dict:
    src, dst = Path(path), Path(out)
    if dst.suffix.lower() != ".hwpx":
        raise HwpxError("저장할 파일 이름은 .hwpx 로 끝나야 합니다.")
    if dst.resolve() == src.resolve():
        raise HwpxError("원본 양식은 덮어쓰지 않습니다. out 에 다른 이름을 주세요.")
    doc = _load(src)
    cells, replace = list(cells or []), list(replace or [])
    if not cells and not replace:
        raise HwpxError("cells 나 replace 중 하나는 있어야 합니다.")
    report, over, edits, seen = [], [], {}, set()
    growth: dict[int, dict[int, int]] = {}
    for item in cells:
        if not isinstance(item, dict):
            raise HwpxError("cells 의 항목은 {cell, text} 꼴입니다.")
        t, c = _find_cell(doc, item.get("cell"))
        ident = _cell_id(t, c)
        if ident in seen:
            raise HwpxError(f"칸 {ident} 이 두 번 들어 있습니다.")
        seen.add(ident)
        if c.get("nested"):
            raise HwpxError(f"칸 {ident} 안에는 다른 표가 있어 통째로 바꾸지 않습니다. 안쪽 표의 칸 번호로 채우세요.")
        style = c
        if item.get("style_from"):
            style = _find_cell(doc, item["style_from"])[1]
        paragraphs = _paragraphs(item.get("lines") if item.get("lines") is not None else item.get("text"))
        m = _metrics(doc, c, style)
        need = _need(paragraphs, m)
        chars = sum(len(p) for p in paragraphs)
        row = {"cell": ident, "줄": need, "칸에 들어가는 줄": m["lines"], "글자": chars,
               "칸에 들어가는 글자(약)": m["lines"] * m["per_line"]}
        if need > m["lines"]:
            row["넘침"] = f"{need - m['lines']}줄"
            over.append(row)
            extra = (need - m["lines"]) * (m["size"] + m["gap"])
            rows = growth.setdefault(t["index"], {})
            rows[c["row"]] = max(rows.get(c["row"], 0), extra)
        report.append(row)
        body = "".join(_para_xml(style.get("para_tag") or c.get("para_tag"), style.get("char") or c.get("char"), p)
                       for p in paragraphs)
        edits.setdefault(t["file"], []).append((c["sub"]["open_end"], c["sub"]["close_start"], body))
    problems = []
    if over and not grow:
        problems.append("칸에 들어가는 줄 수를 넘는 칸이 있어 저장하지 않았습니다. 넘친 칸의 글을 '칸에 들어가는 글자(약)' 안으로 줄여 다시 부르세요. "
                        "양식이 칸이 늘어나도 되는 꼴이면 grow=true 로 부릅니다(표가 쪽에 담기는지는 그때도 검사합니다).")
    pages = []
    for ti, rows in growth.items():
        t = doc["tables"][ti]
        new_h, mode, body = t["height"] + sum(rows.values()), _split_mode(t), t["page_body"]
        note = {"표": ti, "원래 높이(mm)": _mm(t["height"]), "채운 뒤 높이(mm, 추정)": _mm(new_h),
                "쪽 본문 높이(mm)": _mm(body) if body else None, "쪽 나눔": _SPLIT_TEXT[mode]}
        if body and mode == "none" and new_h > body:
            note["문제"] = f"표가 한 쪽보다 {_mm(new_h - body)}mm 길어지는데 쪽을 넘지 못하는 표라 아래가 잘립니다"
        elif body and mode == "cell":
            tall = [r for r, extra in rows.items()
                    if extra + max((c["cell_height"] for c in t["cells"] if c["row"] == r and c["rowspan"] == 1), default=0) > body]
            if tall:
                note["문제"] = f"행 {tall} 이 한 쪽보다 길어집니다(이 표는 행 사이에서만 쪽을 넘습니다)"
        if grow and "문제" in note:
            problems.append(f"표 {ti}: {note['문제']}. 저장하지 않았습니다. 넘친 칸의 글을 줄이세요.")
        pages.append(note)
    result = {"ok": not problems, "cells": report, "tables": pages, "추정": "줄 수는 추정이라 한글에서 한두 줄 다를 수 있음"}
    if problems:
        result["problems"] = problems
        return result
    files = dict(doc["files"])
    for name, items in edits.items():
        xml = files[name]
        for start, end, body in sorted(items, reverse=True):
            xml = xml[:start] + body + xml[end:]
        files[name] = xml
    done = []
    for item in replace:
        old, new = str((item or {}).get("old") or ""), str((item or {}).get("new") or "")
        if not old:
            raise HwpxError("replace 의 항목은 {old, new} 꼴이고 old 는 비울 수 없습니다.")
        needle = f">{escape(old)}</hp:t>"
        hits = [(n, files[n].count(needle)) for n in doc["names"]]
        total = sum(k for _, k in hits)
        if total != 1:
            raise HwpxError(f"replace: '{old}' 가 본문에 {total}번 나옵니다. 한 번만 나오는 글자만 바꿉니다"
                            + ("(칸 번호로 채우세요)." if total else "(글자가 여러 조각으로 나뉘어 있으면 칸 번호로 채우세요)."))
        n = next(n for n, k in hits if k)
        files[n] = files[n].replace(needle, f">{escape(new)}</hp:t>")
        done.append(old)
    _save(src, dst, {n: files[n] for n in doc["names"]})
    result.update(file=dst.name, replaced=done)
    if over:
        result["알림"] = "칸이 늘어났습니다(grow). 표 아래 내용이 밀릴 수 있으니 한글에서 열어 쪽 배치를 확인하세요."
    return result


def _save(src: Path, dst: Path, changed: dict) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(buf, "w") as zout:
        for info in zin.infolist():
            data = changed[info.filename].encode("utf-8") if info.filename in changed else zin.read(info.filename)
            zout.writestr(info, data, compress_type=zipfile.ZIP_STORED if info.filename == "mimetype" else zipfile.ZIP_DEFLATED)
    from core.fsatomic import write_bytes
    dst.parent.mkdir(parents=True, exist_ok=True)
    write_bytes(dst, buf.getvalue())

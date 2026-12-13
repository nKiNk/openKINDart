#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations

import base64
import re

from lxml import etree
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.comments import Comment

THIN = Side(style="thin", color="9DB2C7")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HEAD_FILL = PatternFill("solid", fgColor="D9E1F2")
INPUT_FILL = PatternFill("solid", fgColor="FFF7D6")
TITLE_FONT = Font(bold=True, size=16, color="1F3864")
HEAD_FONT = Font(bold=True)
INPUT_FONT = Font(color="1F4E79")
NOTE_FONT = Font(color="9C5700", size=9)
WRAP = Alignment(wrap_text=True, vertical="center")
WRAPL = Alignment(wrap_text=True, vertical="center", horizontal="left")
CENTER = Alignment(wrap_text=True, vertical="center", horizontal="center")
B64_CHUNK = 30000
UNIT_TAB_COLOR = "4472C4"
ATTACH_TAB_COLOR = "ED7D31"


def _safe_sheet_name(wb, name: str) -> str:
    name = re.sub(r"[:\\/?*\[\]]", " ", name).strip()[:31] or "Sheet"
    base, i = name, 1
    while name in wb.sheetnames:
        i += 1
        tail = f"~{i}"
        name = base[:31 - len(tail)] + tail
    return name


def ln(e) -> str:
    return etree.QName(e).localname


def _clean(s: str) -> str:
    return re.sub(r"[ \t]+", " ", (s or "").replace("&lt;br&gt;", "\n").replace("<br>", "\n")).strip()


def _ko(default: str) -> str:
    if not default:
        return ""
    m = re.search(r"ko:(.*?)(?:;\s*en:|;\s*$|$)", default, re.S)
    return _clean(m.group(1) if m else default)


def _label_child(el) -> str:
    for c in el:
        if ln(c) == "label":
            return _clean("".join(c.itertext()))
    return ""


def _int(v, d=1):
    return int(v) if v and str(v).isdigit() else d


XHTML = "{http://www.w3.org/1999/xhtml}"


def _attr(el, name):
    return el.get(name) or el.get(XHTML + name)


def _style_px(el, key):
    m = re.search(key + r":\s*(\d+)", el.get("style", "") or "")
    return m.group(1) if m else None


def _localname(ref: str) -> str:
    if not ref:
        return ""
    return ref.rstrip("/").split("/")[-1].split(":")[-1]


def _options(el):
    out = []
    for it in el.iter("{*}item"):
        lab = _label_child(it)
        val = ""
        for v in it:
            if ln(v) == "value":
                val = _clean("".join(v.itertext()))
        out.append((lab or val, val))
    return out


def _cell_text(td) -> str:
    parts = []
    if td.text:
        parts.append(td.text)
    for c in td:
        t = ln(c)
        if t in ("input", "select1", "select"):
            continue
        if t == "label":
            parts.append("".join(c.itertext()))
        else:
            parts.append("".join(c.itertext()))
        if c.tail:
            parts.append(c.tail)
    return _clean("".join(parts))


def _find_input(td):
    for c in td.iter():
        if ln(c) in ("input", "select1", "select"):
            return c
    return None


def parse_memos(txt_text: str):
    out = []
    if not txt_text:
        return out
    try:
        root = etree.fromstring(txt_text.encode("utf-8") if isinstance(txt_text, str) else txt_text)
    except Exception:
        return out
    for m in root.iter("{*}memo"):
        raw = "".join(m.itertext())
        raw = raw.replace("&lt;br&gt;", "\n").replace("<br>", "\n").replace("&lt;br/&gt;", "\n")
        txt = re.sub(r"[ \t]+", " ", raw).strip()
        if txt:
            out.append((m.get("id", ""), txt))
    return out


def build_form_workbook(xfm_text: str, txt_text: str = "", code: str = "", name: str = "",
                        attachments: dict | None = None, tree: dict | None = None,
                        include_units: bool = False, unit_xfms: dict | None = None) -> Workbook:
    root = etree.fromstring(xfm_text.encode("utf-8") if isinstance(xfm_text, str) else xfm_text)
    body = next((e for e in root.iter() if ln(e) == "body"), root)
    fi = next((e for e in root.iter() if ln(e) == "form-info"), None)
    title = (fi.get("title_ko") if fi is not None else "") or name or code
    title = re.sub(r"^\d+_", "", title)

    wb = Workbook()
    ws = wb.active
    ws.title = "서식"
    ws.sheet_view.showGridLines = False
    r = 1
    map_rows = []
    dv_need = {}

    maxcol = 2
    colpx = {}
    for tb in body.iter("{*}table"):
        cols = list(tb.iter("{*}col"))
        for j, cc in enumerate(cols, 1):
            colpx[j] = max(colpx.get(j, 0), _int(cc.get("width") or _style_px(cc, "width"), 70))
        maxcol = max(maxcol, len(cols))

    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=maxcol)
    tc = ws.cell(r, 1, title)
    tc.font = TITLE_FONT
    tc.alignment = CENTER
    ws.row_dimensions[r].height = 30
    r += 2

    rtree = root.getroottree()

    def topof(el):
        m = re.search(r"top:\s*(\d+)", el.get("style", "") or "")
        return int(m.group(1)) if m else 999999

    in_table = set()
    for tb in body.iter("{*}table"):
        for d in tb.iterdescendants():
            in_table.add(rtree.getpath(d))
    units = []
    for e in body.iter():
        if rtree.getpath(e) in in_table:
            continue
        if ln(e) == "table":
            units.append((topof(e), "table", e, ""))
        else:
            txt = _ko(e.get("default", ""))
            if not txt and (e.text or "").strip() and not any(ln(x) == "table" for x in e.iter()):
                txt = _clean("".join(e.itertext()))
            if txt:
                units.append((topof(e), "text", e, txt))
    units.sort(key=lambda u: u[0])

    def merged_line(text, font=None, align=None, fill=None, height=None):
        nonlocal r
        ec = max(maxcol, 1)
        if ec > 1:
            ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ec)
        c = ws.cell(r, 1, text)
        c.font = font or Font()
        c.alignment = align or WRAPL
        if fill:
            c.fill = fill
        if height:
            ws.row_dimensions[r].height = height
        r += 1

    def render_table(tbl):
        nonlocal r, maxcol
        rows = list(tbl.iter("{*}tr"))
        occ = set()
        base = r
        for rr, tr in enumerate(rows):
            c = 0
            for cell in tr:
                if ln(cell) not in ("td", "th"):
                    continue
                while (rr, c) in occ:
                    c += 1
                cs = _int(_attr(cell, "colspan"), 1)
                rs = _int(_attr(cell, "rowspan"), 1)
                er, ec = base + rr, 1 + c
                inp = _find_input(cell)
                anchor = ws.cell(er, ec)
                if cs > 1 or rs > 1:
                    ws.merge_cells(start_row=er, start_column=ec, end_row=er + rs - 1, end_column=ec + cs - 1)
                if inp is not None:
                    anchor.fill = INPUT_FILL
                    anchor.font = INPUT_FONT
                    lname = _localname(inp.get("ref", ""))
                    opts = [o[0] for o in _options(inp)] if ln(inp) in ("select1", "select") else []
                    if lname:
                        map_rows.append((lname, anchor.coordinate, tuple(opts)))
                    if opts:
                        d = dv_need.setdefault("|".join(opts), {"opts": opts, "cells": []})
                        d["cells"].append(anchor.coordinate)
                else:
                    val = _cell_text(cell)
                    anchor.value = val
                    if val:
                        anchor.font = HEAD_FONT
                        anchor.fill = HEAD_FILL
                al = (cell.get("style", "") or "")
                anchor.alignment = CENTER if "text-align:center" in al else WRAPL
                for rrr in range(er, er + rs):
                    for ccc in range(ec, ec + cs):
                        ws.cell(rrr, ccc).border = BORDER
                for dr in range(rs):
                    for dc in range(cs):
                        if dr:
                            occ.add((rr + dr, c + dc))
                c += cs
            maxcol = max(maxcol, c)
        r = base + len(rows) + 1

    prev = None
    for top, kind, blk, txt in units:
        if kind == "table":
            render_table(blk)
        else:
            if txt == prev or txt == title:
                continue
            prev = txt
            is_note = txt.lstrip().startswith(("▶", "※"))
            merged_line(txt, NOTE_FONT if is_note else None, align=WRAPL)

    if dv_need:
        wc = wb.create_sheet("코드표")
        wc.sheet_view.showGridLines = False
        col = 1
        for key, d in dv_need.items():
            cl = get_column_letter(col)
            hc = wc.cell(1, col, "선택값")
            hc.font = HEAD_FONT
            hc.fill = HEAD_FILL
            for i2, o in enumerate(d["opts"], 2):
                wc.cell(i2, col, o)
            wc.column_dimensions[cl].width = 22
            rng = f"'코드표'!${cl}$2:${cl}${1 + len(d['opts'])}"
            dv = DataValidation(type="list", formula1=rng, allow_blank=True)
            ws.add_data_validation(dv)
            for addr in d["cells"]:
                dv.add(ws[addr])
            col += 1

    for j in range(1, maxcol + 1):
        ws.column_dimensions[get_column_letter(j)].width = min(max(colpx.get(j, 90) / 6.4, 8), 40)

    memos = parse_memos(txt_text)
    if memos:
        wg = wb.create_sheet("기재요령")
        wg.sheet_view.showGridLines = False
        wg.column_dimensions["A"].width = 108
        wg.cell(1, 1, f"[{code}] {title} — 기재상 주의사항").font = Font(bold=True, size=13, color="1F3864")
        rr = 3
        for _id, txt in memos:
            for para in txt.split("\n"):
                cc = wg.cell(rr, 1, para)
                cc.alignment = WRAPL
                rr += 1
            rr += 1

    main_xfm = xfm_text if isinstance(xfm_text, str) else xfm_text.decode("utf-8")
    if tree:
        write_form_index_sheet(wb, code, title, tree.get("units") or [],
                               tree.get("attachments") or [])
    else:
        if attachments and attachments.get("attachments"):
            src = attachments.get("source") or {}
            wa = wb.create_sheet("첨부서류")
            wa.sheet_view.showGridLines = False
            wa.column_dimensions["A"].width = 6
            wa.column_dimensions["B"].width = 50
            wa.cell(1, 1, f"[{code}] {title} — 첨부서류(유사사례 참고)").font = Font(bold=True, size=13, color="1F3864")
            wa.cell(2, 1, "※ 거래소 서식은 첨부 데이터가 없어, KIND에서 최근 실제 유사공시의 첨부문서를 스크래핑한 참고 목록입니다.").font = NOTE_FONT
            if src:
                wa.cell(3, 1, f"유사사례 출처: {src.get('date','')}  {src.get('company','')}  |  {src.get('reportNm','')}").font = NOTE_FONT
                lk = wa.cell(4, 1, src.get("url", ""))
                lk.font = Font(color="0563C1", underline="single", size=9)
                if src.get("url"):
                    lk.hyperlink = src["url"]
            hr = 6
            for col, txt in ((1, "No"), (2, "첨부문서명")):
                c = wa.cell(hr, col, txt)
                c.font = HEAD_FONT
                c.fill = HEAD_FILL
                c.border = BORDER
                c.alignment = CENTER
            for i, nm in enumerate(attachments["attachments"], 1):
                a = wa.cell(hr + i, 1, i)
                a.border = BORDER
                a.alignment = CENTER
                b = wa.cell(hr + i, 2, nm)
                b.border = BORDER
            wa.sheet_properties.tabColor = ATTACH_TAB_COLOR
        write_unit_checklist_sheet(wb, extract_insertable_units(main_xfm))

    if include_units and unit_xfms:
        want = tree.get("units") if tree else extract_insertable_units(main_xfm)
        build_unit_sheets(wb, [{"key": u["key"], "name": u.get("name", ""),
                                "xfm_text": unit_xfms.get(u["key"])}
                               for u in (want or []) if unit_xfms.get(u["key"])])

    wm = wb.create_sheet("_입력맵")
    wm.sheet_state = "hidden"
    wm["A1"], wm["B1"], wm["C1"] = "요소", "셀", "옵션"
    for i, (lname, addr, opts) in enumerate(map_rows, 2):
        wm.cell(i, 1, lname)
        wm.cell(i, 2, addr)
        wm.cell(i, 3, " / ".join(opts))
    wmeta = wb.create_sheet("_meta")
    wmeta.sheet_state = "hidden"
    wmeta["A1"], wmeta["B1"] = "code", code
    wmeta["A2"], wmeta["B2"] = "name", name
    b64 = base64.b64encode((xfm_text.encode("utf-8") if isinstance(xfm_text, str) else xfm_text)).decode("ascii")
    rr = 5
    for i in range(0, len(b64), B64_CHUNK):
        wmeta.cell(rr, 1, "xfm_b64")
        wmeta.cell(rr, 2, b64[i:i + B64_CHUNK])
        rr += 1

    _lead = ("서식", "첨부·단위서식 목록", "단위서식 안내", "기재요령", "첨부서류")
    order = sorted([s for s in wb._sheets if s.title in _lead], key=lambda s: _lead.index(s.title)) + \
            [s for s in wb._sheets if s.title not in _lead]
    wb._sheets = order
    wb.active = 0
    return wb


def load_embedded_xfm(wb) -> str | None:
    if "_meta" not in wb.sheetnames:
        return None
    wm = wb["_meta"]
    parts = []
    for row in wm.iter_rows(values_only=True):
        if row and row[0] == "xfm_b64" and row[1]:
            parts.append(str(row[1]))
    if not parts:
        return None
    return base64.b64decode("".join(parts)).decode("utf-8", "replace")


def extract_insertable_units(xfm_text: str) -> list[dict]:
    out, seen = [], set()
    for m in re.finditer(r'<xf:label\b([^>]*href="url:editor\.do;[^"]*")([^>]*)>(.*?)</xf:label>',
                         xfm_text, re.S):
        attr = m.group(1) + m.group(2)
        k = re.search(r'key:(\w+)', attr)
        mo = re.search(r'maxOccurs:(\d+)', attr)
        nm = re.search(r'『([^』]+)』', m.group(3))
        if k and k.group(1) not in seen:
            seen.add(k.group(1))
            out.append({"key": k.group(1), "name": nm.group(1) if nm else "",
                        "max": int(mo.group(1)) if mo else 1})
    return out


def write_unit_checklist_sheet(wb, units) -> bool:
    if not units:
        return False
    ws = wb.create_sheet(_safe_sheet_name(wb, "단위서식 안내"))
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 5
    ws.column_dimensions["B"].width = 40
    ws.column_dimensions["C"].width = 12
    ws.cell(1, 1, "삽입 가능한 단위서식").font = Font(bold=True, size=13, color="1F3864")
    ws.cell(2, 1, "※ 이 서식에 삽입할 수 있는 단위서식 목록입니다. 실제 삽입·작성은 KIND 편집기에서 하며, "
                  "제출한 .ksd를 [거래소 .ksd→엑셀]로 올리면 삽입된 단위서식이 개별 시트로 채워집니다.").font = NOTE_FONT
    hr = 4
    for col, txt in ((1, "No"), (2, "단위서식"), (3, "최대 삽입")):
        c = ws.cell(hr, col, txt)
        c.font = HEAD_FONT; c.fill = HEAD_FILL; c.border = BORDER; c.alignment = CENTER
    for i, u in enumerate(units, 1):
        ws.cell(hr + i, 1, i).border = BORDER
        ws.cell(hr + i, 1).alignment = CENTER
        ws.cell(hr + i, 2, u["name"] or u["key"]).border = BORDER
        ws.cell(hr + i, 3, u["max"]).border = BORDER
        ws.cell(hr + i, 3).alignment = CENTER
    ws.sheet_properties.tabColor = UNIT_TAB_COLOR
    return True


def write_unit_forms_sheet(wb, unit_forms) -> bool:
    if not unit_forms:
        return False
    total = {}
    for uf in unit_forms:
        total[uf["key"]] = total.get(uf["key"], 0) + 1
    counts = {}
    at = 1
    for uf in unit_forms:
        counts[uf["key"]] = counts.get(uf["key"], 0) + 1
        suffix = f" ({counts[uf['key']]})" if total[uf["key"]] > 1 else ""
        ws = wb.create_sheet(_safe_sheet_name(wb, f"[단위]{uf['title']}{suffix}"))
        ws.sheet_view.showGridLines = False
        ws.column_dimensions["A"].width = 34
        ws.column_dimensions["B"].width = 44
        tc = ws.cell(1, 1, f"『{uf['title']}』{suffix}  (단위서식)")
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=2)
        tc.font = Font(bold=True, size=13, color="FFFFFF")
        tc.fill = PatternFill("solid", fgColor="4472C4")
        tc.alignment = Alignment(vertical="center", horizontal="left", indent=1)
        ws.row_dimensions[1].height = 24
        r = 3
        for label, val in uf["rows"]:
            a = ws.cell(r, 1, label)
            a.font = HEAD_FONT; a.fill = HEAD_FILL; a.border = BORDER; a.alignment = WRAPL
            b = ws.cell(r, 2, val)
            b.border = BORDER; b.alignment = WRAPL
            r += 1
        ws.sheet_properties.tabColor = UNIT_TAB_COLOR
        wb._sheets.remove(ws)
        wb._sheets.insert(at, ws)
        at += 1
    return True


def write_form_index_sheet(wb, code, title, units, attachments) -> None:
    ws = wb.create_sheet(_safe_sheet_name(wb, "첨부·단위서식 목록"))
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 5
    ws.column_dimensions["B"].width = 11
    ws.column_dimensions["C"].width = 42
    ws.column_dimensions["D"].width = 12
    ws.column_dimensions["E"].width = 10
    ws.cell(1, 1, f"[{code}] {title} — 첨부·단위서식 목록").font = Font(bold=True, size=13, color="1F3864")
    ws.cell(2, 1, "※ 이 서식 작성 시 함께 제출·삽입하는 문서 목록입니다. 첨부서류=별도 제출 문서, "
                  "단위서식=본문에 삽입하는 반복 서식(개별 입력 시트로 포함 가능).").font = NOTE_FONT
    hr = 4
    for col, txt in ((1, "No"), (2, "구분"), (3, "명칭"), (4, "코드/키"), (5, "비고")):
        c = ws.cell(hr, col, txt)
        c.font = HEAD_FONT
        c.fill = HEAD_FILL
        c.border = BORDER
        c.alignment = CENTER
    kind_fill = {"단위서식": PatternFill("solid", fgColor="DCE6F7"),
                 "첨부서류": PatternFill("solid", fgColor="FCE7D6")}
    r = hr + 1
    n = 0
    for u in units:
        n += 1
        vals = [n, "단위서식", u.get("name") or u["key"], u["key"],
                f"최대 {u.get('max', 1)}건"]
        for col, v in enumerate(vals, 1):
            c = ws.cell(r, col, v)
            c.border = BORDER
            c.alignment = CENTER if col in (1, 2, 4, 5) else WRAPL
            if col == 2:
                c.fill = kind_fill["단위서식"]
                c.font = Font(bold=True, color="2F5496")
        r += 1
    for a in attachments:
        n += 1
        vals = [n, "첨부서류", a.get("name") or a.get("code"),
                f"{a.get('code','')}({a.get('version','')})", ""]
        for col, v in enumerate(vals, 1):
            c = ws.cell(r, col, v)
            c.border = BORDER
            c.alignment = CENTER if col in (1, 2, 4, 5) else WRAPL
            if col == 2:
                c.fill = kind_fill["첨부서류"]
                c.font = Font(bold=True, color="C55A11")
        r += 1
    if n == 0:
        ws.cell(r, 1, "(딸린 첨부서류·단위서식이 없습니다.)").font = NOTE_FONT
    ws.sheet_properties.tabColor = ATTACH_TAB_COLOR


def _render_compact_table(ws, xfm_text, start_row=1, map_rows=None):
    root = etree.fromstring(xfm_text.encode("utf-8") if isinstance(xfm_text, str) else xfm_text)
    body = next((e for e in root.iter() if ln(e) == "body"), root)
    r = start_row
    maxcol = 2
    for tb in body.iter("{*}table"):
        rows = list(tb.iter("{*}tr"))
        base = r
        occ = set()
        for rr, tr in enumerate(rows):
            c = 0
            for cell in tr:
                if ln(cell) not in ("td", "th"):
                    continue
                while (rr, c) in occ:
                    c += 1
                cs = _int(_attr(cell, "colspan"), 1)
                rs = _int(_attr(cell, "rowspan"), 1)
                er, ec = base + rr, 1 + c
                inp = _find_input(cell)
                anchor = ws.cell(er, ec)
                if cs > 1 or rs > 1:
                    ws.merge_cells(start_row=er, start_column=ec, end_row=er + rs - 1, end_column=ec + cs - 1)
                if inp is not None:
                    anchor.fill = INPUT_FILL
                    anchor.font = INPUT_FONT
                    opts = [o[0] for o in _options(inp)] if ln(inp) in ("select1", "select") else []
                    if opts:
                        anchor.comment = Comment(" / ".join(opts), "form")
                    if map_rows is not None:
                        lname = _localname(inp.get("ref", ""))
                        if lname:
                            map_rows.append((lname, anchor.coordinate, tuple(opts)))
                else:
                    v = _cell_text(cell)
                    anchor.value = v
                    if v:
                        anchor.font = HEAD_FONT
                        anchor.fill = HEAD_FILL
                al = (cell.get("style", "") or "")
                anchor.alignment = CENTER if "text-align:center" in al else WRAPL
                for rrr in range(er, er + rs):
                    for ccc in range(ec, ec + cs):
                        ws.cell(rrr, ccc).border = BORDER
                for dr in range(rs):
                    for dc in range(cs):
                        if dr:
                            occ.add((rr + dr, c + dc))
                c += cs
            maxcol = max(maxcol, c)
        r = base + len(rows) + 1
    return maxcol, r


def build_unit_sheets(wb, units) -> int:
    made = 0
    umap = []
    for u in units:
        xfm = u.get("xfm_text")
        if not xfm:
            continue
        title = u.get("name") or u["key"]
        sheet_title = _safe_sheet_name(wb, f"[단위]{title}")
        ws = wb.create_sheet(sheet_title)
        ws.sheet_view.showGridLines = False
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=4)
        tc = ws.cell(1, 1, f"『{title}』  (단위서식 {u['key']})")
        tc.font = Font(bold=True, size=13, color="FFFFFF")
        tc.fill = PatternFill("solid", fgColor=UNIT_TAB_COLOR)
        tc.alignment = Alignment(vertical="center", horizontal="left", indent=1)
        ws.row_dimensions[1].height = 24
        mr = []
        try:
            maxcol, _ = _render_compact_table(ws, xfm, start_row=3, map_rows=mr)
        except Exception:
            maxcol = 2
            ws.cell(3, 1, "(단위서식 렌더 실패 — 원본 .xfm 확인 필요)").font = NOTE_FONT
        for lname, addr, opts in mr:
            umap.append((u["key"], sheet_title, lname, addr, " / ".join(opts)))
        for j in range(1, max(maxcol, 2) + 1):
            ws.column_dimensions[get_column_letter(j)].width = 24
        ws.sheet_properties.tabColor = UNIT_TAB_COLOR
        made += 1
    if umap:
        wu = wb.create_sheet("_단위맵")
        wu.sheet_state = "hidden"
        wu.append(["key", "시트", "요소", "셀", "옵션"])
        for row in umap:
            wu.append(list(row))
    return made


def read_unit_form_rows(wb) -> dict:
    if "_단위맵" not in wb.sheetnames:
        return {}
    wu = wb["_단위맵"]
    by_key = {}
    for row in wu.iter_rows(min_row=2, values_only=True):
        if not row or not row[0] or not row[2] or not row[3]:
            continue
        key, sheet, lname, addr = str(row[0]), str(row[1]), str(row[2]), str(row[3])
        if sheet not in wb.sheetnames:
            continue
        v = wb[sheet][addr].value
        by_key.setdefault(key, []).append((lname, "" if v is None else str(v)))
    return {k: rows for k, rows in by_key.items() if any((v or "").strip() for _l, v in rows)}


def build_unit_form_workbook(xfm_text: str, key: str = "", name: str = "") -> Workbook:
    wb = Workbook()
    ws = wb.active
    ws.title = _safe_sheet_name(wb, (name or key or "단위서식"))
    ws.sheet_view.showGridLines = False
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=4)
    tc = ws.cell(1, 1, f"『{name or key}』  (단위서식 {key})")
    tc.font = Font(bold=True, size=13, color="FFFFFF")
    tc.fill = PatternFill("solid", fgColor=UNIT_TAB_COLOR)
    tc.alignment = Alignment(vertical="center", horizontal="left", indent=1)
    ws.row_dimensions[1].height = 24
    maxcol, _ = _render_compact_table(ws, xfm_text, start_row=3)
    for j in range(1, max(maxcol, 2) + 1):
        ws.column_dimensions[get_column_letter(j)].width = 24
    ws.sheet_properties.tabColor = UNIT_TAB_COLOR
    return wb


def fill_form_workbook(wb, facts, xfm_text=None) -> int:
    from collections import defaultdict, deque
    if "_입력맵" not in wb.sheetnames or "서식" not in wb.sheetnames:
        return 0
    ws, wm = wb["서식"], wb["_입력맵"]
    addr_q = defaultdict(deque)
    for row in wm.iter_rows(min_row=2, values_only=True):
        if row and row[0] and row[1]:
            addr_q[str(row[0])].append(str(row[1]))
    code2label = {}
    if xfm_text:
        root = etree.fromstring(xfm_text.encode("utf-8") if isinstance(xfm_text, str) else xfm_text)
        for el in root.iter():
            if ln(el) in ("select1", "select"):
                lname = _localname(el.get("ref", ""))
                m = {val: lab for lab, val in _options(el) if val}
                if m and lname:
                    code2label[lname] = m
    fact_q = defaultdict(deque)
    for f in facts:
        fact_q[f.get("localname", "")].append(f.get("value", ""))
    filled = 0
    for lname, addrs in addr_q.items():
        vals = fact_q.get(lname)
        if not vals:
            continue
        for addr in addrs:
            if not vals:
                break
            v = vals.popleft()
            v = code2label.get(lname, {}).get(v, v)
            if v not in ("", None):
                ws[addr] = v
                filled += 1
    return filled


def read_form_rows(wb):
    wm = wb["_입력맵"]
    ws = wb["서식"]
    rows = []
    for row in wm.iter_rows(min_row=2, values_only=True):
        if not row or not row[0] or not row[1]:
            continue
        lname, addr = str(row[0]), str(row[1])
        v = ws[addr].value
        rows.append((lname, "" if v is None else str(v)))
    return rows

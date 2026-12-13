#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations

import re
from lxml import etree
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from openpyxl.comments import Comment

THIN = Side(style="thin", color="9DB2C7")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HEAD_FILL = PatternFill("solid", fgColor="D9E1F2")
INPUT_FILL = PatternFill("solid", fgColor="FFF7D6")
REQ_FILL = PatternFill("solid", fgColor="FCE4D6")
SCRATCH_FILL = PatternFill("solid", fgColor="F3F4F6")
TITLE_FONT = Font(bold=True, size=12, color="1F3864")
HEAD_FONT = Font(bold=True)
INPUT_FONT = Font(color="1F4E79")
SCRATCH_FONT = Font(italic=True, color="9CA3AF", size=9)
BOUND = Side(style="medium", color="9CA3AF")

ALIGN_MAP = {"CENTER": "center", "RIGHT": "right", "LEFT": "left"}
SCRATCH_COLS = 8
RESERVED = {"코드표", "_입력맵", "_원본"}

LOCATOR_NO_DESCEND = {
    "COMPANY-NAME", "COMMENT", "WARNING", "SUMMARY",
    "FORMULA-VERSION", "FILENAME", "LIBRARYLIST",
    "IMG", "PGBRK", "COL",
}


def ln(el) -> str:
    return etree.QName(el).localname


def enumerate_tables(root) -> dict:
    tree = root.getroottree()
    seq, i = {}, 0
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        if ln(el).upper() != "TABLE":
            continue
        p, hidden = el.getparent(), False
        while p is not None:
            if isinstance(p.tag, str) and ln(p).upper() in LOCATOR_NO_DESCEND:
                hidden = True
                break
            p = p.getparent()
        if hidden:
            continue
        seq[tree.getpath(el)] = i
        i += 1
    return seq


def enumerate_paragraphs(root) -> dict:
    tree = root.getroottree()
    stop = LOCATOR_NO_DESCEND | {"TABLE", "P"}
    seq, i = {}, 0
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        if ln(el).upper() != "P":
            continue
        p, skip = el.getparent(), False
        while p is not None:
            if isinstance(p.tag, str) and ln(p).upper() in stop:
                skip = True
                break
            p = p.getparent()
        if skip:
            continue
        seq[tree.getpath(el)] = i
        i += 1
    return seq


def clean_display(s: str) -> str:
    return (s or "").replace("&cr;", "\n").replace("&CR;", "\n")


def encode_value(s: str) -> str:
    return (s or "").replace("\r\n", "\n").replace("\n", "&cr;")


def cell_text(el) -> str:
    parts = []
    if el.text:
        parts.append(el.text)
    for c in el:
        if ln(c) == "BR":
            parts.append("\n")
        parts.append("".join(c.itertext()))
        if c.tail:
            parts.append(c.tail)
    txt = clean_display("".join(parts))
    return re.sub(r"[ \t]+", " ", txt).strip()


def _int(v, default=1) -> int:
    return int(v) if v and str(v).isdigit() else default


def build_field_index(root) -> dict:
    tree = root.getroottree()
    idx, i = {}, 0
    for el in root.iter():
        if ln(el) in ("TU", "TE") and (el.get("AUNIT") or el.get("ACODE")):
            idx[tree.getpath(el)] = i
            i += 1
    return idx


def sanitize_sheet_name(name: str, used: set) -> str:
    name = re.sub(r"[\[\]:\*\?/\\]", " ", name or "").strip()
    name = re.sub(r"\s+", " ", name)[:28] or "섹션"
    base, n = name, 2
    while name in used or name in RESERVED:
        suf = f" {n}"
        name = base[:28 - len(suf)] + suf
        n += 1
    used.add(name)
    return name


class FormRenderer:
    def __init__(self, wb, wmap, fields, lists, meta, note_anchors=None, collector=None):
        self.wb = wb
        self.wmap = wmap
        self.fields = fields
        self.lists = lists
        self.meta = meta or {}
        self.note_anchors = note_anchors or {}
        self.map_rows = []
        self._used = set()
        self.ws = None
        self.r = 1
        self.maxcol = 1
        self.colpx = {}
        self.collector = collector
        self._tblseq = {}
        self._pseq = {}

    def _has_content(self, el) -> bool:
        for d in el.iter():
            t = ln(d)
            if t in ("TABLE", "TITLE", "COVER-TITLE"):
                return True
            if t == "P" and (d.text or "").strip():
                return True
        return False

    def _tab_name(self, el) -> str:
        for d in el.iter():
            if ln(d) in ("TITLE", "COVER-TITLE"):
                t = re.sub(r"\s+", " ", "".join(d.itertext()).strip())
                if t:
                    return t
        return {"COVER": "표지", "TOC": "목차"}.get(ln(el), ln(el))

    def _ancestor_titles(self, node):
        out = []
        p = node.getparent()
        while p is not None:
            if ln(p).startswith("SECTION"):
                for ch in p:
                    if ln(ch) in ("TITLE", "COVER-TITLE"):
                        t = re.sub(r"\s+", " ", "".join(ch.itertext()).strip())
                        if t:
                            out.append(t)
                        break
            p = p.getparent()
        return list(reversed(out))

    def _start_sheet_named(self, name):
        self.ws = self.wb.create_sheet(sanitize_sheet_name(name, self._used))
        self.ws.sheet_view.showGridLines = False
        self.r = 1
        self.maxcol = 1
        self.colpx = {}
        if self.collector is not None:
            self.collector["sheets"].append(self.ws.title)

    def _finish_sheet(self):
        ws = self.ws
        last = ws.max_row
        if self.collector is not None:
            self.collector["sheetmeta"][ws.title] = {"maxcol": self.maxcol, "maxrow": last}
        for j in range(1, self.maxcol + 1):
            px = self.colpx.get(j, 80)
            ws.column_dimensions[get_column_letter(j)].width = min(max(px / 7.0, 8), 48)
        bcol = self.maxcol + 1
        scol = self.maxcol + 2
        rows = max(last, 1)
        for rr in range(1, rows + 1):
            ws.cell(rr, bcol).border = Border(right=BOUND)
            for cc in range(scol, scol + SCRATCH_COLS):
                ws.cell(rr, cc).fill = SCRATCH_FILL
        lab = ws.cell(1, scol, "▼ 작업영역 (DSD 미반영) — 자유 계산용. 결과를 왼쪽 노란칸에 입력하세요.")
        lab.font = SCRATCH_FONT
        lab.comment = Comment("이 오른쪽 회색 영역은 .dsd 로 저장되지 않습니다.\n"
                              "SUM 등 임시 계산에 자유롭게 쓰고, 최종 값만 왼쪽 노란 입력칸에 적으세요.",
                              "dsd_form")
        ws.column_dimensions[get_column_letter(bcol)].width = 2

    def render_table(self, tbl):
        cols = [c for c in tbl.iter("{*}COL")]
        widths = [_int(c.get("WIDTH"), 60) for c in cols] or [400]
        for j, w in enumerate(widths, 1):
            self.colpx[j] = max(self.colpx.get(j, 0), w)
        self.maxcol = max(self.maxcol, len(widths))

        col = self.collector
        tseq = nested = None
        if col is not None:
            tseq = self._tblseq.get(self._tree.getpath(tbl))
            nested = any(True for _ in tbl.iterdescendants("{*}TABLE"))
            prov_ok = (tseq is not None) and not nested

        rows = [tr for tr in tbl.iter("{*}TR")]
        occupied = set()
        thead_rows = {self._tree.getpath(tr) for thead in tbl.iter("{*}THEAD") for tr in thead.iter("{*}TR")}
        for rrel, tr in enumerate(rows):
            is_head_row = self._tree.getpath(tr) in thead_rows
            if col is not None:
                col["rows"][(self.ws.title, self.r + rrel)] = {
                    "t": tseq, "tr": rrel, "ok": prov_ok}
            c = 0
            tdi = -1
            for cell in tr:
                if ln(cell) not in ("TD", "TH", "TU", "TE"):
                    continue
                tdi += 1
                while (rrel, c) in occupied:
                    c += 1
                cs, rs = _int(cell.get("COLSPAN"), 1), _int(cell.get("ROWSPAN"), 1)
                if col is not None:
                    col["cells"][(self.ws.title, self.r + rrel, 1 + c)] = {
                        "kind": "cell" if prov_ok else "nested",
                        "t": tseq, "tr": rrel, "td": tdi, "tag": ln(cell)}
                self._place_cell(cell, ln(cell), self.r + rrel, 1 + c, cs, rs, is_head_row)
                for dr in range(rs):
                    for dc in range(cs):
                        if dr or dc:
                            occupied.add((rrel + dr, c + dc))
                c += cs
            self.maxcol = max(self.maxcol, c)
        self.r += len(rows)

    def _place_cell(self, cell, t, er, ec, cs, rs, is_head_row):
        ws = self.ws
        anchor = ws.cell(er, ec)
        if cs > 1 or rs > 1:
            ws.merge_cells(start_row=er, start_column=ec,
                           end_row=er + rs - 1, end_column=ec + cs - 1)
        if t in ("TU", "TE") and (fi := self._fidx.get(self._tree.getpath(cell))) is not None:
            raw = self.fields[fi]["value"] if fi < len(self.fields) else cell_text(cell)
            anchor.value = clean_display(raw)
            fm = self.meta.get(cell.get("AUNIT") or cell.get("ACODE") or "", {})
            anchor.fill = REQ_FILL if fm.get("required") else INPUT_FILL
            anchor.font = INPUT_FONT
            self.map_rows.append((fi, ws.title, anchor.coordinate, fm.get("list", "")))
        elif t in ("TU", "TE"):
            anchor.value = cell_text(cell)
        else:
            anchor.value = cell_text(cell)
            if is_head_row or t == "TH":
                anchor.fill = HEAD_FILL
                anchor.font = HEAD_FONT
        al = ALIGN_MAP.get(cell.get("ALIGN", ""))
        anchor.alignment = Alignment(wrap_text=True, vertical="center",
                                     horizontal=al or ("center" if (is_head_row or t == "TH") else "left"))
        for rr in range(er, er + rs):
            for cc in range(ec, ec + cs):
                ws.cell(rr, cc).border = BORDER

    def _merged_line(self, txt, font, align=None, height=None):
        ws = self.ws
        ec = max(self.maxcol, 1)
        if ec > 1:
            ws.merge_cells(start_row=self.r, start_column=1, end_row=self.r, end_column=ec)
        if self.collector is not None:
            self.collector["text"][(ws.title, self.r)] = txt
        c = ws.cell(self.r, 1, txt)
        if font:
            c.font = font
        c.alignment = align or Alignment(wrap_text=True, vertical="center", horizontal="left")
        if height:
            ws.row_dimensions[self.r].height = height
        self.r += 1

    def _note_link(self, aid):
        cell = self.note_anchors[aid]
        ws = self.ws
        ec = max(self.maxcol, 1)
        if ec > 1:
            ws.merge_cells(start_row=self.r, start_column=1, end_row=self.r, end_column=ec)
        if self.collector is not None:
            self.collector["text"][(ws.title, self.r)] = "(기재상의주의 링크)"
        c = ws.cell(self.r, 1, f"=HYPERLINK(\"#'기재상의주의'!{cell}\",\"▶ 기재상의 주의 보기\")")
        c.font = Font(size=9, color="0563C1", underline="single")
        self.r += 1

    def walk(self, el):
        t = ln(el)
        if t == "TABLE":
            self.render_table(el)
            self.r += 1
            return
        if t in ("TITLE", "COVER-TITLE"):
            txt = cell_text(el)
            if txt:
                self._merged_line(txt, TITLE_FONT, height=22)
            aid = el.get("AASSOCNOTE")
            if aid and aid in self.note_anchors:
                self._note_link(aid)
            return
        if t == "P":
            txt = cell_text(el)
            if txt:
                if self.collector is not None:
                    ps = self._pseq.get(self._tree.getpath(el))
                    if ps is not None:
                        self.collector["p"][(self.ws.title, self.r)] = ps
                self._merged_line(txt, None)
            else:
                self.r += 1
            return
        for child in el:
            self.walk(child)

    def _render_orphans(self, root, missing):
        elems, i = {}, 0
        for el in root.iter():
            if ln(el) in ("TU", "TE"):
                elems[i] = el
                i += 1
        self._start_sheet_named("기타(미분류)")
        ws = self.ws
        self.maxcol = 2
        ws.cell(1, 1, "항목/필드").font = HEAD_FONT
        ws.cell(1, 2, "입력값").font = HEAD_FONT
        r = 2
        for idx in missing:
            el = elems.get(idx)
            code = (el.get("AUNIT") or el.get("ACODE") or "") if el is not None else ""
            fm = self.meta.get(code, {})
            ws.cell(r, 1, fm.get("label") or code)
            c = ws.cell(r, 2, clean_display(self.fields[idx]["value"]))
            c.fill = INPUT_FILL
            c.font = INPUT_FONT
            self.map_rows.append((idx, ws.title, c.coordinate, fm.get("list", "")))
            r += 1
        self.r = r
        self._finish_sheet()

    SPLIT_TAG = {"part": "SECTION-1", "section": "SECTION-2", "none": None}

    def render(self, root, split="part"):
        self._tree = root.getroottree()
        self._fidx = build_field_index(root)
        if self.collector is not None:
            for k, dv in (("cells", {}), ("rows", {}), ("text", {}), ("p", {}),
                          ("sheets", []), ("sheetmeta", {})):
                self.collector.setdefault(k, dv)
            self._tblseq = enumerate_tables(root)
            self.collector["table_total"] = len(self._tblseq)
            self._pseq = enumerate_paragraphs(root)
            self.collector["p_total"] = len(self._pseq)
        body = root.find("{*}BODY")
        if body is None:
            body = root
        split_tag = self.SPLIT_TAG.get(split, "SECTION-1")
        n_tabs = 0

        if split_tag is None:
            self._start_sheet_named("서식")
            self.walk(body)
            self._finish_sheet()
            n_tabs = 1
        else:
            nodes = [el for el in body.iter()
                     if ln(el) in ("COVER", "TOC") or ln(el) == split_tag]
            for node in nodes:
                if not self._has_content(node):
                    continue
                anc = self._ancestor_titles(node)
                prefix = ""
                if split_tag == "SECTION-2" and anc:
                    m = re.match(r"제?\s*(\d+)\s*부", anc[-1])
                    prefix = f"{m.group(1)}부·" if m else ""
                self._start_sheet_named(prefix + self._tab_name(node))
                for a in anc:
                    self._merged_line(a, Font(bold=True, color="8497B0", size=10))
                self.walk(node)
                self._finish_sheet()
                n_tabs += 1
            covered = {fi for fi, *_ in self.map_rows}
            missing = [i for i in range(len(self.fields)) if i not in covered]
            if missing:
                self._render_orphans(root, missing)
                n_tabs += 1
        self.wmap["A1"], self.wmap["B1"], self.wmap["C1"], self.wmap["D1"] = "idx", "sheet", "cell", "list"
        for i, (fi, sheet, addr, lname) in enumerate(self.map_rows, start=2):
            self.wmap.cell(i, 1, fi)
            self.wmap.cell(i, 2, sheet)
            self.wmap.cell(i, 3, addr)
            self.wmap.cell(i, 4, lname or "")
        return len(self.map_rows), n_tabs


NOTE_SHEET = "기재상의주의"


_NUM_RE = re.compile(r"^-?\d{1,3}(?:,\d{3})*(?:\.\d+)?$|^-?\d+(?:\.\d+)?$")
_DATEISH_RE = re.compile(r"^(?:19|20)\d{2}\.(?:0?\d|1[0-2])$")
_UNIT_SCALE = (("백만원", 1_000_000), ("천원", 1_000), ("억원", 100_000_000))


def _detect_scale(texts) -> int:
    for t in texts:
        s = str(t or "")
        if not s:
            continue
        if "단위" in s or re.search(r"\(\s*(?:백만원|천원|억원|원)\s*\)", s):
            for word, mult in _UNIT_SCALE:
                if word in s:
                    return mult
            if re.search(r"\(\s*원\s*\)", s) or "단위" in s and " 원" in s:
                return 1
    return 1


_NUM_HEAD_NO = ("구분", "비고", "내용", "일자", "날짜", "성명", "명칭", "종류", "목적", "사유",
                "주소", "직위", "관계", "회사명", "법인명", "상호", "만기", "기간", "방법", "조건",
                "업종", "소재지", "대표", "담당", "계정과목", "과목", "항목")
_NUM_HEAD_YES = ("금액", "주식수", "주식 수", "수량", "지분율", "비율", "율", "%", "당기", "전기",
                 "당반기", "전반기", "당분기", "전분기", "기초", "기말", "증가", "감소", "취득",
                 "처분", "상각", "잔액", "가액", "합계", "소계", "단가", "평균", "원)", "(주)",
                 "천원", "백만원", "억원", "금리", "이자")


def _head_text(ws, r: int, c: int) -> str:
    v = ws.cell(r, c).value
    if v in (None, ""):
        for rng in ws.merged_cells.ranges:
            if rng.min_row <= r <= rng.max_row and rng.min_col <= c <= rng.max_col:
                v = ws.cell(rng.min_row, rng.min_col).value
                break
    return "" if v is None else str(v)


def _numeric_head(text: str) -> bool:
    t = " ".join(str(text or "").split())
    if not t or any(w in t for w in _NUM_HEAD_NO):
        return False
    return any(w in t for w in _NUM_HEAD_YES)


def _is_num_text(v) -> bool:
    return (isinstance(v, str) and bool(_NUM_RE.match(v.strip()))
            and not _DATEISH_RE.match(v.strip()) and any(ch.isdigit() for ch in v))


def _mirror_formula(col: int, scale: int, dec: int, fmt: str) -> str:
    ref = f'INDIRECT("RC{col}",0)&""'
    return f'=IFERROR(TEXT(ROUND(({ref})/{scale},{dec}),"{fmt}"),{ref})'


def add_unit_mirrors(wb, collector, field_coords) -> dict:
    from copy import copy as _copy
    by_table: dict = {}
    for (sh, r, c), prov in (collector.get("cells") or {}).items():
        if prov.get("kind") != "cell":
            continue
        by_table.setdefault((sh, prov.get("t")), []).append((r, c, prov.get("tag")))
    n_tables = n_cells = n_slots = 0
    placements: list = []
    for (sh, t), cells in sorted(by_table.items(), key=lambda kv: (kv[0][0], min(x[0] for x in kv[1]))):
        if sh not in wb.sheetnames:
            continue
        ws = wb[sh]
        coords = [(r, c) for r, c, _ in cells]
        tag_of = {(r, c): tag for r, c, tag in cells}
        minr = min(r for r, _ in coords)
        maxr = max(r for r, _ in coords)
        minc = min(c for _, c in coords)
        maxc = max(c for _, c in coords)
        rows_tags: dict = {}
        for (r, c), tag in tag_of.items():
            rows_tags.setdefault(r, set()).add(tag)
        head_rows = {r for r, tags in rows_tags.items() if tags == {"TH"}} or {minr}
        numeric = []
        for (r, c) in coords:
            if (sh, r, c) in field_coords:
                continue
            v = ws.cell(r, c).value
            if _is_num_text(v):
                numeric.append((r, c, v.strip()))
        num_cols = {c for _, c, _ in numeric}
        col_dec: dict = {}
        for _, c, s in numeric:
            col_dec[c] = max(col_dec.get(c, 0), len(s.split(".")[1]) if "." in s else 0)
        col_comma = {c for _, c, s in numeric if "," in s}
        head_of = {c: " ".join(_head_text(ws, hr, c) for hr in sorted(head_rows))
                   for c in range(minc, maxc + 1)}
        slots = []
        for (r, c) in coords:
            if (r in head_rows or c == minc or tag_of.get((r, c)) not in ("TD", None)
                    or (sh, r, c) in field_coords):
                continue
            v = ws.cell(r, c).value
            if v not in (None, "") and str(v).strip():
                continue
            if c not in num_cols and not _numeric_head(head_of.get(c)):
                continue
            label = any(isinstance(ws.cell(r, cc).value, str) and ws.cell(r, cc).value.strip()
                        and not _is_num_text(ws.cell(r, cc).value)
                        and not ws.cell(r, cc).value.startswith("=")
                        for cc in range(minc, c))
            if label:
                slots.append((r, c))
        if not numeric and not slots:
            continue
        around = [collector.get("text", {}).get((sh, rr)) for rr in range(max(1, minr - 4), minr)]
        for rr in range(minr, min(minr + 2, maxr) + 1):
            for cc in range(minc, maxc + 1):
                around.append(ws.cell(rr, cc).value)
        scale = _detect_scale(around)
        mb = (collector.get("sheetmeta", {}).get(sh, {}).get("maxcol", ws.max_column)) + 2
        off = mb - minc
        cap_r = minr - 1
        if cap_r >= 1 and ws.cell(cap_r, mb).value in (None, ""):
            cap = ws.cell(cap_r, mb, f"[작업·원단위] ×{scale:,} — 이 표를 고치면 왼쪽 표가 자동 반영(반올림)")
            cap.font = SCRATCH_FONT
        for c in range(minc, maxc + 1):
            src = ws.column_dimensions[get_column_letter(c)].width
            if src:
                ws.column_dimensions[get_column_letter(c + off)].width = src
        for (r, c) in coords:
            s, tgt = ws.cell(r, c), ws.cell(r, c + off)
            if s.has_style:
                tgt.border = _copy(s.border)
                tgt.alignment = _copy(s.alignment)
                if r in head_rows:
                    tgt.fill = _copy(s.fill)
        for rng in list(ws.merged_cells.ranges):
            if (minr <= rng.min_row and rng.max_row <= maxr
                    and minc <= rng.min_col and rng.max_col <= maxc):
                try:
                    ws.merge_cells(start_row=rng.min_row, start_column=rng.min_col + off,
                                   end_row=rng.max_row, end_column=rng.max_col + off)
                except Exception:
                    pass
        numset = {(r, c) for r, c, _ in numeric}
        slotset = set(slots)
        for (r, c) in coords:
            v = ws.cell(r, c).value
            tgt = ws.cell(r, c + off)
            if (r, c) in numset or (r, c) in slotset:
                if (r, c) in numset:
                    s = str(v).strip()
                    dec = len(s.split(".")[1]) if "." in s else 0
                    raw = float(s.replace(",", "")) * scale
                    tgt.value = int(raw) if raw == int(raw) else raw
                    comma = "," in s
                    n_cells += 1
                else:
                    pct = any(w in (head_of.get(c) or "") for w in ("율", "%"))
                    dec = col_dec.get(c, 2 if pct and c not in num_cols else 0)
                    comma = (c in col_comma) if c in num_cols else not pct
                    n_slots += 1
                fmt = ("#,##0" if comma else "0") + ("." + "0" * dec if dec else "")
                tgt.number_format = "#,##0" + ("." + "0" * dec if dec else "")
                ws.cell(r, c).value = _mirror_formula(c + off, scale, dec, fmt)
                hdr_txt = " ".join(str(ws.cell(hr, c).value or "")
                                   for hr in range(minr, min(minr + 2, maxr) + 1)
                                   if not str(ws.cell(hr, c).value or "").startswith("="))
                placements.append({"sheet": sh, "row": r, "col": c + off,
                                   "label": str(ws.cell(r, minc).value or ""),
                                   "header": hdr_txt.strip(), "scale": scale, "dec": dec})
            elif v not in (None, ""):
                tgt.value = v
                tgt.font = Font(size=9, color="6B7280")
        n_tables += 1
    return {"tables": n_tables, "cells": n_cells, "slots": n_slots, "placements": placements}


def part_note_titles(root):
    out = {}
    for el in root.iter():
        if ln(el) in ("TITLE", "COVER-TITLE"):
            aid = el.get("AASSOCNOTE")
            if aid and aid not in out:
                t = re.sub(r"\s+", " ", "".join(el.itertext()).strip())
                if t:
                    out[aid] = t
    return out


def parse_notes(root):
    ng = root.find("{*}NOTE-GROUP")
    if ng is None:
        return []
    notes = []
    for note in ng.findall("{*}NOTE"):
        paras = []
        for p in note:
            if ln(p) != "P":
                continue
            txt = clean_display("".join(p.itertext())).strip()
            links = [((a.text or a.get("HREF")).strip(), a.get("HREF"))
                     for a in p.iter() if ln(a) == "A" and a.get("HREF")]
            if txt or links:
                paras.append({"text": txt, "links": links})
        notes.append({"aid": note.get("AID", ""), "paras": paras})
    return notes


def write_notes_sheet(wb, root):
    notes = parse_notes(root)
    if not notes:
        return {}
    titles = part_note_titles(root)
    ws = wb.create_sheet(NOTE_SHEET)
    ws.sheet_view.showGridLines = False
    ws.sheet_properties.tabColor = "FFE699"
    ws.column_dimensions["A"].width = 3
    ws.column_dimensions["B"].width = 112
    top = ws.cell(1, 2, "📌 기재상의 주의 — 이 서식 작성 시 유의사항 (파트별). 각 섹션 탭의 '▶ 기재상의 주의 보기'로 연결됩니다.")
    top.font = Font(bold=True, size=12, color="1F3864")
    top.alignment = Alignment(wrap_text=True, vertical="center")
    hfont = Font(bold=True, size=11, color="1F4E79")
    hfill = PatternFill("solid", fgColor="D9E1F2")
    pfont = Font(size=10)
    lfont = Font(size=10, color="0563C1", underline="single")
    anchors = {}
    r = 3
    for nt in notes:
        aid = nt["aid"]
        label = titles.get(aid) or ("표지" if aid == "COVER" else aid)
        anchors[aid] = f"A{r}"
        ws.cell(r, 1, "◈").font = Font(size=8, color="9DB2C7")
        hc = ws.cell(r, 2, label)
        hc.font = hfont
        hc.fill = hfill
        hc.alignment = Alignment(wrap_text=True, vertical="center")
        r += 1
        for para in nt["paras"]:
            if para["text"]:
                c = ws.cell(r, 2, para["text"])
                c.font = pfont
                c.alignment = Alignment(wrap_text=True, vertical="top")
                r += 1
            for lbl, href in para["links"]:
                lbl = str(lbl).replace('"', "'")
                c = ws.cell(r, 2, f'=HYPERLINK("{href}","🔗 {lbl}")')
                c.font = lfont
                r += 1
        r += 1
    return anchors

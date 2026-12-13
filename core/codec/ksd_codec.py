#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import io
import json
import re
import sys
import zipfile
from pathlib import Path

import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.worksheet.datavalidation import DataValidation

FACT_RE = re.compile(
    r'<(?P<pfx>ns\d+):(?P<ln>[A-Za-z_][A-Za-z0-9_.-]*)(?=\s)(?P<attr>[^>]*\bcontextRef="[^"]*"[^>]*)>'
    r'(?P<val>.*?)</(?P=pfx):(?P=ln)>', re.S)


def read_contents(ksd_bytes: bytes) -> str:
    z = zipfile.ZipFile(io.BytesIO(ksd_bytes))
    name = "contents.xml" if "contents.xml" in z.namelist() else z.namelist()[0]
    return z.read(name).decode("utf-8")


def extract_facts(contents: str) -> list[dict]:
    out = []
    for m in FACT_RE.finditer(contents):
        val = m.group("val")
        if "<" in val:
            continue
        out.append({"prefix": m.group("pfx"), "localname": m.group("ln"),
                    "value": val.strip(), "start": m.start("val"), "end": m.end("val")})
    return out


LIB_TITLES = {
    "L7023": "의무보유",
    "L7030": "주식매수선택권 행사",
    "L7024": "종류주식 상세",
}
LIB_FIELD_LABELS = {
    "TargetPersonNameOfProtectedDeposition": "대상자 성명",
    "TargetPersonsRegistrationCodeOfProtectedDeposition": "생년월일/사업자번호",
    "TargetPersonTypeOfProtectedDepositionType1": "대상자 구분",
    "ObjectKindOfProtectedDepositionType1": "의무보유 대상종류",
    "ProtectedDepositionShareNumber": "의무보유 주식수",
    "ReasonForProtectedDepositionType1_1_kosdaq": "의무보유 사유1",
    "ReasonForProtectedDepositionType2_kosdaq": "의무보유 사유2",
    "DecisionMakingDate": "부여결의일",
    "DecisionMakingMethodType1": "부여결의방법",
    "TotalNumberOfSharesGranted": "부여주식수",
    "ExerciseDateOfStockOptionAllowance": "주식매수선택권 행사일",
    "StockAmountPaymentDate": "주금납입일(발행일)",
    "ExercisePrice": "행사가격",
    "NumberOfSharesIssued": "발행주식수",
    "TotalNumberOfShareExercised": "현재까지의 행사총주식수",
}
LIB_GROUP_DATE_LABELS = {
    "ProtectedDepositionPeriodGroup1": ("의무보유기간(사유1) 시작일", "의무보유기간(사유1) 종료일"),
    "ProtectedDepositionPeriodGroup2": ("의무보유기간(사유2) 시작일", "의무보유기간(사유2) 종료일"),
    "StockOptionExercisementPeriodGroup": ("행사기간 시작일", "행사기간 종료일"),
}
LIB_ENUM = {
    "DecisionMakingMethodType1": {"1": "주주총회", "2": "이사회"},
    "ObjectKindOfProtectedDepositionType1": {"1": "보통주식", "2": "종류주식"},
    "TargetPersonTypeOfProtectedDepositionType1": {"2": "특수관계인(영업양수도)"},
    "ReasonForProtectedDepositionType1_1_kosdaq": {"70": "해당사항없음"},
    "ReasonForProtectedDepositionType2_kosdaq": {"03": "기타 사유"},
}


def _lib_label(localname: str, group: str | None) -> str:
    if localname in ("FromDate", "ToDate") and group in LIB_GROUP_DATE_LABELS:
        return LIB_GROUP_DATE_LABELS[group][0 if localname == "FromDate" else 1]
    if localname == "FromDate":
        return "시작일"
    if localname == "ToDate":
        return "종료일"
    return LIB_FIELD_LABELS.get(localname, localname)


def extract_unit_forms(contents: str) -> list[dict]:
    from lxml import etree
    try:
        root = etree.fromstring(contents.encode("utf-8") if isinstance(contents, str) else contents)
    except Exception:
        return []
    out = []

    def walk(el, group, rows):
        for ch in el:
            cln = etree.QName(ch).localname
            kids = [k for k in ch if isinstance(k.tag, str)]
            if kids:
                walk(ch, cln, rows)
            else:
                val = (ch.text or "").strip()
                val = LIB_ENUM.get(cln, {}).get(val, val)
                rows.append((_lib_label(cln, group), val))

    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        lname = etree.QName(el).localname
        if not lname.startswith("Form_L"):
            continue
        key = lname.split("_", 1)[1]
        rows = []
        walk(el, None, rows)
        if rows:
            out.append({"key": key, "title": LIB_TITLES.get(key, key), "rows": rows})
    return out


def _label_text(raw: str) -> str:
    raw = re.sub(r"<[^>]+>", "", raw)
    raw = raw.replace("&nbsp;", " ").strip()
    m = re.search(r"ko:\s*(.*?)\s*;", raw)
    return (m.group(1) if m else raw).strip()


def parse_xfm(xfm_text: str) -> list[dict]:
    fields = []
    ctrl_re = re.compile(r'<xf:(input|select1|select|textarea)\b(?P<attr>[^>]*)>(?P<body>.*?)</xf:\1>', re.S)
    for m in ctrl_re.finditer(xfm_text):
        attr, body = m.group("attr"), m.group("body")
        ref = (re.search(r'\bref="([^"]+)"', attr) or [None, ""])[1]
        if not ref:
            continue
        localname = ref.rstrip("/").split(":")[-1].split("/")[-1]
        objtype = (re.search(r'ax:objType="([^"]*)"', attr) or [None, ""])[1]
        lab = re.search(r'<xf:label\b[^>]*>(.*?)</xf:label>', body, re.S)
        label = _label_text(lab.group(1)) if lab else ""
        if not label:
            d = re.search(r'\bdefault="([^"]*)"', attr)
            label = _label_text(d.group(1)) if d else ""
        opts = []
        for im in re.finditer(r'<xf:item\b.*?</xf:item>', body, re.S):
            iv = re.search(r'<xf:value\b[^>]*>(.*?)</xf:value>', im.group(0), re.S)
            il = re.search(r'<xf:label\b[^>]*>(.*?)</xf:label>', im.group(0), re.S)
            if iv:
                opts.append({"value": _label_text(iv.group(1)), "label": _label_text(il.group(1)) if il else ""})
        fields.append({"localname": localname, "path": ref, "label": label,
                       "objType": objtype, "options": opts})
    return fields


def _nrm(s: str) -> str:
    return re.sub(r"[\sㆍ·()]", "", s or "")


def _style_pos(attr: str) -> tuple[int | None, int | None]:
    top = re.search(r'top:\s*(\d+)', attr)
    left = re.search(r'left:\s*(\d+)', attr)
    return (int(top.group(1)) if top else None, int(left.group(1)) if left else None)


def parse_layout(xfm_text: str) -> list[dict]:
    body = xfm_text[xfm_text.find("</xf:model>"):]
    caps = []
    for m in re.finditer(r'<xf:label\b([^>]*)>(.*?)</xf:label>', body, re.S):
        attr = m.group(1)
        top, left = _style_pos(attr)
        if top is None:
            continue
        txt = _label_text(m.group(2))
        if not txt or txt.startswith("▶") or txt.startswith("//ns"):
            continue
        caps.append({"top": top, "left": left or 0, "text": txt})
    ctrls = []
    for m in re.finditer(r'<xf:(input|select1|select|textarea)\b(?P<attr>[^>]*)>(?P<b>.*?)</xf:\1>', body, re.S):
        attr, b = m.group("attr"), m.group("b")
        ref = (re.search(r'\bref="([^"]+)"', attr) or [None, ""])[1]
        if not ref:
            continue
        top, left = _style_pos(attr)
        opts = []
        for im in re.finditer(r'<xf:item\b.*?</xf:item>', b, re.S):
            iv = re.search(r'<xf:value\b[^>]*>(.*?)</xf:value>', im.group(0), re.S)
            il = re.search(r'<xf:label\b[^>]*>(.*?)</xf:label>', im.group(0), re.S)
            if iv:
                ov = _label_text(il.group(1)) if il else _label_text(iv.group(1))
                if ov and not ov.startswith("//"):
                    opts.append(ov)
        ctrls.append({"top": top if top is not None else 99999, "left": left or 0,
                      "ref": ref, "localname": ref.rstrip("/").split(":")[-1].split("/")[-1],
                      "objType": (re.search(r'ax:objType="([^"]*)"', attr) or [None, ""])[1],
                      "options": opts})
    tops = sorted(set([c["top"] for c in caps] + [c["top"] for c in ctrls if c["top"] < 99999]))
    merged = []
    for t in tops:
        if merged and t - merged[-1] <= 6:
            continue
        merged.append(t)

    def at(items, t):
        return [x for x in items if abs(x["top"] - t) <= 6]

    rows = []
    for t in merged:
        rc, rt = at(caps, t), at(ctrls, t)
        main = next((c["text"] for c in sorted(rc, key=lambda z: z["left"]) if c["left"] < 150), "")
        sub = next((c["text"] for c in sorted(rc, key=lambda z: z["left"]) if c["left"] >= 150), "")
        ctrl = rt[0] if rt else None
        rows.append({"top": t, "caption": main, "sub": sub,
                     "ref": ctrl["ref"] if ctrl else "", "localname": ctrl["localname"] if ctrl else "",
                     "objType": ctrl["objType"] if ctrl else "", "options": ctrl["options"] if ctrl else [],
                     "is_group": bool(main and sub)})
    return rows


def label_map(xfm_text: str) -> dict:
    fields = parse_xfm(xfm_text)
    m = {}
    for f in fields:
        m.setdefault(f["localname"], []).append(f)
    return m


HDR_FILL = PatternFill("solid", fgColor="1F4E79")
HDR_FONT = Font(bold=True, color="FFFFFF")
VAL_FILL = PatternFill("solid", fgColor="FFF9E6")


def _ordered_labels(xfm_text: str) -> list[tuple[str, str, list]]:
    out, group = [], ""
    for row in parse_layout(xfm_text):
        if not row["localname"]:
            group = row["caption"] or group
            continue
        if row["is_group"]:
            group = row["caption"]
            lab = f'{row["caption"]} - {row["sub"]}'
        elif row["sub"] and not row["caption"]:
            lab = f'{group} - {row["sub"]}' if group else row["sub"]
        else:
            lab = row["caption"] or row["localname"]; group = ""
        out.append((row["localname"], lab, row.get("options", [])))
    return out


def facts_to_workbook(facts: list[dict], xfm_text: str | None, form_code: str = "") -> openpyxl.Workbook:
    from openpyxl.utils import get_column_letter
    labels = _ordered_labels(xfm_text) if xfm_text else []
    li = 0
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "입력"
    ws.append(["순번", "항목", "값", "요소(참고)", "선택옵션"])
    for c in range(1, 6):
        cell = ws.cell(1, c); cell.fill = HDR_FILL; cell.font = HDR_FONT
    for i, f in enumerate(facts, 1):
        ln = f["localname"]
        label, opts = "", []
        if li < len(labels) and labels[li][0] == ln:
            label, opts = labels[li][1], labels[li][2]; li += 1
        else:
            j = next((k for k in range(li, len(labels)) if labels[k][0] == ln), None)
            if j is not None:
                label, opts = labels[j][1], labels[j][2]; li = j + 1
        ws.append([i, label, f["value"], ln, "; ".join(opts)])
        vc = ws.cell(i + 1, 3); vc.fill = VAL_FILL
        if opts:
            dv = DataValidation(type="list", formula1='"' + ",".join(v.replace('"', "'") for v in opts)[:250] + '"', allow_blank=True)
            ws.add_data_validation(dv); dv.add(vc)
    for c, w in enumerate([6, 32, 40, 26, 28], 1):
        ws.column_dimensions[get_column_letter(c)].width = w
    ws.freeze_panes = "A2"
    ms = wb.create_sheet("_meta")
    ms.append(["form_code", form_code]); ms.append(["fact_count", len(facts)])
    ms.append(["_주의", "‘순번’ 순서/개수를 바꾸지 마세요. build 시 원본 .ksd 스켈레톤의 같은 순번에 값만 치환됩니다."])
    return wb


def _xml_escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_ksd(original_ksd: bytes, values: list[str]) -> bytes:
    z = zipfile.ZipFile(io.BytesIO(original_ksd))
    cname = "contents.xml" if "contents.xml" in z.namelist() else z.namelist()[0]
    contents = z.read(cname).decode("utf-8")
    facts = extract_facts(contents)
    if len(values) != len(facts):
        raise ValueError(f"값 개수({len(values)}) ≠ 원본 fact 개수({len(facts)}). 순번/행을 바꾸지 마세요.")
    new = contents
    for f, v in sorted(zip(facts, values), key=lambda t: t[0]["start"], reverse=True):
        raw = contents[f["start"]:f["end"]]
        nv = "" if v is None else str(v)
        if nv.strip() == raw.strip():
            continue
        new = new[:f["start"]] + _xml_escape(nv) + new[f["end"]:]
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zo:
        for it in z.infolist():
            data = new.encode("utf-8") if it.filename == cname else z.read(it.filename)
            zo.writestr(it, data)
    return out.getvalue()


def xfm_to_form_workbook(xfm_text: str, form_code: str = "", form_name: str = "") -> openpyxl.Workbook:
    from openpyxl.utils import get_column_letter
    rows = parse_layout(xfm_text)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "입력"
    title = f"[{form_code}] {form_name}".strip() or "거래소 공시서식"
    ws.append([title]); ws.merge_cells("A1:D1")
    ws["A1"].font = Font(bold=True, size=13, color="1F4E79")
    ws["A1"].alignment = Alignment(vertical="center")
    ws.row_dimensions[1].height = 24
    ws.append(["항목", "값", "요소(참고)", "선택옵션"])
    for c in range(1, 5):
        cell = ws.cell(2, c); cell.fill = HDR_FILL; cell.font = HDR_FONT
    GROUP_FONT = Font(bold=True, color="1F4E79")
    SUB_FONT = Font(color="333333")
    GREY = Font(color="A0A0A0", size=9)
    r = 2
    n = len(rows)
    i = 0
    while i < n:
        row = rows[i]
        cap, sub, ln, opts = row["caption"], row["sub"], row["localname"], row["options"]
        if cap and not ln and not sub and form_name and _nrm(cap) == _nrm(form_name):
            i += 1; continue
        if cap and not ln and not sub and i + 1 < n and rows[i + 1]["localname"] and not rows[i + 1]["caption"] and not rows[i + 1]["sub"]:
            nxt = rows[i + 1]
            r += 1; ws.cell(r, 1, cap).font = SUB_FONT
            _val_cell(ws, r, nxt); i += 2; continue
        if row["is_group"]:
            r += 1; ws.cell(r, 1, cap).font = GROUP_FONT
            r += 1; ws.cell(r, 1, "   " + sub).font = SUB_FONT
            _val_cell(ws, r, row); i += 1; continue
        if sub and not cap:
            r += 1; ws.cell(r, 1, "   " + sub).font = SUB_FONT
            _val_cell(ws, r, row); i += 1; continue
        r += 1; ws.cell(r, 1, cap or ln).font = SUB_FONT
        if ln:
            _val_cell(ws, r, row)
        i += 1
    for c, w in enumerate([32, 42, 26, 30], 1):
        ws.column_dimensions[get_column_letter(c)].width = w
    ws.freeze_panes = "A3"
    ms = wb.create_sheet("_meta")
    ms.append(["form_code", form_code]); ms.append(["form_name", form_name]); ms.append(["field_rows", r - 2])
    ms.append(["_안내", "연노랑 ‘값’ 칸만 채우세요. 실제 거래소 서식 항목 순서와 동일합니다."])
    return wb


def _val_cell(ws, r, row):
    vc = ws.cell(r, 2); vc.fill = VAL_FILL
    ws.cell(r, 3, row["localname"]).font = Font(color="A0A0A0", size=9)
    if row.get("options"):
        ws.cell(r, 4, "; ".join(row["options"]))
        dv = DataValidation(type="list",
                            formula1='"' + ",".join(v.replace('"', "'") for v in row["options"])[:250] + '"',
                            allow_blank=True)
        ws.add_data_validation(dv); dv.add(vc)


NUMERIC_XT = ("sharesItemType", "monetaryItemType", "integerItemType",
              "decimalItemType", "perShareItemType", "percentItemType", "pureItemType")


def _instance_xbrl(xfm_text: str) -> str:
    m = re.search(r'<xf:instance\b[^>]*>\s*(<(\w+):xbrl\b.*?</\2:xbrl>)\s*</xf:instance>', xfm_text, re.S)
    if not m:
        raise ValueError(".xfm 에서 xf:instance(XBRL 스켈레톤)를 찾지 못했습니다.")
    return m.group(1)


def _xmltype_map(xfm_text: str) -> dict:
    out = {}
    for m in re.finditer(r'<ax:attrBind\b([^>]*)>', xfm_text):
        a = m.group(1)
        ns = (re.search(r'nodeset="([^"]+)"', a) or [None, ""])[1]
        xt = (re.search(r'xmltype="([^"]+)"', a) or [None, ""])[1]
        ln = ns.split(":")[-1].split("/")[-1]
        if ln and ln not in out:
            out[ln] = xt
    return out


def _option_value_map(xfm_text: str) -> dict:
    body = xfm_text[xfm_text.find("</xf:model>"):]
    out = {}
    for m in re.finditer(r'<xf:select1?\b(?P<a>[^>]*)>(?P<b>.*?)</xf:select1?>', body, re.S):
        ref = (re.search(r'\bref="([^"]+)"', m.group("a")) or [None, ""])[1]
        ln = ref.rstrip("/").split(":")[-1].split("/")[-1]
        if not ln:
            continue
        mp = out.setdefault(ln, {})
        for it in re.finditer(r'<xf:item\b.*?</xf:item>', m.group("b"), re.S):
            iv = re.search(r'<xf:value\b[^>]*>(.*?)</xf:value>', it.group(0), re.S)
            il = re.search(r'<xf:label\b[^>]*>(.*?)</xf:label>', it.group(0), re.S)
            if iv and il:
                lab, val = _label_text(il.group(1)), _label_text(iv.group(1))
                if lab and val and lab != val:
                    mp[lab] = val
    return out


def _ns_prefixes(inst: str) -> tuple[str, str, str]:
    root = re.search(r'<\w+:xbrl\b[^>]*>', inst)
    decls = dict(re.findall(r'xmlns:(\w+)="([^"]+)"', root.group(0))) if root else {}
    rev = {v: k for k, v in decls.items()}
    return (rev.get("http://www.xbrl.org/2003/instance", "ns4"),
            rev.get("http://www.xbrl.org/2003/linkbase", "ns2"),
            rev.get("http://www.w3.org/1999/xlink", "ns1"))


def _schema_url(xfm_text: str, code: str, ver: str) -> str:
    m = re.search(r'ax:url="(http://tms\.krx\.co\.kr[^"]+\.xsd)"', xfm_text)
    return m.group(1) if m else f"http://tms.krx.co.kr/taxonomy/xbrl/form/01/{code}/{ver}/{code}.xsd"


def build_unit_block(unit_xfm_text: str, rows: list[tuple[str, str]]) -> str:
    from lxml import etree
    from collections import defaultdict, deque
    try:
        inst = _instance_xbrl(unit_xfm_text)
    except Exception:
        return ""
    xtmap = _xmltype_map(unit_xfm_text)
    optmap = _option_value_map(unit_xfm_text)
    q = defaultdict(deque)
    for ln, v in rows:
        s = "" if v is None else str(v).strip()
        s = optmap.get(ln, {}).get(s, s)
        q[ln].append(s)
    root = etree.fromstring(inst.encode("utf-8"))
    form = next((el for el in root.iter()
                 if isinstance(el.tag, str) and etree.QName(el).localname.startswith("Form_L")), None)
    if form is None:
        return ""
    for el in form.iter():
        if el is form or not isinstance(el.tag, str):
            continue
        if [k for k in el if isinstance(k.tag, str)]:
            continue
        lname = etree.QName(el).localname
        if lname not in xtmap:
            continue
        val = q[lname].popleft() if q[lname] else ""
        el.set("contextRef", "ctx")
        xt = xtmap.get(lname, "")
        if any(xt == t or xt.endswith(t) for t in NUMERIC_XT):
            el.set("decimals", "0")
        el.text = val
    return etree.tostring(form, encoding="unicode")


def build_new_ksd(xfm_text: str, rows: list[tuple[str, str]], *, isur_cd: str, code: str,
                  ver: str, doc_date: str, xfm_path: str = "", cmt_path: str = "",
                  units: list[dict] | None = None) -> bytes:
    inst = _instance_xbrl(xfm_text)
    xtmap = _xmltype_map(xfm_text)
    optmap = _option_value_map(xfm_text)
    from collections import defaultdict, deque
    q = defaultdict(deque)
    supplied = 0
    for ln, v in rows:
        s = "" if v is None else str(v).strip()
        s = optmap.get(ln, {}).get(s, s)
        q[ln].append(s)
        if s:
            supplied += 1

    leaf_re = re.compile(r'<(ns\d+):([A-Za-z_][A-Za-z0-9_.-]*)(?=[\s>])((?:(?!/>)[^>])*)>(\s*)</\1:\2>')
    parts = []
    last = 0
    for m in leaf_re.finditer(inst):
        pfx, ln, attr, ws = m.group(1), m.group(2), m.group(3), m.group(4)
        parts.append(inst[last:m.start()])
        last = m.end()
        if ln not in xtmap:
            parts.append(m.group(0))
            continue
        val = q[ln].popleft() if q[ln] else ""
        a = attr
        if "contextRef" not in a:
            a += ' contextRef="ctx"'
        xt = xtmap.get(ln, "")
        if any(xt == t or xt.endswith(t) for t in NUMERIC_XT) and "decimals" not in a:
            a += ' decimals="0"'
        parts.append(f"<{pfx}:{ln}{a}>{_xml_escape(val)}</{pfx}:{ln}>")
    parts.append(inst[last:])
    filled = "".join(parts)
    build_new_ksd.unmatched = sorted({ln for ln, dq in q.items() if any(x for x in dq)})
    build_new_ksd.supplied = supplied

    unit_blocks = ""
    for u in (units or []):
        uxfm = u.get("xfm_text")
        urows = u.get("rows") or []
        if not uxfm:
            continue
        blk = build_unit_block(uxfm, urows)
        if blk:
            unit_blocks += "\t" + blk + "\n"

    ident = f"{isur_cd}_1_{code}_{ver}"
    xfm_path = xfm_path or f"C:\\Users\\Public\\KIND\\Templates\\{code}\\{code}({ver}).xfm"
    cmt_path = cmt_path or f"C:\\Users\\Public\\KIND\\Templates\\{code}\\{code}({ver}).txt"
    xi, xl, xk = _ns_prefixes(inst)
    tail = (
        f'\t<{xl}:xfmRef {xk}:type="simple" {xk}:href="{xfm_path}">{ident}</{xl}:xfmRef>\n'
        f'\t<{xl}:cmtRef {xk}:type="simple" {xk}:href="{cmt_path}">\n\t</{xl}:cmtRef>\n'
        f'\t<{xl}:schemaRef {xk}:type="simple" {xk}:href="{_schema_url(xfm_text, code, ver)}">\n\t</{xl}:schemaRef>\n'
        f'\t<{xi}:context id="ctx">\n\t\t<{xi}:entity>\n'
        f'\t\t\t<{xi}:identifier scheme="http://xbrl.krx.co.kr">{ident}</{xi}:identifier>\n'
        f'\t\t</{xi}:entity>\n\t\t<{xi}:period>\n\t\t\t<{xi}:instant>{doc_date}</{xi}:instant>\n'
        f'\t\t</{xi}:period>\n\t</{xi}:context>\n'
        f'\t<{xi}:unit id="KRW">\n\t\t<{xi}:measure>iso4217:KRW</{xi}:measure>\n\t</{xi}:unit>\n')
    filled = filled.replace(f"</{xi}:xbrl>", unit_blocks + tail + f"</{xi}:xbrl>")
    contents = '<?xml version="1.0" encoding="utf-8"?>\n' + filled

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("contents.xml", contents.encode("utf-8"))
    return out.getvalue()


def form_workbook_rows(wb) -> list[tuple[str, str]]:
    ws = wb["입력"] if "입력" in wb.sheetnames else wb.active
    hdr = None
    for ri in range(1, min(4, ws.max_row) + 1):
        cells = [c.value for c in ws[ri]]
        if "값" in cells and "요소(참고)" in cells:
            hdr = ri; vc = cells.index("값"); ec = cells.index("요소(참고)"); break
    if hdr is None:
        raise ValueError("입력 엑셀 형식 오류(‘값’/‘요소(참고)’ 열 필요).")
    rows = []
    for row in ws.iter_rows(min_row=hdr + 1, values_only=True):
        ln = row[ec] if ec < len(row) else None
        if not ln:
            continue
        v = row[vc] if vc < len(row) else None
        rows.append((str(ln), "" if v is None else str(v)))
    return rows


def workbook_values(wb) -> list[str]:
    ws = wb["입력"] if "입력" in wb.sheetnames else wb.active
    hdr_row, seq_c, val_c = None, None, None
    for ri in range(1, min(4, ws.max_row) + 1):
        cells = [c.value for c in ws[ri]]
        if "값" in cells:
            hdr_row = ri
            val_c = cells.index("값")
            seq_c = cells.index("순번") if "순번" in cells else None
            break
    if val_c is None:
        raise ValueError("‘값’ 열을 찾을 수 없습니다(엑셀 형식 확인).")
    vals = []
    for row in ws.iter_rows(min_row=hdr_row + 1, values_only=True):
        if seq_c is not None and row[seq_c] is None:
            continue
        v = row[val_c] if val_c < len(row) else None
        vals.append("" if v is None else str(v))
    return vals


def cmd_fields(a):
    fields = parse_xfm(Path(a.xfm).read_text(encoding="utf-8"))
    if a.json:
        print(json.dumps(fields, ensure_ascii=False, indent=1))
    else:
        for i, f in enumerate(fields, 1):
            o = f" [{len(f['options'])}옵션]" if f["options"] else ""
            print(f"  {i:2} {f['localname']:<34} {f['objType']:<6} {f['label']}{o}")
    print(f"\n총 {len(fields)}개 컨트롤")


def cmd_extract(a):
    ksd = Path(a.ksd).read_bytes()
    contents = read_contents(ksd)
    facts = extract_facts(contents)
    xfm = Path(a.xfm).read_text(encoding="utf-8") if a.xfm else None
    code = (re.search(r'<ns0:Form_(\d+)', contents) or [None, ""])[1]
    wb = facts_to_workbook(facts, xfm, code)
    wb.save(a.out)
    print(f"✓ {a.ksd} → {a.out}  (필드 {len(facts)}개, form {code})")


def cmd_build(a):
    wb = openpyxl.load_workbook(a.xlsx)
    vals = workbook_values(wb)
    out = build_ksd(Path(a.ksd).read_bytes(), vals)
    Path(a.out).write_bytes(out)
    print(f"✓ {a.xlsx} + {a.ksd}(스켈레톤) → {a.out}  (값 {len(vals)}개 치환)")


def cmd_form(a):
    xfm = Path(a.xfm).read_text(encoding="utf-8")
    wb = xfm_to_form_workbook(xfm, a.code or "", a.name or "")
    wb.save(a.out)
    print(f"✓ 빈 입력서식: {a.xfm} → {a.out}")


def cmd_newksd(a):
    import time
    xfm = Path(a.xfm).read_text(encoding="utf-8")
    wb = openpyxl.load_workbook(a.xlsx)
    rows = form_workbook_rows(wb)
    doc_date = a.date or time.strftime("%Y-%m-%d")
    ksd = build_new_ksd(xfm, rows, isur_cd=a.isur or "", code=a.code, ver=a.ver,
                        doc_date=doc_date)
    Path(a.out).write_bytes(ksd)
    print(f"✓ 신규 .ksd: {a.xlsx} → {a.out}  (필드 {len(rows)}개, 문서일자 {doc_date})")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="KIND .ksd(XBRL) ↔ 엑셀 코덱")
    sub = ap.add_subparsers(dest="cmd", required=True)
    pf = sub.add_parser("fields"); pf.add_argument("--xfm", required=True); pf.add_argument("--json", action="store_true"); pf.set_defaults(fn=cmd_fields)
    pe = sub.add_parser("extract"); pe.add_argument("--ksd", required=True); pe.add_argument("--xfm"); pe.add_argument("--out", required=True); pe.set_defaults(fn=cmd_extract)
    pb = sub.add_parser("build"); pb.add_argument("--xlsx", required=True); pb.add_argument("--ksd", required=True); pb.add_argument("--out", required=True); pb.set_defaults(fn=cmd_build)
    pm = sub.add_parser("form"); pm.add_argument("--xfm", required=True); pm.add_argument("--code"); pm.add_argument("--name"); pm.add_argument("--out", required=True); pm.set_defaults(fn=cmd_form)
    pn = sub.add_parser("newksd", help="입력엑셀+.xfm → 신규 .ksd 조립")
    pn.add_argument("--xlsx", required=True); pn.add_argument("--xfm", required=True)
    pn.add_argument("--code", required=True); pn.add_argument("--ver", required=True)
    pn.add_argument("--isur", help="거래소 발행사코드(예 0039P)"); pn.add_argument("--date", help="문서일자 YYYY-MM-DD(기본 오늘)")
    pn.add_argument("--out", required=True); pn.set_defaults(fn=cmd_newksd)
    a = ap.parse_args()
    return a.fn(a) or 0


if __name__ == "__main__":
    raise SystemExit(main())


_INPUT_RE = re.compile(r'<span[^>]*class="xforms_input"[^>]*>(?P<v>.*?)</span>', re.S | re.I)
_TAG_RE = re.compile(r"<[^>]+>")


def _plain(s: str) -> str:
    return " ".join(_TAG_RE.sub(" ", s or "").replace("&nbsp;", " ").split())


def extract_html_values(contents: str) -> list[dict]:
    out = []
    for m in _INPUT_RE.finditer(contents):
        val = _plain(m.group("v"))
        if not val:
            continue
        head = contents[:m.start()]
        tr = head.rfind("<tr")
        row_head = _plain(head[tr:]) if tr >= 0 else ""
        label = row_head[-40:].strip() if row_head else ""
        out.append({"label": label, "value": val})
    return out


DISCLAIMER = ("HTML 공시에서 뽑은 값입니다 — 어느 항목인지는 파일에 적혀 있지 "
              "않습니다. 값을 보고 왼쪽 서식 항목에 직접 옮겨 넣으세요. "
              "자동으로 연결하지 않았습니다(잘못 연결되면 알아채기 어렵습니다).")


def attach_html_values(ws, values: list[dict], start_col: int | None = None) -> int:
    from openpyxl.utils import get_column_letter
    if not values:
        return 0
    c0 = (start_col or (ws.max_column + 2))
    ws.cell(1, c0, "＊ 직접 연결 필요 — HTML 추출값")
    ws.cell(1, c0).font = Font(bold=True, color="B45309")
    ws.cell(2, c0, DISCLAIMER)
    ws.cell(2, c0).font = Font(size=9, color="8A5A00")
    ws.cell(2, c0).alignment = Alignment(wrap_text=True, vertical="top")
    ws.merge_cells(start_row=2, start_column=c0, end_row=2, end_column=c0 + 1)
    ws.row_dimensions[2].height = 46
    ws.cell(3, c0, "화면상 라벨"); ws.cell(3, c0 + 1, "값")
    for c in (c0, c0 + 1):
        ws.cell(3, c).fill = HDR_FILL
        ws.cell(3, c).font = HDR_FONT
    for i, v in enumerate(values, start=4):
        ws.cell(i, c0, v.get("label", ""))
        ws.cell(i, c0 + 1, v.get("value", ""))
    ws.column_dimensions[get_column_letter(c0)].width = 38
    ws.column_dimensions[get_column_letter(c0 + 1)].width = 22
    return len(values)

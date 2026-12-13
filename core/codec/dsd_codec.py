#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations

def _kd_home():
    from core.runtime import home as _h
    return _h()


import argparse
import datetime as _dt
import io
import re
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from . import dsd_splice
except ImportError:
    import dsd_splice

import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from openpyxl.utils.datetime import from_excel
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.comments import Comment

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "data" / "output"
TPL_DIR = ROOT / "data" / "templates"

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import dss_to_excel as dsse
except Exception:
    dsse = None
try:
    try:
        from core.codec import dsd_form
    except ImportError:
        import dsd_form
    from lxml import etree
except Exception:
    dsd_form = None
    etree = None
try:
    import opendart
except Exception:
    opendart = None

FIELD_RE = re.compile(r"<(TE|TU)\b([^>]*)>(.*?)</\1>", re.S)
ATTR_RE = lambda name: re.compile(r'\b' + name + r'="([^"]*)"')
ACODE_RE = ATTR_RE("ACODE")
AUNIT_RE = ATTR_RE("AUNIT")
AUV_RE = ATTR_RE("AUNITVALUE")


def extract_dsd_bytes(data: bytes) -> dict:
    contents = meta = None
    contents_name = meta_name = None
    resources: list[tuple[str, bytes]] = []
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for zinfo in zf.infolist():
            raw = zf.read(zinfo.filename)
            base = zinfo.filename.replace("\\", "/").split("/")[-1].lower()
            if base == "contents.xml" and contents is None:
                contents, contents_name = raw, zinfo.filename
            elif base == "meta.xml" and meta is None:
                meta, meta_name = raw, zinfo.filename
            elif base.startswith("contents") and base.endswith(".xml") and contents is None:
                contents, contents_name = raw, zinfo.filename
            else:
                resources.append((zinfo.filename, raw))
    if contents is None:
        raise ValueError("contents.xml 없음 (.dsd 형식 아님)")
    return {
        "contents": contents, "contents_name": contents_name or "contents.xml",
        "meta": meta, "meta_name": meta_name or "meta.xml",
        "resources": resources,
    }


def extract_dsd(path: Path) -> dict:
    return extract_dsd_bytes(Path(path).read_bytes())


class _RawZI(zipfile.ZipInfo):
    def _encodeFilenameFlags(self):
        try:
            return self.filename.encode("ascii"), self.flag_bits & ~0x800
        except UnicodeEncodeError:
            pass
        try:
            return self.filename.encode("cp437"), self.flag_bits & ~0x800
        except UnicodeEncodeError:
            return self.filename.encode("utf-8"), self.flag_bits | 0x800


def write_dsd_bytes(contents: bytes, info: dict) -> bytes:
    buf = io.BytesIO()

    def _put(zf, name, data):
        zi = _RawZI(name)
        zi.compress_type = zipfile.ZIP_DEFLATED
        zf.writestr(zi, data)

    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        _put(zf, info["contents_name"], contents)
        if info["meta"] is not None:
            _put(zf, info["meta_name"], info["meta"])
        for name, data in info["resources"]:
            _put(zf, name, data)
    return buf.getvalue()


def write_dsd(out: Path, contents: bytes, info: dict):
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(write_dsd_bytes(contents, info))


B64_CHUNK = 30000


def embed_original(ws, dsd_bytes: bytes, start_row: int = 10):
    import base64
    b64 = base64.b64encode(dsd_bytes).decode("ascii")
    ws.cell(start_row - 1, 1, "orig_b64")
    r = start_row
    for i in range(0, len(b64), B64_CHUNK):
        ws.cell(r, 2, b64[i:i + B64_CHUNK])
        r += 1


def load_embedded_original(ws, start_row: int = 10):
    import base64
    parts = []
    r = start_row
    while True:
        v = ws.cell(r, 2).value
        if not v:
            break
        parts.append(str(v))
        r += 1
    return base64.b64decode("".join(parts)) if parts else None


def decode_contents(raw: bytes) -> tuple[str, str]:
    enc = "utf-8"
    head = raw[:120].lower()
    if any(label in head for label in (b"euc-kr", b"cp949", b"ks_c_5601-1987")):
        enc = "cp949"
    return raw.decode(enc, "replace"), enc


def scan_fields(text: str) -> list[dict]:
    fields: list[dict] = []
    occ: dict[str, int] = {}
    for m in FIELD_RE.finditer(text):
        tag, attrs, inner = m.group(1), m.group(2), m.group(3)
        if tag == "TE":
            cm = ACODE_RE.search(attrs)
            code = cm.group(1) if cm else ""
        else:
            cm = AUNIT_RE.search(attrs)
            code = cm.group(1) if cm else ""
        if not code:
            continue
        occ[code] = occ.get(code, 0) + 1
        avm = AUV_RE.search(attrs)
        fields.append({
            "tag": tag, "code": code, "occ": occ[code],
            "value": unescape(inner.strip()),
            "aunitvalue": avm.group(1) if avm else None,
            "open_tag": text[m.start():m.start() + len(tag) + len(attrs) + 2],
            "inner_start": m.start(3), "inner_end": m.end(3),
            "attrs_start": m.start(2), "attrs_end": m.end(2),
        })
    return fields


def unescape(s: str) -> str:
    return (s.replace("&lt;", "<").replace("&gt;", ">")
            .replace("&quot;", '"').replace("&apos;", "'").replace("&amp;", "&"))


def escape(s: str) -> str:
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


TR_RE = re.compile(r'<TR\b[^>]*\bACOPY="Y"[^>]*>.*?</TR>', re.S)
TR_FIELD_RE = re.compile(r'<(?:TU|TE)\b[^>]*?(?:AUNIT|ACODE)="([^"]+)"')


def find_repeat_units(text: str) -> list[dict]:
    units = []
    for m in TR_RE.finditer(text):
        codes = tuple(TR_FIELD_RE.findall(m.group(0)))
        if codes:
            units.append({"start": m.start(), "end": m.end(), "codes": codes})
    return units


def group_repeat_units(units: list[dict]) -> list[dict]:
    groups: list[dict] = []
    for u in units:
        if groups and groups[-1]["sig"] == u["codes"]:
            groups[-1]["instances"].append(u)
        else:
            groups.append({"sig": u["codes"], "instances": [u]})
    return groups


def fill_tr_template(tr_text: str, recs: list[tuple]) -> str:
    tf = scan_fields(tr_text)
    out = tr_text
    for fi in range(len(tf) - 1, -1, -1):
        f = tf[fi]
        val, auv = ("", None)
        if fi < len(recs):
            _, val, auv = recs[fi]
        out = out[:f["inner_start"]] + escape(val or "") + out[f["inner_end"]:]
        if f["tag"] == "TU":
            seg = out[f["attrs_start"]:f["attrs_end"]]
            if auv:
                if AUV_RE.search(seg):
                    seg = AUV_RE.sub(f'AUNITVALUE="{escape(auv)}"', seg, count=1)
                else:
                    seg = AUNIT_RE.sub(
                        lambda m: m.group(0) + f' AUNITVALUE="{escape(auv)}"', seg, count=1)
            else:
                seg = re.sub(r'\s*AUNITVALUE="[^"]*"', '', seg)
            out = out[:f["attrs_start"]] + seg + out[f["attrs_end"]:]
    return out


def repeat_map(text: str, fields: list[dict]):
    units = find_repeat_units(text)
    groups = group_repeat_units(units)
    spans = []
    gmeta: dict[int, dict] = {}
    for gi, g in enumerate(groups, 1):
        last = g["instances"][-1]
        gmeta[gi] = {"sig": g["sig"],
                     "instances": [{"start": u["start"], "end": u["end"]} for u in g["instances"]],
                     "last_end": last["end"],
                     "template": text[last["start"]:last["end"]]}
        for ii, u in enumerate(g["instances"], 1):
            spans.append((u["start"], u["end"], f"{gi}.{ii}", gi))
    idx_label: dict[int, str] = {}
    idx_gid: dict[int, int] = {}
    for i, f in enumerate(fields):
        pos = f["inner_start"]
        for s, e, label, gid in spans:
            if s <= pos < e:
                idx_label[i] = label
                idx_gid[i] = gid
                break
    return idx_label, idx_gid, gmeta


HDR_FILL = PatternFill("solid", fgColor="2F5496")
SEC_FILL = PatternFill("solid", fgColor="D9E1F2")
REQ_FILL = PatternFill("solid", fgColor="FCE4D6")
IN_FILL = PatternFill("solid", fgColor="FFFDE7")
WHITE = Font(color="FFFFFF", bold=True)
BOLD = Font(bold=True)
THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
WRAP = Alignment(wrap_text=True, vertical="center")

COLUMNS = ["idx", "섹션", "항목", "종류", "필드코드", "occ", "반복ID", "입력유형",
           "필수", "현재값", "입력값", "AUNITVALUE현재", "AUNITVALUE입력"]
COL_W = [5, 18, 26, 8, 14, 5, 7, 16, 6, 26, 26, 13, 13]


def doc_code(text: str) -> str | None:
    m = re.search(r'<DOCUMENT-NAME[^>]*ACODE="([^"]+)"', text)
    return m.group(1) if m else None


def load_template_meta(code: str | None):
    if not code or dsse is None:
        return {}, {}
    cdir = TPL_DIR / code
    dssp = next(cdir.glob("*.dss"), None) if cdir.is_dir() else None
    if not dssp:
        return {}, {}
    dss = dsse.parse_dss(dssp)
    labels: dict[str, dict] = {}

    def merge(row):
        cur = labels.get(row["code"])
        if cur is None:
            labels[row["code"]] = {"label": row["label"], "section": row["section"]}
        else:
            if not cur["label"] and row["label"]:
                cur["label"] = row["label"]
            if not cur["section"] and row["section"]:
                cur["section"] = row["section"]

    SUF_PRI = {".dsl": 0, ".dst": 1, ".dsg": 2}

    def src_key(p: Path):
        return (0 if p.name.startswith(code) else 1,
                SUF_PRI.get(p.suffix.lower(), 9), p.name)

    sources = sorted(
        (p for p in cdir.iterdir() if p.suffix.lower() in SUF_PRI),
        key=src_key,
    )
    for src in sources:
        try:
            for row in dsse.parse_body(src):
                merge(row)
        except Exception:
            pass
    out: dict[str, dict] = {}
    for c, fdef in dss["fields"].items():
        lb = labels.get(c, {})
        out[c] = {"label": lb.get("label", ""), "section": lb.get("section", ""),
                  "kind": fdef.get("kind", ""), "list": fdef.get("list", ""),
                  "required": fdef.get("required", False), "cond": fdef.get("cond", False)}
    for c, lb in labels.items():
        out.setdefault(c, {"label": lb.get("label", ""), "section": lb.get("section", ""),
                           "kind": "", "list": "", "required": False, "cond": False})
    return out, dss["lists"]


def field_hint(code, fm, lists):
    lines = [f"{fm.get('label') or code}  [{code}]"]
    kind = fm.get("kind", "")
    if kind:
        lines.append(f"입력유형: {kind}")
    lines.append("● 필수 입력" if fm.get("required") else "○ 선택 입력")
    if fm.get("cond"):
        lines.append("· 조건부(해당 시에만)")
    if "날짜" in kind:
        lines.append("· 형식 예: 2024년 01월 01일")
    lname = fm.get("list", "")
    if lname and lname in (lists or {}):
        opts = " / ".join(k for k, e, c in lists[lname])
        lines.append(f"· 선택지: {opts}"[:255])
    return "\n".join(lines)


def cmd_extract(args):
    src = Path(args.input).resolve()
    info = extract_dsd(src)
    text, enc = decode_contents(info["contents"])
    fields = scan_fields(text)
    code = doc_code(text)
    meta, lists = load_template_meta(code)
    rep_label, rep_gid, _ = repeat_map(text, fields)

    wb = openpyxl.Workbook()

    list_ranges: dict[str, str] = {}
    if lists:
        wc = wb.active
        wc.title = "코드표"
        col = 1
        for name, rows in lists.items():
            cl = get_column_letter(col)
            wc.cell(1, col, name).font = WHITE
            wc.cell(1, col).fill = HDR_FILL
            wc.cell(1, col + 1, "코드").font = WHITE
            wc.cell(1, col + 1).fill = HDR_FILL
            for i2, (kor, eng, c2) in enumerate(rows, start=2):
                wc.cell(i2, col, kor)
                wc.cell(i2, col + 1, c2)
            list_ranges[name] = f"'코드표'!${cl}$2:${cl}${1 + len(rows)}"
            wc.column_dimensions[cl].width = 24
            col += 2
        ws = wb.create_sheet("입력", 0)
    else:
        ws = wb.active
        ws.title = "입력"

    ws.sheet_view.showGridLines = False
    for j, h in enumerate(COLUMNS, 1):
        c = ws.cell(1, j, h)
        c.font = WHITE
        c.fill = HDR_FILL
        c.border = BORDER
    ws.cell(1, ci_idx := COLUMNS.index("반복ID") + 1).comment = Comment(
        "반복ID = 그룹.인스턴스. 같은 그룹(예: 21.1, 21.2)은 한 묶음으로 반복 가능한 행.\n"
        "건을 추가하려면: 한 인스턴스의 행들(필드코드 묶음)을 그대로 복사해 표 맨 아래에\n"
        "붙이고, idx는 비우고 반복ID에 그룹번호(예: 21)만 남긴 뒤 입력값을 채우세요.\n"
        "필드 순서는 원본과 같아야 하며, 묶음 단위(그룹 필드 수의 배수)로 추가됩니다.",
        "dsd_codec")
    ws.freeze_panes = "A2"
    ci = {h: j for j, h in enumerate(COLUMNS, 1)}

    validations: dict[str, DataValidation] = {}
    r = 2
    last_section = None
    for i, f in enumerate(fields):
        fm = meta.get(f["code"], {})
        section = fm.get("section", "")
        if section and section != last_section:
            ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=len(COLUMNS))
            sc = ws.cell(r, 1, section)
            sc.font = BOLD
            sc.fill = SEC_FILL
            r += 1
            last_section = section

        kind = "값" if f["tag"] == "TE" else "목록/날짜"
        vals = {
            "idx": i, "섹션": section, "항목": fm.get("label", ""),
            "종류": kind, "필드코드": f["code"], "occ": f["occ"],
            "반복ID": rep_label.get(i, ""),
            "입력유형": fm.get("kind", ""),
            "필수": "필수" if fm.get("required") else "",
            "현재값": f["value"], "입력값": "",
            "AUNITVALUE현재": f["aunitvalue"] if f["aunitvalue"] is not None else "",
            "AUNITVALUE입력": "",
        }
        for h, j in ci.items():
            cell = ws.cell(r, j, vals[h])
            cell.border = cell.border = BORDER
            cell.alignment = WRAP
        ws.cell(r, ci["입력값"]).fill = IN_FILL
        if f["aunitvalue"] is not None:
            ws.cell(r, ci["AUNITVALUE입력"]).fill = IN_FILL
        if fm.get("required"):
            ws.cell(r, ci["필수"]).fill = REQ_FILL

        lname = fm.get("list", "")
        if lname and lname in list_ranges:
            dv = validations.get(lname)
            if dv is None:
                dv = DataValidation(type="list", formula1=list_ranges[lname], allow_blank=True)
                ws.add_data_validation(dv)
                validations[lname] = dv
            dv.add(ws.cell(r, ci["입력값"]))
        r += 1

    for j, w in enumerate(COL_W, 1):
        ws.column_dimensions[get_column_letter(j)].width = w

    wm = wb.create_sheet("_원본")
    wm.sheet_state = "hidden"
    wm["A1"], wm["B1"] = "source_dsd", str(src)
    wm["A2"], wm["B2"] = "contents_name", info["contents_name"]
    wm["A3"], wm["B3"] = "encoding", enc
    wm["A4"], wm["B4"] = "field_count", len(fields)
    wm["A5"], wm["B5"] = "doc_code", code or ""

    out = Path(args.output) if args.output else OUT_DIR / (src.stem + "_입력.xlsx")
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    enriched = "예" if meta else "아니오(템플릿 메타 없음 — 코드만 표시)"
    print(f">> 추출 완료: {src.name}  (코드 {code})")
    print(f"   필드(TE+TU): {len(fields)}개 (값 {sum(1 for f in fields if f['tag']=='TE')} / 목록·날짜 {sum(1 for f in fields if f['tag']=='TU')})")
    print(f"   라벨·드롭다운 보강: {enriched} / 드롭다운 {len(lists)}종")
    print(f"   엑셀: {out}")
    return 0


DATE_RE = re.compile(r"(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일")


def derive_aunitvalue(newval: str, lname: str, lists: dict):
    if lname and lname in (lists or {}):
        for kor, eng, code in lists[lname]:
            if (kor or "").strip() == newval.strip():
                return code
    m = DATE_RE.search(newval or "")
    if m:
        return f"{m.group(1)}{int(m.group(2)):02d}{int(m.group(3)):02d}"
    return None


def read_flat_edits(wb):
    if "입력" not in wb.sheetnames:
        raise ValueError("입력 시트가 없습니다. 원본 엑셀 서식을 확인하세요.")
    ws = wb["입력"]
    hdr = {ws.cell(1, j).value: j for j in range(1, ws.max_column + 1) if ws.cell(1, j).value}
    c_idx, c_val, c_auv = hdr.get("idx", 1), hdr.get("입력값"), hdr.get("AUNITVALUE입력")
    c_code, c_rep = hdr.get("필드코드"), hdr.get("반복ID")

    def cell_str(r, c):
        v = ws.cell(r, c).value if c else None
        return None if (v is None or str(v) == "") else str(v)

    edits, added, n_val, n_auv = [], {}, 0, 0
    for r in range(2, ws.max_row + 1):
        idx = ws.cell(r, c_idx).value
        nv, nauv = cell_str(r, c_val), cell_str(r, c_auv)
        if idx is not None and str(idx).strip().lstrip("-").isdigit():
            if nv is not None or nauv is not None:
                edits.append((int(idx), nv, nauv))
                n_val += nv is not None
                n_auv += nauv is not None
            continue
        code, rid = cell_str(r, c_code), cell_str(r, c_rep)
        if code and rid:
            try:
                gid = int(str(rid).split(".")[0])
            except ValueError:
                continue
            added.setdefault(gid, []).append((code, nv, nauv))
    return edits, added, n_val, n_auv


def read_form_edits(wb, text, fields, formula_wb=None):
    read_form_edits._no_cache_cells = []
    wmap = wb["_입력맵"]
    _, lists = load_template_meta(doc_code(text))
    edits, n_val, n_auv = [], 0, 0
    for r in range(2, wmap.max_row + 1):
        idx, sheet, addr, lname = (wmap.cell(r, 1).value, wmap.cell(r, 2).value,
                                   wmap.cell(r, 3).value, wmap.cell(r, 4).value)
        if idx is None or addr is None or sheet not in wb.sheetnames:
            continue
        if not re.fullmatch(r"[0-9]+", str(idx).strip()) or int(idx) >= len(fields):
            raise ValueError(f"입력맵 {r}행의 필드 번호가 원본 범위를 벗어났습니다.")
        idx = int(idx)
        cur_disp = dsd_form.clean_display(fields[idx]["value"] or "")
        v = wb[sheet][addr].value
        if v is None and formula_wb is not None:
            try:
                fv = formula_wb[sheet][addr].value
                if isinstance(fv, str) and fv.startswith("="):
                    read_form_edits._no_cache_cells.append(f"{sheet}!{addr}")
                    continue
            except Exception:
                pass
        newdisp = "" if v is None else str(v)
        if v is not None and DATE_RE.search(cur_disp):
            if isinstance(v, _dt.datetime | _dt.date):
                newdisp = f"{v.year}년 {v.month:02d}월 {v.day:02d}일"
            elif (isinstance(v, (int, float)) and not isinstance(v, bool)
                    and 20000 <= float(v) <= 80000 and float(v) == int(v)):
                d = from_excel(int(v))
                newdisp = f"{d.year}년 {d.month:02d}월 {d.day:02d}일"
        if newdisp == cur_disp:
            continue
        nv = dsd_form.encode_value(newdisp)
        nauv = None
        if fields[idx]["tag"] == "TU":
            nauv = derive_aunitvalue(newdisp, lname, lists)
        edits.append((idx, nv, nauv))
        n_val += 1
        n_auv += nauv is not None
    added: dict = {}
    if "_반복행" in wb.sheetnames:
        wrep = wb["_반복행"]
        for r in range(2, wrep.max_row + 1):
            rid = wrep.cell(r, 1).value
            code_ = str(wrep.cell(r, 2).value or "").strip()
            try:
                gid = int(str(rid).strip())
            except (TypeError, ValueError):
                continue
            if not code_:
                continue
            v = wrep.cell(r, 3).value
            auv = wrep.cell(r, 4).value
            nv = dsd_form.encode_value("" if v is None else str(v))
            nauv = None if auv in (None, "") else str(auv)
            added.setdefault(gid, []).append((code_, nv, nauv))
    return edits, added, n_val, n_auv


def _orig_dsd_info(wb):
    if "_원본" not in wb.sheetnames:
        raise ValueError("원본이 포함된 KINDart 엑셀 서식을 선택하세요.")
    wm = wb["_원본"]
    data = load_embedded_original(wm)
    if data is None:
        src = Path(wm["B1"].value or "")
        if not src.is_file():
            raise ValueError("원본 .dsd를 찾을 수 없습니다. 엑셀 서식을 다시 받으세요.")
        data = src.read_bytes()
    info = extract_dsd_bytes(data)
    if "_입력맵" not in wb.sheetnames and wm["A2"].value == "title" and b"<DOCUMENT" not in info["contents"]:
        raise ValueError("HTML 공시 추출용 엑셀입니다. 거래소 HTML은 해당 거래소 서식에서 작성하세요.")
    if b"<DOCUMENT" not in info["contents"] and re.search(rb"<html(?:\s|>)", info["contents"][:4096], re.I):
        raise ValueError("거래소 HTML 공시에서 추출한 엑셀은 DSD로 반영할 수 없습니다. "
                         "서식·사례 검색에서 해당 거래소 서식을 선택해 작성하세요.")
    info["_orig_bytes"] = data
    return info


def _restore_legacy_header(data: bytes) -> bytes:
    from core.codec import dsd_meta

    def field_values(xml):
        return [(f["code"], f["value"], f["aunitvalue"]) for f in scan_fields(xml)]

    info = extract_dsd_bytes(data)
    original = info["contents"].decode("utf-8-sig")
    normalized = dsd_meta.normalize_from_opendart(info["contents"])
    repaired = normalized.decode("utf-8")
    if field_values(original) != field_values(repaired):
        raise ValueError("구형 문서의 헤더를 복원하는 중 필드 값이 달라졌습니다.")
    images = [name.rsplit("/", 1)[-1] for name, _ in info["resources"]
              if name.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".bmp"))]
    out = io.BytesIO(dsd_splice.splice_contents(data, normalized))
    with zipfile.ZipFile(out, "a", zipfile.ZIP_DEFLATED) as archive:
        meta = dsd_meta.build_meta_xml(repaired, images)
        archive.writestr("meta.xml", meta.replace(b'size=""', f'size="{len(normalized)}"'.encode(), 1))
    result = out.getvalue()
    problems = dsd_meta.check_openable(result)
    if problems:
        raise ValueError("구형 문서 복원 후 편집기 열기 점검 실패 — " + " / ".join(problems[:3]))
    return result


def build_from_workbook(wb, formula_wb=None):
    info = _orig_dsd_info(wb)
    text, enc = decode_contents(info["contents"])
    fields = scan_fields(text)
    msgs = []
    wm = wb["_원본"]
    try:
        exp = int(wm["B4"].value) if wm["B4"].value else len(fields)
    except (TypeError, ValueError):
        exp = len(fields)
    if len(fields) != exp:
        msgs.append(f"⚠ 원본 필드수({len(fields)})가 추출 당시({exp})와 다름")

    body = None
    if "_입력맵" in wb.sheetnames:
        edits, added, n_val, n_auv = read_form_edits(wb, text, fields,
                                                     formula_wb=formula_wb)
        nf = getattr(read_form_edits, "_no_cache_cells", None)
        if nf:
            msgs.append(f"⚠ 수식인데 캐시 값 없음 {len(nf)}곳 (예: {', '.join(nf[:4])}) — "
                        "Excel에서 파일을 한 번 열어 저장한 뒤 다시 올리면 값이 반영됩니다.")
        mode = "서식형"
        body_no_cache = 0
        if formula_wb is not None:
            aux_names = {"작업안내", "코드표", "_입력맵", "_원본", "_반복행", "기재상의주의",
                         "유사사례", "첨부서류", "_백데이터"}
            for wsf in formula_wb.worksheets:
                if wsf.title in aux_names or wsf.title not in wb.sheetnames:
                    continue
                wsv = wb[wsf.title]
                for row in wsf.iter_rows():
                    for cf in row:
                        if (cf.data_type == "f"
                                and wsv.cell(cf.row, cf.column).value is None
                                and not str(cf.value).startswith("=IFERROR(TEXT(ROUND(")):
                            body_no_cache += 1
        if body_no_cache:
            msgs.append(f"⚠ 본문 수식 {body_no_cache}곳에 계산값(캐시)이 없어 본문 편집을 건너뜀"
                        " — Excel에서 파일을 열어 저장한 뒤 다시 올리면 반영됩니다.")
        if dsd_form is not None and not body_no_cache:
            try:
                try:
                    from core.codec import dsd_body_edit
                except ImportError:
                    import dsd_body_edit
                body = dsd_body_edit.compute_body_edits(wb, text, fields, info, enc,
                                                        formula_wb=formula_wb)
                pc = body["summary"].get("p_check") or {}
                if pc and not pc.get("ok", True):
                    msgs.append(f"⚠ 문단 구조 검증 불일치(렌더 {pc.get('render')} vs "
                                f"스캔 {pc.get('scan')}) — 문단 편집 비활성(표 편집만 반영)")
            except Exception as e:
                msgs.append(f"⚠ 본문 셀 편집 분석 실패 — 필드 입력만 반영: {e}")
        wmap = wb["_입력맵"]
        mapped = {wmap.cell(r, 2).value for r in range(2, wmap.max_row + 1)}
        sysset = mapped | {"작업안내", "코드표", "_입력맵", "_원본", "_반복행",
                           "기재상의주의", "유사사례", "첨부서류", "_백데이터"}
        if body is not None:
            sysset |= set(body["_ctx"].get("sheets", ()))
        ignored = [s.title for s in wb.worksheets
                   if s.title not in sysset and not s.title.startswith("_bd_")]
        if body_no_cache:
            ignored = []
        if ignored:
            msgs.append(f"무시된 사용자 시트 {len(ignored)}개(복원 안 함): {', '.join(ignored)}")
    else:
        edits, added, n_val, n_auv = read_flat_edits(wb)
        mode = "목록형"

    splices = []
    applied = 0
    seen = set()
    for idx, nv, nauv in edits:
        if not 0 <= idx < len(fields):
            raise ValueError(f"필드 번호 {idx}가 원본 범위를 벗어났습니다.")
        if idx in seen:
            raise ValueError(f"필드 번호 {idx}의 입력이 중복되었습니다. 한 번만 지정하세요.")
        seen.add(idx)
        f = fields[idx]
        if nv is not None:
            splices.append((f["inner_start"], f["inner_end"], escape(nv)))
        if nauv is not None and f["tag"] == "TU":
            seg = text[f["attrs_start"]:f["attrs_end"]]
            if AUV_RE.search(seg):
                new_seg = AUV_RE.sub(lambda m: f'AUNITVALUE="{escape(nauv)}"', seg, count=1)
            else:
                new_seg = AUNIT_RE.sub(
                    lambda m: m.group(0) + f' AUNITVALUE="{escape(nauv)}"', seg, count=1)
            splices.append((f["attrs_start"], f["attrs_end"], new_seg))
        applied += 1

    _, _, gmeta = repeat_map(text, fields)
    n_rows = 0
    for gid, rows in added.items():
        g = gmeta.get(gid)
        if not g:
            msgs.append(f"⚠ 반복ID {gid} 그룹 없음 — 추가행 {len(rows)}개 건너뜀")
            continue
        sig = g["sig"]
        if len(rows) % len(sig) != 0:
            msgs.append(f"⚠ 반복ID {gid}: 추가행 {len(rows)}개가 묶음({len(sig)})의 배수가 아님 — 건너뜀")
            continue
        clones = []
        for k in range(0, len(rows), len(sig)):
            rec = rows[k:k + len(sig)]
            if tuple(c for c, _, _ in rec) != sig:
                msgs.append(f"⚠ 반복ID {gid}: 필드 순서 불일치 — 건너뜀")
                clones = []
                break
            clones.append(fill_tr_template(g["template"], rec))
        if not clones:
            continue
        splices.append((g["last_end"], g["last_end"], "".join("\n" + c for c in clones)))
        n_rows += len(clones)

    def _apply(splice_list):
        sl = sorted(splice_list, key=lambda s: s[0], reverse=True)
        p = text
        for s, e, rep in sl:
            p = p[:s] + rep + p[e:]
        return p

    body_splices = []
    if body is not None and body["splices"]:
        body_splices, dropped = _drop_overlapping(splices, body["splices"])
        if dropped:
            msgs.append(f"⚠ 필드 입력과 겹치는 본문 편집 {dropped}건 제외")

    from core.codec import dsd_meta
    for start, end, replacement in splices + body_splices:
        try:
            replacement.encode("cp949")
        except UnicodeEncodeError:
            from core.codec.dsd_direct import editor_unencodable
            invalid = editor_unencodable(replacement)
            if any(replacement.count(ch) > text.count(ch, start, end) for ch in invalid):
                raise ValueError("DART 편집기가 읽지 못하는 문자가 추가되었습니다. 특수 기호를 확인하세요.") from None
    patched = _apply(splices + body_splices)
    if body_splices:
        from xml.dom import minidom
        try:
            minidom.parseString(patched.encode(enc))
        except Exception as e:
            msgs.append(f"⚠ 본문 편집 결과 XML 오류 — 본문 편집 제외하고 생성: {e}")
            body["summary"]["error"] = f"XML 오류로 본문 편집 미반영: {e}"
            body_splices = []
            patched = _apply(splices)

    ok = patched.count("<DOCUMENT") >= 1 and patched.count("</DOCUMENT>") >= 1
    patched_bytes = patched.encode(enc)
    orig = info.get("_orig_bytes")

    def _package(pb):
        if orig:
            return dsd_splice.splice_contents(orig, pb, contents_name=info["contents_name"])
        return write_dsd_bytes(pb, info)

    dsd_bytes = _package(patched_bytes)

    if body_splices and orig:
        try:
            from core.codec import dsd_body_edit
            from core.revision import dsd_revision
        except ImportError:
            import dsd_body_edit
            import dsd_revision
        ver_img = dsd_revision._verify_images_bytes(orig, dsd_bytes)
        ver_xsd = dsd_revision._xsd_check(info["contents"], patched_bytes)
        body["summary"]["verification"] = {"images_ok": ver_img, "xsd": ver_xsd}
        if not ver_img.get("ok") or ver_xsd.get("status") == "fail":
            msgs.append("⚠ 본문 편집 검증 실패 — 본문 편집 제외하고 재생성: "
                        f"images={ver_img.get('ok')} xsd={ver_xsd.get('status')}")
            body["summary"]["error"] = "검증 실패로 본문 편집 미반영"
            body_splices = []
            patched = _apply(splices)
            patched_bytes = patched.encode(enc)
            dsd_bytes = _package(patched_bytes)
        else:
            try:
                body["summary"]["roundtrip"] = dsd_body_edit.verify_roundtrip(
                    patched, wb, body)
            except Exception as e:
                msgs.append(f"⚠ 본문 편집 왕복 검증 중 오류(결과는 유지): {e}")

    if ok and (splices or body_splices):
        problem = dsd_meta.xml_problem(patched)
        if problem and not dsd_meta.xml_problem(text):
            raise ValueError(problem)
    if ok and info["meta"] is None and "<DOCUMENT-NAME" in text and "<FORMULA-VERSION" in text:
        dsd_bytes = _restore_legacy_header(dsd_bytes)
        msgs.append("구형 공시의 문서 헤더와 meta.xml을 복원했습니다.")

    guard = None
    if orig:
        try:
            from core.codec import dsd_guard
        except ImportError:
            import dsd_guard
        guard = dsd_guard.audit(orig, dsd_bytes)
        for w in guard.get("soft") or []:
            msgs.append(f"⚠ {w}")
        if not guard.get("ok"):
            msgs.append("✗ 변환 회귀 가드 실패 — 문서를 바꾸지 않았습니다: "
                        + " / ".join(guard.get("hard") or [])[:400])
            dsd_bytes = orig
            ok = False
            applied, n_val, n_auv, n_rows = 0, 0, 0, 0

    summary = {"mode": mode, "applied": applied, "n_val": n_val, "n_auv": n_auv,
               "n_rows": n_rows, "xml_ok": ok, "messages": msgs}
    if guard is not None:
        summary["guard"] = guard
    if body is not None:
        summary["body_edits"] = body["summary"]
    return dsd_bytes, summary


def _drop_overlapping(base_splices, body_splices):
    kept, dropped = [], 0
    for bs in body_splices:
        s2, e2, _ = bs
        conflict = False
        for s1, e1, _r in base_splices:
            if s2 == e2:
                if s1 < s2 < e1:
                    conflict = True
                    break
            elif max(s1, s2) < min(e1, e2):
                conflict = True
                break
        if conflict:
            dropped += 1
        else:
            kept.append(bs)
    return kept, dropped


BACKDATA_SHEET = "_백데이터"
BACKDATA_COLS = ("record_key", "field", "값", "dataset", "소스문서", "소스버전", "status", "manifest_id")


def write_backdata_sheet(wb, rows: list[dict]):
    if BACKDATA_SHEET in wb.sheetnames:
        del wb[BACKDATA_SHEET]
    ws = wb.create_sheet(BACKDATA_SHEET)
    ws.append(list(BACKDATA_COLS))
    for c in ws[1]:
        c.fill = HDR_FILL
        c.font = Font(color="FFFFFF", bold=True)
    widths = (26, 22, 18, 16, 34, 12, 10, 30)
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for r in rows:
        ws.append([r.get(k, "") for k in BACKDATA_COLS])
    ws.freeze_panes = "A2"
    return ws


def read_backdata_sheet(wb) -> list[dict]:
    if BACKDATA_SHEET not in wb.sheetnames:
        return []
    ws = wb[BACKDATA_SHEET]
    hdr = [str(c.value or "") for c in ws[1]]
    out = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        rec = {hdr[i]: ("" if v is None else str(v)) for i, v in enumerate(row) if i < len(hdr)}
        if rec.get("record_key"):
            out.append(rec)
    return out


def excel_base_sha(wb) -> str:
    import hashlib as _hl
    try:
        wm = wb["_원본"]
    except KeyError:
        return ""
    v = wm["B6"].value if str(wm["A6"].value or "") == "base_sha256" else None
    if v:
        return str(v).strip().lower()
    data = load_embedded_original(wm)
    return _hl.sha256(data).hexdigest() if data else ""


def rebase_edits(xlsx_bytes: bytes, current_dsd: bytes) -> tuple[list[dict], list[str]]:
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes), data_only=True)
    wbf = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
    info = _orig_dsd_info(wb)
    text, enc = decode_contents(info["contents"])
    fields = scan_fields(text)
    edits, added, _n1, _n2 = read_form_edits(wb, text, fields, formula_wb=wbf)
    try:
        from core.codec import dsd_form as _df
    except ImportError:
        import dsd_form as _df
    changes, skipped = [], []
    for idx, nv, nauv in edits:
        f = fields[idx]
        ch = {"kind": "field", "code": f["code"], "occ": f["occ"],
              "value": _df.clean_display(unescape(nv)),
              "expect": _df.clean_display(f["value"] or "")}
        if nauv is not None:
            ch["aunitvalue"] = nauv
        changes.append(ch)
    _, _, gmeta = repeat_map(text, fields)
    for gid, rows in (added or {}).items():
        g = gmeta.get(gid)
        if not g or len(rows) % len(g["sig"]) != 0:
            skipped.append(f"반복ID {gid} 추가행 건너뜀(묶음 불일치)")
            continue
        recs = []
        for k in range(0, len(rows), len(g["sig"])):
            chunk = rows[k:k + len(g["sig"])]
            recs.append({c: _df.clean_display(unescape(v or "")) for c, v, _a in chunk})
        changes.append({"kind": "repeat", "group": gid, "rows": recs})
    try:
        try:
            from core.codec import dsd_body_edit
        except ImportError:
            import dsd_body_edit
        body = dsd_body_edit.compute_body_edits(wb, text, fields, info, enc, formula_wb=wbf)
        nb = len(body.get("splices") or [])
        if nb:
            skipped.append(f"본문 편집 {nb}건은 문서가 바뀐 뒤라 재적용하지 않음 — "
                           "엑셀을 다시 받아 편집하세요")
    except Exception:
        pass
    return changes, skipped


def build_bytes(xlsx_bytes: bytes):
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes), data_only=True)
    wbf = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
    return build_from_workbook(wb, formula_wb=wbf)


def cmd_build(args):
    xlsx = Path(args.input).resolve()
    wb = openpyxl.load_workbook(xlsx)
    dsd_bytes, s = build_from_workbook(wb)
    for m in s["messages"]:
        print(f"   {m}")
    out = Path(args.output) if args.output else OUT_DIR / (xlsx.stem.replace("_입력", "").replace("_서식", "") + "_생성.dsd")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(dsd_bytes)
    rep_msg = f" / 반복행 추가 {s['n_rows']}" if s["n_rows"] else ""
    print(f">> 생성 완료 [{s['mode']}] (편집 {s['applied']}건: 값 {s['n_val']} / AUNITVALUE {s['n_auv']}{rep_msg})")
    b = s.get("body_edits")
    if b:
        print(f"   본문 편집: 셀수정 {b['applied_cells']}"
              f" / 문단수정 {b.get('applied_paragraphs', 0)}"
              f" / 행삽입 {b['inserted_rows']}"
              f" / 행삭제 {b['deleted_rows']} / 건너뜀 {b.get('n_skipped', 0)}"
              + (f" / 오류: {b['error']}" if b.get("error") else ""))
        pc = b.get("p_check") or {}
        if pc and not pc.get("ok"):
            print(f"   ⚠ 문단 구조 검증 불일치(렌더 {pc.get('render')} vs 스캔 {pc.get('scan')})"
                  " — 문단 편집 비활성(표 편집만 반영)")
        for e in b.get("skipped", [])[:10]:
            loc = f"{e.get('sheet')}!r{e.get('row')}" + (f"c{e['col']}" if e.get("col") else "")
            print(f"     - 건너뜀 {loc}: {e.get('reason')}")
        rt = b.get("roundtrip")
        if rt is not None:
            rt_msg = "일치" if rt.get("ok") else f"불일치 {rt.get('n_mismatch')}건"
            print(f"   왕복 대조: {rt_msg}")
    print(f"   XML 구조 점검: {'OK' if s['xml_ok'] else '의심 — 확인필요'}")
    print(f"   .dsd: {out}")
    return 0


def write_codetable(wb, lists):
    list_ranges = {}
    if not lists:
        return list_ranges
    wc = wb.create_sheet("코드표")
    col = 1
    for name, rows in lists.items():
        cl = get_column_letter(col)
        wc.cell(1, col, name).font = WHITE
        wc.cell(1, col).fill = HDR_FILL
        wc.cell(1, col + 1, "코드").font = WHITE
        wc.cell(1, col + 1).fill = HDR_FILL
        for i2, (kor, eng, c2) in enumerate(rows, start=2):
            wc.cell(i2, col, kor)
            wc.cell(i2, col + 1, c2)
        list_ranges[name] = f"'코드표'!${cl}$2:${cl}${1 + len(rows)}"
        wc.column_dimensions[cl].width = 24
        col += 2
    return list_ranges


TAB_BLUE = "1F4E79"
TAB_GRAY = "808080"
TAB_GREEN = "375623"


def build_guide_sheet(ws, docname, code, section_tabs, split, similar=None):
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 3
    ws.column_dimensions["B"].width = 104
    lines = [
        ("📄 작업 안내 — DART 전자공시 서식 입력", "title"),
        (f"문서: {docname}   (서식코드 {code}, 탭 분리={split})", "sub"),
        ("", ""),
        ("■ 입력 방법", "h"),
        ("· 파란색 탭 = 문서 섹션(모두 편집 대상). 노란 칸은 입력필드, 연한 주황칸 = 필수 항목.", "t"),
        ("· 노란 칸이 없는 파란 탭도 표 셀 값·문단 텍스트를 고치면 복원 시 그대로 반영됩니다.", "t"),
        ("· 목록 칸은 드롭다운에서 선택. 날짜·목록의 내부코드는 자동 처리되니 보이는 값만 넣으면 됩니다.", "t"),
        ("· 입력 칸에 마우스를 올리면 항목·입력유형·선택지 등 주의사항 메모가 뜹니다.", "t"),
        ("", ""),
        ("■ 우측 작업영역 — 원단위 미러 (자동 연결)", "h"),
        ("· 수치가 있는 표는 오른쪽 작업영역에 같은 표가 '원단위'로 복제되어 있습니다([작업·원단위] 표시).", "t"),
        ("· 원단위 미러의 숫자를 고치면 왼쪽 문서 표가 표시단위(천원 등)로 자동 반올림 반영됩니다", "t"),
        ("  (왼쪽 수치 셀 = ROUND 수식). 단수차 ±1은 재대사에서 무시됩니다.", "t"),
        ("· 미러 값에 =INDEX/MATCH 로 _bd_* 시트(백데이터 실데이터)를 연결해도 됩니다.", "t"),
        ("· ⚠ 수식 연결 후에는 반드시 Excel에서 저장한 뒤 업로드하세요(계산값이 저장돼야 반영).", "t"),
        ("· 작업영역(경계선 오른쪽 전체)은 .dsd 에 저장되지 않습니다 — 자유 계산 가능.", "t"),
        ("", ""),
        ("■ _백데이터 · _bd_*_data/_key 시트 (있는 경우)", "h"),
        ("· _백데이터: 이 문서가 참조하는 항목 목록(값·출처·버전). 재업로드 시 정본과 자동 대조되어", "t"),
        ("  달라진 행은 drift 로 표시됩니다.", "t"),
        ("· _bd_<dataset>_data: 사람이 읽고 고치는 원본 표(재무는 계정×기간 피벗).", "t"),
        ("· _bd_<dataset>_key: 키 대장 — value 열이 data 시트를 수식 참조(수정 자동 반영).", "t"),
        ("· 작업영역 연결 예: =INDEX(_bd_fs_amounts_key!D:D, MATCH(\"키|amount\", _bd_fs_amounts_key!A:A, 0))", "t"),
        ("· 키는 자유 문자열 — XBRL 요소명 없는 항목은 커스텀 키(notes.… 등) 사용 가능.", "t"),
        ("", ""),
        ("■ 편집 지원 범위", "h"),
        ("· 지원: 표 셀 값 수정 · 빈 셀 채움 · 표 행 추가/삭제 · 문단 텍스트 수정 · 입력필드(색칠 셀) 입력", "t"),
        ("· 미지원: 표에 열 추가(그 칸 값은 손실됨) · 문단 추가/삭제 · 셀 병합 구조 변경 · 시트 추가", "t"),
        ("· 미지원 항목은 변환 후 DART 편집기에서 직접 입력하세요. 변환 결과에 반영/미반영 사유가 표시됩니다.", "t"),
        ("", ""),
        ("■ 내 작업 시트 추가", "h"),
        ("· 파란 탭 외에 메모·계산용 시트를 자유롭게 추가해도 됩니다 — 복원 시 무시됩니다.", "t"),
        ("· 단, 파란색 섹션 탭의 '이름'은 바꾸지 마세요(시트 이름으로 입력칸을 추적함).", "t"),
        ("", ""),
        ("■ 다시 .dsd 로 만들기", "h"),
        ("· KINDart 웹앱에서: 작업 중인 문서면 Workspace 의 '수정본 재업로드'에 이 엑셀을 올리면", "t"),
        ("  .dsd 커밋 + 백데이터 재대사까지 한 번에 됩니다. 단순 변환은 '새 작업 · 변환'의 엑셀→DSD.", "t"),
        ("· 편집한 값만 원본 .dsd 에 반영되고, 안 건드린 부분은 바이트 그대로 보존됩니다.", "t"),
        ("· 생성된 .dsd 를 더블클릭하면 DART 편집기에서 열립니다.", "t"),
        ("", ""),
        ("■ 탭 색 안내", "h"),
        ("· 파랑 = 문서 섹션(편집 반영)  · 초록 = 이 안내  · 회색 = 참조용(코드표·기재상의주의)  · 무색 = 사용자 추가(복원 시 무시)", "t"),
        ("", ""),
        (f"■ 섹션 탭 ({len(section_tabs)}개)", "h"),
    ]
    lines += [(f"   - {t}", "t") for t in section_tabs]
    sty = {
        "title": Font(bold=True, size=14, color="1F3864"),
        "sub": Font(size=11, color="595959"),
        "h": Font(bold=True, size=11, color="1F4E79"),
        "code": Font(name="Consolas", color="C00000"),
        "t": Font(size=10),
    }
    if similar:
        lines.append(("", ""))
        lines.append(("■ 최근 유사 공시", "h"))
        lines.append(("· 같은 서식의 최근 공시(전체·동종회사)를 '유사사례' 시트에 링크와 함께 정리했습니다.", "t"))
    for r, (text, kind) in enumerate(lines, 1):
        c = ws.cell(r, 2, text)
        c.font = sty.get(kind, sty["t"])
        c.alignment = Alignment(wrap_text=True, vertical="center", horizontal="left")
    ws.cell(1, 2).fill = PatternFill("solid", fgColor="DEEAF6")
    if similar:
        link = ws.cell(len(lines) + 1, 2, '=HYPERLINK("#\'유사사례\'!A1","▶ 유사사례 시트 열기")')
        link.font = Font(size=10, color="0563C1", underline="single")


def write_attachments_sheet(wb, attachments, doc_name):
    if not attachments:
        return False
    ws = wb.create_sheet("첨부서류")
    ws.sheet_view.showGridLines = False
    ws.sheet_properties.tabColor = "FCE4D6"
    for col, w in zip("ABC", [13, 46, 9]):
        ws.column_dimensions[col].width = w
    ws.cell(1, 1, f"📎 제출 첨부서류 — {doc_name}").font = Font(bold=True, size=13, color="1F3864")
    ws.cell(2, 1, "필수 = 반드시 첨부 · 해당시 필수 = 해당하는 경우 첨부").font = Font(size=10, color="777777")
    for j, h in enumerate(["구분", "서식/문서명", "코드"], 1):
        c = ws.cell(4, j, h)
        c.font = WHITE
        c.fill = HDR_FILL
    order = {"필수": 0, "해당시 필수": 1}
    r = 5
    for a in sorted(attachments, key=lambda x: (order.get(x.get("type", ""), 2), x.get("code", ""))):
        ws.cell(r, 1, a.get("type", ""))
        ws.cell(r, 2, a.get("name", "") or a.get("code", ""))
        ws.cell(r, 3, a.get("code", ""))
        if a.get("type") == "필수":
            ws.cell(r, 1).fill = REQ_FILL
        r += 1
    return True


def write_similar_sheet(wb, similar, doc_name):
    if not similar:
        return False
    ws = wb.create_sheet("유사사례")
    ws.sheet_view.showGridLines = False
    ws.sheet_properties.tabColor = "C6E0B4"
    for col, w in zip("ABCDE", [16, 12, 22, 44, 8]):
        ws.column_dimensions[col].width = w
    hdr_fill = PatternFill("solid", fgColor="2F5496")
    white = Font(color="FFFFFF", bold=True)
    sec = Font(bold=True, size=11, color="1F4E79")
    lfont = Font(size=10, color="0563C1", underline="single")
    thin = Side(style="thin", color="BFBFBF")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    t = ws.cell(1, 1, f"📄 최근 유사 공시 — {doc_name}")
    t.font = Font(bold=True, size=13, color="1F3864")
    r = 3

    def table_header():
        nonlocal r
        for j, h in enumerate(["구분", "일자", "회사", "보고서명", "DART"], 1):
            c = ws.cell(r, j, h)
            c.font = white
            c.fill = hdr_fill
            c.border = border
        r += 1

    def row(gubun, it):
        nonlocal r
        vals = [gubun, it.get("date", ""), it.get("company", ""), it.get("reportNm", "")]
        for j, v in enumerate(vals, 1):
            c = ws.cell(r, j, v)
            c.border = border
            c.alignment = Alignment(wrap_text=True, vertical="center")
        lk = ws.cell(r, 5, f'=HYPERLINK("{it.get("url","")}","열기")')
        lk.font = lfont
        lk.border = border
        r += 1

    if not similar.get("has_key"):
        n = ws.cell(r, 1, "OpenDART 키 미설정 — ⚙설정에서 키를 넣으면 실시간 사례가 표시됩니다. 지금은 검색 링크로 안내:")
        n.font = Font(size=10, color="808080")
        r += 1
        s = ws.cell(r, 1, f'=HYPERLINK("{similar.get("search_url","")}","🔎 DART 통합검색에서 이 서식 보기")')
        s.font = lfont
        r += 2

    a = ws.cell(r, 1, f"[A] 같은 서식 최근 {len(similar.get('all', []))}건 (전체 회사)")
    a.font = sec
    r += 1
    table_header()
    if similar.get("all"):
        for it in similar["all"]:
            row("전체", it)
    else:
        ws.cell(r, 1, "(실시간 결과 없음)").font = Font(size=10, color="808080")
        r += 1
    r += 1

    peers = similar.get("peers") or []
    if peers:
        pw = similar.get("peer_window") or {}
        xm = pw.get("x_months", 0)
        b = ws.cell(r, 1, f"[B] 최근 1년 내 상장 동종회사 · 상장 후 {xm}개월 내 같은 서식 "
                          f"(자사 상장 {pw.get('our_listing','')} 기준 경과 {pw.get('elapsed_days','')}일)")
        b.font = sec
        r += 1
        table_header()
        any_hit = False
        for p in peers:
            for it in (p.get("items") or []):
                row(p["company"], it)
                any_hit = True
        if not any_hit:
            ws.cell(r, 1, "(동종 회사의 최근 동일 서식 공시 없음)").font = Font(size=10, color="808080")
            r += 1
    ws.freeze_panes = "A3"
    return True


def _parse_contents(raw: bytes):
    try:
        return etree.fromstring(raw)
    except Exception:
        pass
    text, _enc = decode_contents(raw)
    has_table = "<table" in text.lower()

    def _tables(node) -> int:
        n = 0
        for e in node.iter():
            t = getattr(e, "tag", "")
            if isinstance(t, str) and t.rsplit("}", 1)[-1].rsplit(":", 1)[-1].lower() == "table":
                n += 1
        return n

    best = None
    try:
        cand = etree.fromstring(text.encode("utf-8"), etree.HTMLParser())
        if cand is not None and (not has_table or _tables(cand)):
            best = cand
    except Exception:
        pass
    if best is None:
        from core.viewer.renderer import HTMLToETBuilder
        b = HTMLToETBuilder()
        b.feed(text)
        best = b.root
    return best


def _match_krx_template(title: str):
    try:
        from core.forms import store as fstore
    except Exception:
        return None, "", ""
    parts = [p.strip() for p in (title or "").split("/") if p.strip()]
    name = parts[1] if len(parts) > 1 else (parts[0] if parts else "")
    if not name:
        return None, "", ""
    try:
        hits = fstore.find_krx_by_name(name)
    except Exception:
        return None, "", ""
    import os
    home = _kd_home()
    idx = {}
    try:
        idx = fstore.krx_index() or {}
    except Exception:
        pass
    for h in (hits or [])[:2]:
        code = str(h.get("code") or "")
        if not code:
            continue
        d = home / "forms" / "krx" / code
        cands = sorted(d.glob("*.xfm"), reverse=True) if d.is_dir() else []
        if not cands:
            continue
        try:
            xfm = cands[0].read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        label = str((idx.get(code) or {}).get("name") or h.get("name") or name)
        return xfm, code, label
    return None, "", ""


def _html_disclosure_workbook(wb, dsd_bytes: bytes, src_name: str, text: str, root):
    from core.codec import ksd_codec as kc
    m = re.search(r"<title[^>]*>(.*?)</title>", text, re.S | re.I)
    title = " ".join((m.group(1) if m else "").split())
    values = kc.extract_html_values(text)
    xfm, code, form_name = _match_krx_template(title)

    if xfm:
        wb = kc.xfm_to_form_workbook(xfm, code, form_name)
        attached = kc.attach_html_values(wb["입력"], values)
        kind, note = "html+서식", (f"거래소 서식 {code} 골격으로 만들고, HTML 에서 뽑은 "
                                   f"값 {attached}개를 오른쪽 작업영역에 두었습니다 — "
                                   "항목 연결은 직접 하세요.")
    else:
        wb = openpyxl.Workbook()
        wb.remove(wb.active)
        made = _dump_html_tables(wb, root)
        if not made:
            raise ValueError("표를 찾지 못했습니다.")
        first = wb[wb.sheetnames[0]]
        kc.attach_html_values(first, values)
        kind = "html"
        note = ("맞는 거래소 서식을 찾지 못해 표만 옮겼습니다. 오른쪽에 추출값을 "
                "따로 두었습니다 — 항목 연결은 직접 하세요.")
    note += " HTML 공시 추출용이며 DSD로 다시 반영할 수 없습니다."
    wo = wb.create_sheet("_원본")
    wo.sheet_state = "hidden"
    wo.cell(1, 1, "src"); wo.cell(1, 2, src_name)
    wo.cell(2, 1, "title"); wo.cell(2, 2, title)
    embed_original(wo, dsd_bytes)
    return wb, {"src": src_name, "kind": kind, "title": title, "form_code": code,
                "values": len(values), "fields": 0, "note": note}


def _dump_html_tables(wb, root) -> int:
    def _tag(el):
        t = getattr(el, "tag", "")
        if not isinstance(t, str):
            return ""
        if "}" in t:
            t = t.rsplit("}", 1)[-1]
        return t.rsplit(":", 1)[-1].lower()

    def _text(el):
        return " ".join("".join(el.itertext()).split())

    def _num(el, name):
        for k in (name, name.upper(), name.capitalize()):
            v = el.get(k)
            if v:
                try:
                    return max(1, int(str(v).strip()))
                except Exception:
                    return 1
        return 1

    tables = [e for e in root.iter() if _tag(e) == "table"]
    if not tables:
        return 0
    made = 0
    for i, tbl in enumerate(tables, 1):
        rows = [r for r in tbl.iter() if _tag(r) == "tr"]
        if not rows:
            continue
        ws = wb.create_sheet(f"표{i}" if len(tables) > 1 else "본문")
        taken: set = set()
        for ri, tr in enumerate(rows, 1):
            ci = 1
            for cell in [c for c in tr if _tag(c) in ("td", "th")]:
                while (ri, ci) in taken:
                    ci += 1
                rs, cs = _num(cell, "rowspan"), _num(cell, "colspan")
                ws.cell(row=ri, column=ci, value=_text(cell))
                for dr in range(rs):
                    for dc in range(cs):
                        taken.add((ri + dr, ci + dc))
                if rs > 1 or cs > 1:
                    try:
                        ws.merge_cells(start_row=ri, start_column=ci,
                                       end_row=ri + rs - 1, end_column=ci + cs - 1)
                    except Exception:
                        pass
                ci += cs
        for col in ws.columns:
            try:
                w = max((len(str(c.value or "")) for c in col), default=8)
                ws.column_dimensions[col[0].column_letter].width = min(60, max(10, w + 2))
            except Exception:
                pass
        made += 1
    return made


PH_NUM_FILL = PatternFill("solid", fgColor="FFF2CC")
PH_TEXT_FILL = PatternFill("solid", fgColor="FCE4D6")
_PH_RE = re.compile(r"\[\[(\*{3,}|O{3,}|o{3,}|ㅇ{3,})\]\]")


def _fill_placeholder_cells(wb) -> int:
    n = 0
    for ws in wb.worksheets:
        if ws.title.startswith("_"):
            continue
        for row in ws.iter_rows():
            for c in row:
                v = c.value
                if not isinstance(v, str) or "[[" not in v:
                    continue
                m = _PH_RE.search(v)
                if not m:
                    continue
                c.fill = PH_NUM_FILL if m.group(1).startswith("*") else PH_TEXT_FILL
                n += 1
    return n


def make_form_workbook(dsd_bytes: bytes, src_name: str, split: str = "part", attachments=None):
    if dsd_form is None or etree is None:
        raise SystemExit("dsd_form/lxml 을 불러오지 못함 (lxml 설치 필요)")
    from openpyxl.comments import Comment
    info = extract_dsd_bytes(dsd_bytes)
    text, enc = decode_contents(info["contents"])
    fields = scan_fields(text)
    code = doc_code(text)
    meta, lists = load_template_meta(code)
    root = _parse_contents(info["contents"])

    if not fields and "<table" in text.lower() and "<DOCUMENT" not in text:
        return _html_disclosure_workbook(wb=None, dsd_bytes=dsd_bytes,
                                         src_name=src_name, text=text, root=root)

    wb = openpyxl.Workbook()
    default_sheet = wb.active
    wmap = wb.create_sheet("_입력맵")
    wmap.sheet_state = "hidden"

    note_anchors = dsd_form.write_notes_sheet(wb, root)
    collector: dict = {}
    rend = dsd_form.FormRenderer(wb, wmap, fields, lists, meta, note_anchors,
                                 collector=collector)
    n_map, n_tabs = rend.render(root, split=split)
    _fill_placeholder_cells(wb)
    try:
        field_coords = set()
        from openpyxl.utils.cell import coordinate_to_tuple as _c2t
        for _fi, _sh, _addr, _l in rend.map_rows:
            _r, _c = _c2t(_addr)
            field_coords.add((_sh, _r, _c))
        mirror_sum = dsd_form.add_unit_mirrors(wb, collector, field_coords)
    except Exception:
        mirror_sum = {"tables": 0, "cells": 0}

    _, _, gmeta0 = repeat_map(text, fields)
    if gmeta0:
        wrep = wb.create_sheet("_반복행")
        wrep.append(["반복ID", "필드코드", "입력값", "AUNITVALUE입력", "항목(참고)"])
        wrep["A1"].comment = Comment(
            "행 추가 방법: 아래 안내 묶음과 같은 필드코드 순서로 행을 덧붙이고,\n"
            "반복ID 칸에 그룹번호(숫자만)를 적으세요. 묶음 필드 수의 배수여야 합니다.\n"
            "안내 행(반복ID가 '그룹 N')은 지우지 말고 그대로 두세요.", "DART")
        for gid0 in sorted(gmeta0):
            g0 = gmeta0[gid0]
            head0 = f"그룹 {gid0}"
            for code0 in g0["sig"]:
                fm0 = meta.get(code0, {})
                wrep.append([head0, code0, None, None,
                             (fm0.get("label") or "") if isinstance(fm0, dict) else ""])
                head0 = ""
    list_ranges = write_codetable(wb, lists)
    dv_by = {}
    n_hint = 0
    for fi, sheet, addr, lname in rend.map_rows:
        cell = wb[sheet][addr]
        fm = meta.get(fields[fi]["code"], {"label": "", "kind": "", "required": False})
        cell.comment = Comment(field_hint(fields[fi]["code"], fm, lists), "DART")
        n_hint += 1
        if lname and lname in list_ranges:
            key = (sheet, lname)
            dv = dv_by.get(key)
            if dv is None:
                dv = DataValidation(type="list", formula1=list_ranges[lname], allow_blank=True)
                wb[sheet].add_data_validation(dv)
                dv_by[key] = dv
            dv.add(cell)

    wm = wb.create_sheet("_원본")
    wm.sheet_state = "hidden"
    wm["A1"], wm["B1"] = "source_name", src_name
    wm["A2"], wm["B2"] = "contents_name", info["contents_name"]
    wm["A3"], wm["B3"] = "encoding", enc
    wm["A4"], wm["B4"] = "field_count", len(fields)
    wm["A5"], wm["B5"] = "doc_code", code or ""
    import hashlib as _hl
    wm["A6"], wm["B6"] = "base_sha256", _hl.sha256(dsd_bytes).hexdigest()
    embed_original(wm, dsd_bytes)

    linked, seen = [], set()
    for _, sh, _, _ in rend.map_rows:
        if sh not in seen:
            seen.add(sh)
            linked.append(sh)
    _system = {default_sheet.title, "_입력맵", "_원본", "코드표", "기재상의주의"}
    for w in wb.worksheets:
        if w.title == "코드표" or w.title == "기재상의주의":
            w.sheet_properties.tabColor = TAB_GRAY
        elif w.title not in _system:
            w.sheet_properties.tabColor = TAB_BLUE

    similar = None
    if opendart is not None and code:
        try:
            similar = opendart.similar_disclosures(code)
        except Exception:
            similar = None
    mdn = re.search(r"<DOCUMENT-NAME[^>]*>([^<]+)</DOCUMENT-NAME>", text)
    doc_name = (mdn.group(1).strip() if mdn else "") or src_name
    write_similar_sheet(wb, similar, doc_name)
    if attachments is None and code:
        try:
            from core.dart import catalog as _catalog
            attachments = _catalog.appendix_of(code) or None
        except Exception:
            attachments = None
    write_attachments_sheet(wb, attachments, doc_name)
    guide = wb.create_sheet("작업안내", 0)
    build_guide_sheet(guide, src_name, code, linked, split, similar)
    guide.sheet_properties.tabColor = TAB_GREEN

    wb.remove(default_sheet)
    aux = ("코드표", "_입력맵", "_원본")
    trailing = ("기재상의주의", "유사사례", "첨부서류")
    head = [s for s in wb._sheets if s.title not in aux and s.title not in trailing]
    tail = [s for s in wb._sheets if s.title in trailing]
    auxs = [s for s in wb._sheets if s.title in aux]
    wb._sheets = head + tail + auxs
    wb.active = 0
    summary = {"code": code, "tabs": n_tabs, "inputs": n_map, "hints": n_hint,
               "dropdowns": len(dv_by), "codetables": len(lists), "split": split,
               "unit_mirrors": mirror_sum}
    return wb, summary


def form_bytes(dsd_bytes: bytes, src_name: str = "document", split: str = "part", attachments=None):
    wb, summary = make_form_workbook(dsd_bytes, src_name, split, attachments=attachments)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue(), summary


def cmd_form(args):
    src = Path(args.input).resolve()
    wb, s = make_form_workbook(src.read_bytes(), src.stem, getattr(args, "split", "part"))
    out = Path(args.output) if args.output else OUT_DIR / (src.stem + "_서식.xlsx")
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    print(f">> 서식형 추출 완료: {src.name}  (코드 {s['code']}, 분리={s['split']})")
    print(f"   섹션 탭 {s['tabs']}개 / 입력칸 {s['inputs']}개(메모 {s['hints']}) / 드롭다운 {s['dropdowns']}건 / 코드표 {s['codetables']}종")
    print(f"   각 탭의 노란 칸(연주황=필수)에만 값 입력. 셀 위에 마우스 올리면 주의사항 메모.")
    print(f"   엑셀: {out}")
    return 0


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="DART .dsd <-> 엑셀 코덱")
    sub = ap.add_subparsers(dest="cmd", required=True)
    pe = sub.add_parser("extract", help=".dsd -> 엑셀")
    pe.add_argument("input")
    pe.add_argument("-o", "--output")
    pe.set_defaults(func=cmd_extract)
    pb = sub.add_parser("build", help="엑셀 -> .dsd (서식형/목록형 자동 감지)")
    pb.add_argument("input")
    pb.add_argument("-o", "--output")
    pb.set_defaults(func=cmd_build)
    pf = sub.add_parser("form", help=".dsd -> 서식형 엑셀(실제 서식 모양으로 렌더)")
    pf.add_argument("input")
    pf.add_argument("-o", "--output")
    pf.add_argument("--split", choices=["part", "section", "none"], default="part",
                    help="탭 분리 단위: part=부(제1부…) / section=번호(1.2.3.) / none=한 시트")
    pf.set_defaults(func=cmd_form)
    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())

# -*- coding: utf-8 -*-
from __future__ import annotations

import difflib
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import openpyxl
from openpyxl.utils.cell import coordinate_to_tuple
from lxml import etree

try:
    from core.codec import dsd_codec, dsd_form
    from core.revision import dsd_locator
except ImportError:
    import dsd_codec
    import dsd_form
    import dsd_locator
_TOKEN_RE, _NO_DESCEND = dsd_locator._TOKEN_RE, dsd_locator._NO_DESCEND

SIM_THRESHOLD = 0.6
MAX_PAIR_AREA = 62500
MIN_EQUAL_RATIO = 0.5
MAX_SKIP_REPORT = 100
_NUM_INNER = re.compile(r"^-?[\d,]+$")
_NUM_VALUE = re.compile(r"^-?\d+$")


def scan_tables(text: str) -> list[dict]:
    tables: list[dict] = []
    stack: list[dict] = []
    hidden_depth = 0
    t_idx = -1
    for m in _TOKEN_RE.finditer(text):
        name_raw = m.group(2)
        if name_raw is None:
            continue
        name = name_raw.upper()
        closing = m.group(1) == "/"
        selfclose = m.group(4) == "/"
        if closing:
            while stack:
                fr = stack.pop()
                if fr["hidden"]:
                    hidden_depth -= 1
                if fr["kind"] == "table":
                    tables[fr["t"]]["end"] = m.end()
                elif fr["kind"] == "tr":
                    tables[fr["t"]]["trs"][fr["r"]]["end"] = m.end()
                if fr["name"] == name:
                    break
            continue
        in_hidden = hidden_depth > 0
        starts_hidden = (name in _NO_DESCEND) and not in_hidden
        kind = t = r = None
        if not in_hidden and not starts_hidden:
            if name == "TABLE":
                t_idx += 1
                tables.append({"start": m.start(), "end": m.end(), "trs": []})
                kind, t = "table", t_idx
            elif name == "TR" and t_idx >= 0:
                kind, t = "tr", t_idx
                r = len(tables[t_idx]["trs"])
                tables[t_idx]["trs"].append({"start": m.start(), "end": m.end()})
        if not selfclose:
            stack.append({"name": name, "hidden": starts_hidden,
                          "kind": kind, "t": t, "r": r})
            if starts_hidden:
                hidden_depth += 1
    return tables


def scan_paragraphs(text: str) -> list[dict]:
    out: list[dict] = []
    stack: list[dict] = []
    hidden_depth = table_depth = p_depth = 0
    for m in _TOKEN_RE.finditer(text):
        name_raw = m.group(2)
        if name_raw is None:
            continue
        name = name_raw.upper()
        closing = m.group(1) == "/"
        selfclose = m.group(4) == "/"
        if closing:
            while stack:
                fr = stack.pop()
                if fr["hidden"]:
                    hidden_depth -= 1
                if fr["table"]:
                    table_depth -= 1
                if fr["p"]:
                    p_depth -= 1
                    if fr["rec"] is not None:
                        fr["rec"]["inner_end"] = m.start()
                        fr["rec"]["end"] = m.end()
                if fr["name"] == name:
                    break
            continue
        in_hidden = hidden_depth > 0
        starts_hidden = (name in _NO_DESCEND) and not in_hidden
        is_table = is_p = False
        rec = None
        if not in_hidden and not starts_hidden:
            if name == "TABLE":
                is_table = True
            elif name == "P":
                is_p = True
                if table_depth == 0 and p_depth == 0:
                    rec = {"start": m.start(), "end": m.end(),
                           "inner_start": m.end(), "inner_end": m.end(),
                           "self_closing": selfclose}
                    out.append(rec)
        if not selfclose:
            stack.append({"name": name, "hidden": starts_hidden,
                          "table": is_table, "p": is_p, "rec": rec})
            if starts_hidden:
                hidden_depth += 1
            if is_table:
                table_depth += 1
            if is_p:
                p_depth += 1
    return out


class BodyIndex:

    def __init__(self, text: str):
        self.text = text
        self.tables = scan_tables(text)
        sc = dsd_locator.scan(text)
        by_table: dict[int, list] = {}
        for c in sc.cells:
            by_table.setdefault(c["table"], []).append(c)
        self.cells: dict[tuple, dict] = {}
        for t, tinfo in enumerate(self.tables):
            tcells = by_table.get(t, [])
            for r, tr in enumerate(tinfo["trs"]):
                row_cells = [c for c in tcells
                             if tr["start"] <= c["element_start"] < tr["end"]]
                tr["cells"] = row_cells
                for d, c in enumerate(row_cells):
                    self.cells[(t, r, d)] = c

    def tr(self, t: int, r: int) -> dict | None:
        if 0 <= t < len(self.tables) and 0 <= r < len(self.tables[t]["trs"]):
            return self.tables[t]["trs"][r]
        return None


def cell_to_str(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").replace("&cr;", " ").replace("\n", " ")).strip()


def _norm_loose(s: str) -> str:
    n = _norm(s)
    if _NUM_INNER.match(n):
        return n.replace(",", "")
    return n


def format_like(ref_inner: str, new_val: str) -> str:
    ref = (ref_inner or "").strip()
    s = (new_val or "").strip()
    if (not ref or _NUM_INNER.match(ref)) and _NUM_VALUE.match(s.replace(",", "")):
        try:
            return "{:,}".format(int(s.replace(",", "")))
        except ValueError:
            pass
    return new_val


def _encode(v: str) -> str:
    return dsd_codec.escape(dsd_form.encode_value(v or ""))


def paragraph_plain(inner: str) -> str:
    import html as _h
    s = re.sub(r"<[^>]+>", "", inner or "")
    s = s.replace("&amp;cr;", " ").replace("&cr;", " ")
    s = _h.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


def replace_paragraph(text: str, seq: int, new_value: str,
                      expect: str | None = None) -> str:
    recs = scan_paragraphs(text)
    if not (0 <= seq < len(recs)):
        raise ValueError(f"문단 p{seq} 이 없습니다 (전체 {len(recs)}개)")
    rec = recs[seq]
    cur = paragraph_plain(text[rec["inner_start"]:rec["inner_end"]])
    if expect is not None and re.sub(r"\s+", " ", expect).strip() != cur:
        raise ValueError("문단 내용이 화면과 다릅니다 — 새로고침 후 다시 시도하세요.")
    enc = _encode(new_value or "")
    if rec.get("self_closing"):
        open_tag = text[rec["start"]:rec["end"]]
        if not open_tag.rstrip().endswith("/>"):
            raise ValueError("문단 형식을 해석할 수 없습니다.")
        rebuilt = open_tag.rstrip()[:-2].rstrip() + ">" + enc + "</P>"
        return text[:rec["start"]] + rebuilt + text[rec["end"]:]
    return text[:rec["inner_start"]] + enc + text[rec["inner_end"]:]


def _render_grid(contents: bytes, text: str, fields: list, split: str):
    root = etree.fromstring(contents)
    code = dsd_codec.doc_code(text)
    meta, lists = dsd_codec.load_template_meta(code)
    wb = openpyxl.Workbook()
    wmap = wb.create_sheet("_입력맵")
    note_anchors = dsd_form.write_notes_sheet(wb, root)
    collector: dict = {}
    rend = dsd_form.FormRenderer(wb, wmap, fields, lists, meta, note_anchors,
                                 collector=collector)
    rend.render(root, split=split)
    return wb, collector, rend


def _upload_map(wb_up) -> set:
    out = set()
    if "_입력맵" not in wb_up.sheetnames:
        return out
    ws = wb_up["_입력맵"]
    for r in range(2, ws.max_row + 1):
        idx, sheet, addr = ws.cell(r, 1).value, ws.cell(r, 2).value, ws.cell(r, 3).value
        if idx is None or addr is None:
            continue
        out.add((int(idx), str(sheet), str(addr)))
    return out


_MIRROR_F_RE = re.compile(
    r'^=IFERROR\(TEXT\(ROUND\(\(?INDIRECT\("RC(\d+)",0\)(?:&"")?\)?/(\d+(?:\.\d+)?),(\d+)\),"([^"]*)"\),'
    r'(""|INDIRECT\("RC\d+",0\)&"")\)$')


def _eval_mirror_formula(ws, s: str, row: int):
    m = _MIRROR_F_RE.match(s)
    if not m:
        return None
    from decimal import Decimal, ROUND_HALF_UP
    mcol, scale, dec, fmt = int(m.group(1)), m.group(2), int(m.group(3)), m.group(4)
    v = ws.cell(row, mcol).value
    if v is None or (isinstance(v, str) and not v.strip()):
        return ""
    try:
        x = Decimal(str(v).replace(",", "")) / Decimal(scale)
    except Exception:
        if m.group(5) != '""' and not str(v).startswith("="):
            return str(v)
        return None
    q = x.quantize(Decimal(1).scaleb(-dec), rounding=ROUND_HALF_UP)
    return f"{q:,.{dec}f}" if "," in fmt else f"{q:.{dec}f}"


def _grid(ws, maxcol: int, wsf=None) -> list[tuple]:
    g = []
    for r in range(1, ws.max_row + 1):
        row = []
        for c in range(1, maxcol + 1):
            v = ws.cell(r, c).value
            s = cell_to_str(v)
            if s.startswith("=IFERROR(TEXT(ROUND("):
                ev = _eval_mirror_formula(ws, s, r)
                if ev is not None:
                    s = ev
            elif v is None and wsf is not None:
                fv = wsf.cell(r, c).value
                if isinstance(fv, str) and fv.startswith("=IFERROR(TEXT(ROUND("):
                    ev = _eval_mirror_formula(wsf, fv, r)
                    if ev is not None:
                        s = ev
            row.append(s)
        g.append(tuple(row))
    while g and all(v == "" for v in g[-1]):
        g.pop()
    return g


def _pair_rows(ga: list[tuple], gb: list[tuple]):
    m, n = len(ga), len(gb)
    if m * n > MAX_PAIR_AREA:
        return None
    sim = [[0.0] * n for _ in range(m)]
    for i in range(m):
        sa = "\x1f".join(ga[i])
        for j in range(n):
            sb = "\x1f".join(gb[j])
            sim[i][j] = 1.0 if sa == sb else difflib.SequenceMatcher(None, sa, sb).ratio()
    S = [[0.0] * (n + 1) for _ in range(m + 1)]
    for i in range(m - 1, -1, -1):
        for j in range(n - 1, -1, -1):
            best = max(S[i + 1][j], S[i][j + 1])
            if sim[i][j] >= SIM_THRESHOLD:
                best = max(best, S[i + 1][j + 1] + sim[i][j])
            S[i][j] = best
    pairs, i, j = [], 0, 0
    while i < m and j < n:
        if sim[i][j] >= SIM_THRESHOLD and abs(S[i][j] - (S[i + 1][j + 1] + sim[i][j])) < 1e-9:
            pairs.append((i, j))
            i += 1
            j += 1
        elif S[i + 1][j] >= S[i][j + 1]:
            i += 1
        else:
            j += 1
    return pairs


def _align(go: list[tuple], gu: list[tuple]):
    sm = difflib.SequenceMatcher(None, go, gu, autojunk=False)
    pairs, inserts, deletes = [], [], []
    equal_rows = 0
    last_orig = 0
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            equal_rows += i2 - i1
            for k in range(i2 - i1):
                pairs.append((i1 + k + 1, j1 + k + 1))
            last_orig = i2
        elif op == "replace":
            if (i2 - i1) == (j2 - j1):
                for k in range(i2 - i1):
                    pairs.append((i1 + k + 1, j1 + k + 1))
                last_orig = i2
            else:
                sub = _pair_rows(go[i1:i2], gu[j1:j2])
                if sub is None:
                    sub = []
                paired_a = {a for a, _ in sub}
                paired_b = {b for _, b in sub}
                anchor = i1
                bi = 0
                for b in range(j2 - j1):
                    if b in paired_b:
                        while bi < len(sub) and sub[bi][1] != b:
                            bi += 1
                        a = sub[bi][0]
                        pairs.append((i1 + a + 1, j1 + b + 1))
                        anchor = i1 + a + 1
                    else:
                        inserts.append((anchor, j1 + b + 1))
                for a in range(i2 - i1):
                    if a not in paired_a:
                        deletes.append(i1 + a + 1)
                last_orig = i2
        elif op == "insert":
            for k in range(j2 - j1):
                inserts.append((last_orig, j1 + k + 1))
        elif op == "delete":
            for k in range(i2 - i1):
                deletes.append(i1 + k + 1)
            last_orig = i2
    return pairs, inserts, deletes, equal_rows


def _tr_has(pattern: str, text: str, tr: dict) -> bool:
    return re.search(pattern, text[tr["start"]:tr["end"]]) is not None


def _clone_tr(text: str, tr: dict, vals_by_td: dict, eol: str) -> str:
    s = tr["start"]
    out = text[s:tr["end"]]
    for d in range(len(tr["cells"]) - 1, -1, -1):
        c = tr["cells"][d]
        nv = _encode(format_like(c["value"], vals_by_td.get(d, "")))
        if c["self_closing"]:
            open_tag = c["open_tag"][:-2].rstrip() + ">"
            rep = open_tag + nv + "</%s>" % c["tag"]
            out = out[:c["element_start"] - s] + rep + out[c["element_end"] - s:]
        else:
            out = out[:c["inner_start"] - s] + nv + out[c["inner_end"] - s:]
    out = re.sub(r'\s+AUNITVALUE="[^"]*"', "", out)
    return eol + out


def compute_body_edits(wb_up, text: str, fields: list, info: dict, enc: str,
                       formula_wb=None) -> dict:
    contents = info["contents"]
    up_map = _upload_map(wb_up)

    wb_o = collector = rend = None
    split_used = None
    for split in ("part", "section", "none"):
        w, col, rd = _render_grid(contents, text, fields, split)
        rmap = {(fi, sheet, addr) for fi, sheet, addr, _ in rd.map_rows}
        if rmap == up_map and all(s in wb_up.sheetnames for s in col["sheets"]):
            wb_o, collector, rend, split_used = w, col, rd, split
            break
    if wb_o is None:
        raise ValueError("원본 재렌더가 업로드 엑셀과 불일치(서식 버전/split 상이) — 본문 편집 반영 불가")

    bidx = BodyIndex(text)
    if len(bidx.tables) != collector.get("table_total"):
        raise ValueError("TABLE 동수 불일치: 렌더 %s vs 스캔 %s — 본문 편집 반영 불가"
                         % (collector.get("table_total"), len(bidx.tables)))

    p_spans = scan_paragraphs(text)
    p_total = collector.get("p_total", 0)
    p_ok = (p_total == len(p_spans))
    p_check = {"ok": p_ok, "render": p_total, "scan": len(p_spans)}

    field_coords = set()
    for _fi, sheet, addr, _l in rend.map_rows:
        r, c = coordinate_to_tuple(addr)
        field_coords.add((sheet, r, c))

    eol = "\r\n" if "\r\n" in text else "\n"
    splices: list[tuple] = []
    inserts_by_pos: dict[int, list] = {}
    skipped: list[dict] = []
    skip_cells: set = set()
    skip_rows: set = set()
    applied_cells = applied_paragraphs = inserted_rows = deleted_rows = 0
    p_map = collector.get("p", {})
    cells_by_row: dict[tuple, dict] = {}
    for (sh, rr, cc), prov in collector["cells"].items():
        cells_by_row.setdefault((sh, rr), {})[cc] = prov

    def skip(sheet, up_row, reason, col=None, orig_row=None):
        e = {"sheet": sheet, "row": up_row, "reason": reason}
        if col is not None:
            e["col"] = col
            skip_cells.add((sheet, up_row, col))
        else:
            skip_rows.add((sheet, up_row))
        if orig_row is not None:
            e["orig_row"] = orig_row
        skipped.append(e)

    for sheet in collector["sheets"]:
        meta = collector["sheetmeta"].get(sheet) or {}
        maxcol = meta.get("maxcol", 1)
        if sheet not in wb_up.sheetnames:
            skipped.append({"sheet": sheet, "row": None,
                            "reason": "업로드에 시트 없음(삭제/이름변경) — 시트 건너뜀"})
            continue
        go = _grid(wb_o[sheet], maxcol)
        wsf = (formula_wb[sheet] if formula_wb is not None
               and sheet in formula_wb.sheetnames else None)
        gu = _grid(wb_up[sheet], maxcol, wsf)
        pairs, inserts, deletes, equal_rows = _align(go, gu)
        if len(go) > 20 and equal_rows < MIN_EQUAL_RATIO * len(go):
            skipped.append({"sheet": sheet, "row": None,
                            "reason": "행 정렬 유사도 낮음(구조 붕괴 방지) — 시트 건너뜀"})
            continue

        for orow, urow in pairs:
            ov = go[orow - 1]
            uv = gu[urow - 1]
            if ov == uv:
                continue
            for cc in range(1, maxcol + 1):
                if ov[cc - 1] == uv[cc - 1]:
                    continue
                if (sheet, orow, cc) in field_coords:
                    continue
                nv = uv[cc - 1]
                prov = cells_by_row.get((sheet, orow), {}).get(cc)
                if prov is None:
                    pseq = p_map.get((sheet, orow)) if cc == 1 else None
                    if pseq is not None:
                        if not p_ok:
                            skip(sheet, urow, "문단 구조 검증 불일치 — 이번 파일은 문단 "
                                 "편집이 비활성화되었습니다. DART 편집기에서 직접 수정하세요",
                                 cc, orow)
                            continue
                        span = p_spans[pseq] if 0 <= pseq < len(p_spans) else None
                        if span is None or span["self_closing"]:
                            skip(sheet, urow, "문단 매칭 실패 — DART 편집기에서 직접 수정하세요",
                                 cc, orow)
                            continue
                        inner = text[span["inner_start"]:span["inner_end"]]
                        if any(mm.group(2) for mm in _TOKEN_RE.finditer(inner)):
                            skip(sheet, urow, "문단에 이미지 등 텍스트 외 요소 포함 — "
                                 "이 문단은 DART 편집기에서 직접 수정하세요", cc, orow)
                            continue
                        if nv.startswith("="):
                            skip(sheet, urow, "수식 입력 — 계산값을 값으로 붙여넣어 주세요",
                                 cc, orow)
                            continue
                        if _norm(dsd_locator._clean_inner(inner)) != _norm(ov[cc - 1]):
                            skip(sheet, urow, "출처 값 불일치(안전 건너뜀)", cc, orow)
                            continue
                        splices.append((span["inner_start"], span["inner_end"],
                                        _encode(nv)))
                        applied_paragraphs += 1
                        continue
                    if (sheet, orow) in collector["rows"]:
                        skip(sheet, urow, "열 추가는 지원되지 않습니다 — 이 칸의 값은 "
                             "DART 편집기에서 직접 입력하세요", cc, orow)
                    elif (sheet, orow) in p_map:
                        skip(sheet, urow, "문단 텍스트는 해당 행 A열(병합 셀)에서 수정하세요 "
                             "— 이 칸의 값은 반영되지 않습니다", cc, orow)
                    elif (sheet, orow) in collector["text"]:
                        skip(sheet, urow, "제목·안내 텍스트 편집은 지원되지 않습니다 — "
                             "DART 편집기에서 직접 수정하세요", cc, orow)
                    elif nv != "":
                        skip(sheet, urow, "표·문단 밖 값은 반영되지 않습니다 — 필요하면 "
                             "DART 편집기에서 직접 입력하세요", cc, orow)
                    else:
                        skip(sheet, urow, "표·문단 밖 값 삭제 — 반영되지 않습니다", cc, orow)
                    continue
                if prov["kind"] != "cell":
                    skip(sheet, urow, "중첩 표 셀 — v1 미지원", cc, orow)
                    continue
                if nv.startswith("="):
                    skip(sheet, urow, "수식 입력 — 계산값을 값으로 붙여넣어 주세요", cc, orow)
                    continue
                span = bidx.cells.get((prov["t"], prov["tr"], prov["td"]))
                if span is None:
                    skip(sheet, urow, "표 구조 매칭 실패(t%s-r%s-c%s)"
                         % (prov["t"], prov["tr"], prov["td"]), cc, orow)
                    continue
                if _norm(span["value"]) != _norm(ov[cc - 1]):
                    skip(sheet, urow, "출처 값 불일치(안전 건너뜀)", cc, orow)
                    continue
                rep = _encode(format_like(span["value"], nv))
                if span["self_closing"]:
                    open_tag = span["open_tag"][:-2].rstrip() + ">"
                    splices.append((span["element_start"], span["element_end"],
                                    open_tag + rep + "</%s>" % span["tag"]))
                else:
                    splices.append((span["inner_start"], span["inner_end"], rep))
                applied_cells += 1

        for anchor, urow in inserts:
            vals = gu[urow - 1]
            if all(v == "" for v in vals):
                continue
            ar = anchor
            rowinfo = None
            while ar >= 1:
                rowinfo = collector["rows"].get((sheet, ar))
                if rowinfo is not None:
                    break
                if ar - 1 >= 1 and ar - 1 <= len(go) and all(v == "" for v in go[ar - 2]):
                    ar -= 1
                    continue
                break
            if rowinfo is None:
                near_p = any((sheet, rr) in p_map or (sheet, rr) in collector["text"]
                             for rr in {anchor, ar, ar - 1} if rr >= 1)
                if near_p:
                    skip(sheet, urow, "문단 추가는 지원되지 않습니다 — 새 문단은 "
                         "DART 편집기에서 직접 입력하세요")
                else:
                    skip(sheet, urow, "표 밖 위치에는 행을 추가할 수 없습니다 — "
                         "DART 편집기에서 직접 입력하세요")
                continue
            if not rowinfo.get("ok"):
                skip(sheet, urow, "중첩 표 행 복제 — v1 미지원")
                continue
            tr = bidx.tr(rowinfo["t"], rowinfo["tr"])
            if tr is None or not tr.get("cells"):
                skip(sheet, urow, "템플릿 TR 매칭 실패")
                continue
            if any(re.search(r'\bROWSPAN="(\d+)"', c["open_tag"]) and
                   int(re.search(r'\bROWSPAN="(\d+)"', c["open_tag"]).group(1)) > 1
                   for c in tr["cells"]):
                skip(sheet, urow, "병합(ROWSPAN) 행 템플릿 — v1 미지원")
                continue
            if any(c["code"] for c in tr["cells"]):
                skip(sheet, urow, "입력필드(TE/TU 코드) 포함 행 복제 — v1 미지원")
                continue
            anchors = cells_by_row.get((sheet, ar), {})
            vals_by_td = {}
            for cc in range(1, maxcol + 1):
                v = vals[cc - 1]
                if v == "":
                    continue
                prov = anchors.get(cc)
                if prov is None or prov.get("td") is None or prov["td"] >= len(tr["cells"]):
                    skip(sheet, urow, "열 추가는 지원되지 않습니다 — 이 칸의 값은 "
                         "DART 편집기에서 직접 입력하세요", cc)
                    continue
                if v.startswith("="):
                    skip(sheet, urow, "수식 입력 — 계산값을 값으로 붙여넣어 주세요", cc)
                    continue
                vals_by_td[prov["td"]] = v
            clone = _clone_tr(text, tr, vals_by_td, eol)
            inserts_by_pos.setdefault(tr["end"], []).append(clone)
            skip_rows.discard((sheet, urow))
            inserted_rows += 1

        for orow in deletes:
            rowinfo = collector["rows"].get((sheet, orow))
            if rowinfo is None:
                if all(v == "" for v in go[orow - 1]):
                    continue
                if (sheet, orow) in p_map or (sheet, orow) in collector["text"]:
                    skipped.append({"sheet": sheet, "row": orow, "orig_row": orow,
                                    "reason": "문단 삭제는 지원되지 않습니다 — "
                                              "DART 편집기에서 직접 삭제하세요"})
                else:
                    skipped.append({"sheet": sheet, "row": orow, "orig_row": orow,
                                    "reason": "표 밖 행 삭제는 지원되지 않습니다 — "
                                              "DART 편집기에서 직접 삭제하세요"})
                continue
            if not rowinfo.get("ok"):
                skipped.append({"sheet": sheet, "row": orow, "orig_row": orow,
                                "reason": "중첩 표 행 삭제 — v1 미지원"})
                continue
            tr = bidx.tr(rowinfo["t"], rowinfo["tr"])
            if tr is None:
                skipped.append({"sheet": sheet, "row": orow, "orig_row": orow,
                                "reason": "삭제 대상 TR 매칭 실패"})
                continue
            if any(re.search(r'\bROWSPAN="(\d+)"', c["open_tag"]) and
                   int(re.search(r'\bROWSPAN="(\d+)"', c["open_tag"]).group(1)) > 1
                   for c in tr.get("cells", [])):
                skipped.append({"sheet": sheet, "row": orow, "orig_row": orow,
                                "reason": "병합(ROWSPAN) 행 삭제 — v1 미지원"})
                continue
            splices.append((tr["start"], tr["end"], ""))
            deleted_rows += 1

    for pos, clones in inserts_by_pos.items():
        splices.append((pos, pos, "".join(clones)))

    summary = {"applied_cells": applied_cells,
               "applied_paragraphs": applied_paragraphs,
               "inserted_rows": inserted_rows,
               "deleted_rows": deleted_rows, "skipped": skipped[:MAX_SKIP_REPORT],
               "n_skipped": len(skipped), "split": split_used, "p_check": p_check}
    ctx = {"split": split_used, "enc": enc, "skip_cells": skip_cells,
           "skip_rows": skip_rows, "sheets": list(collector["sheets"])}
    ctx["formula_wb"] = formula_wb
    return {"splices": splices, "summary": summary, "_ctx": ctx}


def verify_roundtrip(patched_text: str, wb_up, body: dict) -> dict:
    ctx = body["_ctx"]
    try:
        contents2 = patched_text.encode(ctx["enc"], "replace")
        fields2 = dsd_codec.scan_fields(patched_text)
        wb_n, col_n, rend_n = _render_grid(contents2, patched_text, fields2,
                                           ctx["split"])
    except Exception as e:
        return {"ok": False, "n_mismatch": -1, "samples": ["재렌더 실패: %s" % e]}
    field_cells_n = set()
    for _fi, sheet, addr, _l in rend_n.map_rows:
        r, c = coordinate_to_tuple(addr)
        field_cells_n.add((sheet, r, c))
    n_mm = 0
    samples = []
    for sheet in col_n["sheets"]:
        if sheet not in wb_up.sheetnames:
            continue
        maxcol = (col_n["sheetmeta"].get(sheet) or {}).get("maxcol", 1)
        gn = _grid(wb_n[sheet], maxcol)
        _fwb = ctx.get("formula_wb")
        gu = _grid(wb_up[sheet], maxcol,
                   _fwb[sheet] if _fwb is not None and sheet in _fwb.sheetnames else None)
        pairs, inserts, deletes, _eq = _align(gn, gu)
        for nrow, urow in pairs:
            for cc in range(1, maxcol + 1):
                if _norm_loose(gn[nrow - 1][cc - 1]) == _norm_loose(gu[urow - 1][cc - 1]):
                    continue
                if (sheet, urow, cc) in ctx["skip_cells"]:
                    continue
                if (sheet, nrow, cc) in field_cells_n:
                    continue
                n_mm += 1
                if len(samples) < 10:
                    samples.append("%s!r%dc%d: %r != %r" % (
                        sheet, urow, cc, gn[nrow - 1][cc - 1][:40], gu[urow - 1][cc - 1][:40]))
        for _anchor, urow in inserts:
            if (sheet, urow) in ctx["skip_rows"] or all(v == "" for v in gu[urow - 1]):
                continue
            n_mm += 1
            if len(samples) < 10:
                samples.append("%s!r%d: 업로드 행이 결과에 없음" % (sheet, urow))
        for nrow in deletes:
            if all(v == "" for v in gn[nrow - 1]):
                continue
            n_mm += 1
            if len(samples) < 10:
                samples.append("%s: 결과에 잉여 행(%d)" % (sheet, nrow))
    return {"ok": n_mm == 0, "n_mismatch": n_mm, "samples": samples}

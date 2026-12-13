from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path

INSPECT_PARA_CHARS = 200
_SEG_RE = re.compile(r">([^<]+)<")
_AUV_RE = re.compile(r'\bAUNITVALUE="[^"]*"')
_AUNIT_RE = re.compile(r'\bAUNIT="[^"]*"')


class EditError(Exception):
    def __init__(self, code: str, message: str, index: int | None = None):
        super().__init__(message)
        self.code, self.message, self.index = code, message, index

    def as_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "change": self.index}


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _codec():
    try:
        from core.codec import dsd_codec, dsd_form, dsd_guard, dsd_splice
    except ImportError:
        import dsd_codec, dsd_form, dsd_guard, dsd_splice
    return dsd_codec, dsd_form, dsd_guard, dsd_splice


def _load(dsd_bytes: bytes):
    dc, _f, _g, _s = _codec()
    info = dc.extract_dsd_bytes(dsd_bytes)
    text, enc = dc.decode_contents(info["contents"])
    return info, text, enc


def inspect(dsd_bytes: bytes, what: str = "all", query: str = "") -> dict:
    dc, _f, _g, _s = _codec()
    try:
        from core.codec import dsd_body_edit as be
    except ImportError:
        import dsd_body_edit as be
    info, text, enc = _load(dsd_bytes)
    out: dict = {"sha256": sha256(dsd_bytes), "encoding": enc, "doc_code": dc.doc_code(text)}
    q = (query or "").strip()
    if what in ("all", "fields"):
        fs = []
        for f in dc.scan_fields(text):
            if q and q not in f["code"] and q not in (f["value"] or ""):
                continue
            fs.append({"locator": {"kind": "field", "code": f["code"], "occ": f["occ"]},
                       "tag": f["tag"], "value": f["value"], "aunitvalue": f.get("aunitvalue")})
        out["fields"] = fs
    if what in ("all", "paragraphs"):
        ps = []
        for i, rec in enumerate(be.scan_paragraphs(text)):
            plain = be.paragraph_plain(text[rec["inner_start"]:rec["inner_end"]])
            if q and q not in plain:
                continue
            ps.append({"locator": {"kind": "para", "index": i}, "text": plain[:INSPECT_PARA_CHARS]})
        out["paragraphs"] = ps
    if what in ("all", "repeats"):
        fields = dc.scan_fields(text)
        _, _, gmeta = dc.repeat_map(text, fields)
        out["repeats"] = [{"group": gid, "codes": list(g["sig"]),
                           "instances": len(g.get("instances") or [])}
                          for gid, g in sorted(gmeta.items())]
    if what in ("all", "anchors"):
        from core.codec import dsd_editor_checks as _ec
        tabs = None
        rows = []
        for a in _ec.anchors(text):
            if tabs is None:
                try:
                    from core.codec import dsd_rollover as _ro
                except ImportError:
                    import dsd_rollover as _ro
                tabs = _ro.scan_tables(text)
            t = next((x["index"] for x in tabs if x["start"] <= a["pos"] < x["end"]), None)
            rows.append({k: a[k] for k in ("id", "target", "section", "text", "line", "in_library")} | {"table": t})
        out["anchors"] = rows
        out["editor_open"] = _ec.problems(text)
    if what == "slots":
        from core.codec import dsd_port
        out["slots"] = dsd_port.slot_list(text)
    if what in ("all", "cover"):
        i = text.find("<COVER")
        j = text.find("</COVER>", i)
        segs = []
        if i >= 0 and j > i:
            for m in _SEG_RE.finditer(text[i:j]):
                t = dc.unescape(m.group(1)).strip()
                if t and (not q or q in t):
                    segs.append(t)
        out["cover_texts"] = segs[:60]
    return out


def _apply_field(dc, fm, text: str, ch: dict, idx: int) -> str:
    code, occ = str(ch.get("code") or ""), int(ch.get("occ") or 1)
    fields = dc.scan_fields(text)
    hit = next((f for f in fields if f["code"] == code and f["occ"] == occ), None)
    if hit is None:
        raise EditError("LOCATOR_NOT_FOUND", f"필드 {code}#{occ} 없음", idx)
    if "expect" in ch and ch["expect"] is not None:
        if fm.clean_display(hit["value"] or "") != str(ch["expect"]):
            raise EditError("EXPECT_MISMATCH",
                            f"필드 {code}#{occ} 현재값 '{hit['value']}' ≠ expect", idx)
    _refuse_finance_break(text, hit["inner_start"], ch.get("value"), idx)
    nv = dc.escape(fm.encode_value(str(ch.get("value") if ch.get("value") is not None else "")))
    new = text[:hit["inner_start"]] + nv + text[hit["inner_end"]:]
    auv = ch.get("aunitvalue")
    if auv is not None and hit["tag"] == "TU":
        seg = text[hit["attrs_start"]:hit["attrs_end"]]
        if _AUV_RE.search(seg):
            seg2 = _AUV_RE.sub(f'AUNITVALUE="{dc.escape(str(auv))}"', seg, count=1)
        else:
            seg2 = _AUNIT_RE.sub(lambda m: m.group(0) + f' AUNITVALUE="{dc.escape(str(auv))}"',
                                 seg, count=1)
        new = new[:hit["attrs_start"]] + seg2 + new[hit["attrs_end"]:]
    return new


def _apply_fields(dc, fm, text: str, changes: list[tuple[int, dict]]) -> str:
    fields = {(f["code"], f["occ"]): f for f in dc.scan_fields(text)}
    edits, seen = [], set()
    for idx, ch in changes:
        key = (str(ch.get("code") or ""), int(ch.get("occ") or 1))
        if key in seen:
            for original_idx, change in changes:
                text = _apply_field(dc, fm, text, change, original_idx)
            return text
        seen.add(key)
        hit = fields.get(key)
        if hit is None:
            raise EditError("LOCATOR_NOT_FOUND", f"필드 {key[0]}#{key[1]} 없음", idx)
        if ch.get("expect") is not None and fm.clean_display(hit["value"] or "") != str(ch["expect"]):
            raise EditError("EXPECT_MISMATCH", f"필드 {key[0]}#{key[1]} 현재값 ≠ expect", idx)
        _refuse_finance_break(text, hit["inner_start"], ch.get("value"), idx)
        value = dc.escape(fm.encode_value(str(ch.get("value") if ch.get("value") is not None else "")))
        edits.append((hit["inner_start"], hit["inner_end"], value))
        if ch.get("aunitvalue") is not None and hit["tag"] == "TU":
            attrs = text[hit["attrs_start"]:hit["attrs_end"]]
            attr = f'AUNITVALUE="{dc.escape(str(ch["aunitvalue"]))}"'
            attrs = (_AUV_RE.sub(lambda m: attr, attrs, count=1) if _AUV_RE.search(attrs)
                     else _AUNIT_RE.sub(lambda m: m[0] + " " + attr, attrs, count=1))
            edits.append((hit["attrs_start"], hit["attrs_end"], attrs))
    parts, offset = [], 0
    for start, end, value in sorted(edits):
        if start < offset:
            raise EditError("BAD_CHANGE", "중첩 필드 변경은 분리해서 요청하세요")
        parts.extend((text[offset:start], value))
        offset = end
    parts.append(text[offset:])
    return "".join(parts)


_NOTE_RE = re.compile(r"<NOTE-GROUP\b.*?</NOTE-GROUP>", re.S)
GUIDE_NOTE_MSG = "기재상의 주의(작성지침)는 서식의 안내문입니다. 고치지 않습니다."


def note_ranges(text: str) -> list[tuple[int, int]]:
    return [(m.start(), m.end()) for m in _NOTE_RE.finditer(text)]


def _in_note(ranges, pos: int) -> bool:
    return any(a <= pos < b for a, b in ranges)


def _notes_of(text: str) -> list[str]:
    return [m.group(0) for m in _NOTE_RE.finditer(text)]


def _apply_text(dc, text: str, ch: dict, idx: int) -> str:
    expect, new_v = str(ch.get("expect") or ""), str(ch.get("new") if ch.get("new") is not None else "")
    if not expect:
        raise EditError("BAD_CHANGE", "text 변경에는 expect 가 필요합니다", idx)
    notes = note_ranges(text)
    cands, in_note = [], 0
    for m in _SEG_RE.finditer(text):
        plain = dc.unescape(m.group(1))
        if expect in plain:
            if _in_note(notes, m.start(1)):
                in_note += 1
                continue
            cands.append((m.start(1), m.end(1), plain))
    if not cands and in_note and not ch.get("all"):
        raise EditError("GUIDE_NOTE", GUIDE_NOTE_MSG, idx)
    if not cands:
        if ch.get("all"):
            return text
        raise EditError("LOCATOR_NOT_FOUND", f"본문에 '{expect[:40]}' 텍스트 없음", idx)
    if ch.get("all"):
        for s0, e0, pl in reversed(cands):
            if ch.get("skip_fields") and _in_field(text, s0):
                continue
            text = text[:s0] + dc.escape(pl.replace(expect, new_v)) + text[e0:]
        return text
    occ = ch.get("occ")
    if occ is None and len(cands) > 1:
        raise EditError("LOCATOR_AMBIGUOUS",
                        f"'{expect[:40]}' 가 {len(cands)}곳 — occ 로 지정하세요", idx)
    s, e, plain = cands[int(occ or 1) - 1]
    return text[:s] + dc.escape(plain.replace(expect, new_v, 1)) + text[e:]


def _apply_texts_all(dc, text: str, chs: list[tuple[int, dict]]) -> str:
    pairs = []
    for idx, ch in chs:
        expect, new_v = str(ch.get("expect") or ""), str(ch.get("new") if ch.get("new") is not None else "")
        if not expect:
            raise EditError("BAD_CHANGE", "text 변경에는 expect 가 필요합니다", idx)
        pairs.append((expect, new_v, bool(ch.get("skip_fields"))))
    out = []
    last = 0
    notes = note_ranges(text)
    for m in _SEG_RE.finditer(text):
        seg = m.group(1)
        if not any(e in seg for e, _, _ in pairs):
            continue
        if _in_note(notes, m.start(1)):
            continue
        infield = _in_field(text, m.start(1))
        plain = dc.unescape(seg)
        for e, n, skipf in pairs:
            if (not skipf or not infield) and e in plain:
                plain = plain.replace(e, n)
        if plain == dc.unescape(seg):
            continue
        out.append(text[last:m.start(1)])
        out.append(dc.escape(plain))
        last = m.end(1)
    out.append(text[last:])
    return "".join(out)


def _apply_cells(dc, text: str, chs: list[tuple[int, dict]]) -> str:
    try:
        from core.codec import dsd_rollover as ro
    except ImportError:
        import dsd_rollover as ro
    tables = ro.scan_tables(text)
    edits = []
    seen = set()
    for idx, ch in chs:
        ti, ri, ci = int(ch.get("table")), int(ch.get("row")), int(ch.get("col"))
        if (ti, ri, ci) in seen:
            raise EditError("BAD_CHANGE", f"표 {ti} 행 {ri} 열 {ci} 칸이 두 번 지정됨", idx)
        seen.add((ti, ri, ci))
        if ti >= len(tables):
            raise EditError("LOCATOR_NOT_FOUND", f"표 {ti} 없음", idx)
        hit = None
        for r in tables[ti]["rows"]:
            if r["index"] != ri:
                continue
            for c in r["cells"]:
                if c["col"] == ci:
                    hit = c
        if hit is None:
            raise EditError("LOCATOR_NOT_FOUND", f"표 {ti} 행 {ri} 열 {ci} 칸 없음", idx)
        if "<" in hit["inner"]:
            raise EditError("BAD_CHANGE", f"표 {ti} 행 {ri} 열 {ci}: 칸 안에 태그가 있어 직접 못 바꿈", idx)
        if "expect" in ch and ch["expect"] is not None and hit["text"] != str(ch["expect"]):
            raise EditError("EXPECT_MISMATCH",
                            f"표 {ti} 행 {ri} 열 {ci} 현재값 '{hit['text'][:30]}' ≠ expect", idx)
        new_v = str(ch.get("new") if ch.get("new") is not None else "")
        _refuse_finance_break(text, hit["start"], new_v, idx)
        edits.append((hit["start"], hit["end"], dc.escape(new_v)))
    for s0, e0, nv in sorted(edits, key=lambda x: -x[0]):
        text = text[:s0] + nv + text[e0:]
    return text


def _apply_cell(dc, text: str, ch: dict, idx: int) -> str:
    try:
        from core.codec import dsd_rollover as ro
    except ImportError:
        import dsd_rollover as ro
    ti, ri, ci = int(ch.get("table")), int(ch.get("row")), int(ch.get("col"))
    tables = ro.scan_tables(text)
    if ti >= len(tables):
        raise EditError("LOCATOR_NOT_FOUND", f"표 {ti} 없음", idx)
    rows = [r for r in tables[ti]["rows"] if r["index"] == ri]
    hit = None
    for r in rows:
        for c in r["cells"]:
            if c["col"] == ci:
                hit = c
    if hit is None:
        raise EditError("LOCATOR_NOT_FOUND", f"표 {ti} 행 {ri} 열 {ci} 칸 없음", idx)
    if "<" in hit["inner"]:
        raise EditError("BAD_CHANGE", f"표 {ti} 행 {ri} 열 {ci}: 칸 안에 태그가 있어 직접 못 바꿈", idx)
    if "expect" in ch and ch["expect"] is not None and hit["text"] != str(ch["expect"]):
        raise EditError("EXPECT_MISMATCH",
                        f"표 {ti} 행 {ri} 열 {ci} 현재값 '{hit['text'][:30]}' ≠ expect", idx)
    new_v = str(ch.get("new") if ch.get("new") is not None else "")
    _refuse_finance_break(text, hit["start"], new_v, idx)
    return text[:hit["start"]] + dc.escape(new_v) + text[hit["end"]:]


_STRUCT_KINDS = {"replace_table", "add_row", "drop_row", "add_col", "unit", "add_para", "drop_para", "fin_rows", "fin_split",
                 "add_table", "para_to_table"}
_NUM_CELL_RE = re.compile(r"^[\d,.\-()△▲\s%]*$")


FIN_BREAK_MSG = ("표준 재무제표 표의 칸에는 줄바꿈으로 여러 계정을 넣지 않습니다. 계정마다 한 행으로 넣으세요"
                 "(kind=fin_rows). 이미 몰려 있는 칸은 kind=fin_split 으로 풉니다.")


def _refuse_finance_break(text: str, pos: int, value, idx: int) -> None:
    from core.codec import dsd_finance as fin
    if fin.has_break(value) and fin.enclosing(text, pos) is not None:
        raise EditError("BAD_CHANGE", FIN_BREAK_MSG, idx)


def _apply_fin_rows(text: str, ch: dict, idx: int) -> str:
    from core.codec import dsd_finance as fin
    ti = int(ch.get("table"))
    _, t, _ = _table_at(text, ti, idx, "계정 행 추가")
    if fin.enclosing(text, t["start"]) is None:
        raise EditError("BAD_CHANGE", f"표 {ti}: 표준 재무제표 표가 아닙니다(일반 표는 add_row)", idx)
    try:
        new, rep = fin.insert_rows(text, t["start"], int(ch.get("after_row", 0)), list(ch.get("rows") or []),
                                   ch.get("drop_rows"))
    except (fin.FinanceError, TypeError, ValueError) as e:
        raise EditError("BAD_CHANGE", f"표 {ti}: {e}", idx)
    ch["_finance"] = rep
    return new


def _apply_fin_split(text: str, ch: dict, idx: int) -> str:
    from core.codec import dsd_finance as fin
    only = None
    if ch.get("table") is not None:
        _, t, _ = _table_at(text, int(ch.get("table")), idx, "행 풀기")
        if fin.enclosing(text, t["start"]) is None:
            raise EditError("BAD_CHANGE", f"표 {ch.get('table')}: 표준 재무제표 표가 아닙니다", idx)
        only = t["start"]
    new, rep = fin.split_crammed(text, only)
    if rep["skipped"] and not rep["tables"]:
        raise EditError("BAD_CHANGE", "열마다 줄 수가 달라 풀지 못했습니다: " + json.dumps(rep["skipped"], ensure_ascii=False)[:200], idx)
    ch["_finance"] = rep
    return new


def _table_at(text: str, ti: int, idx: int, what: str):
    try:
        from core.codec import dsd_rollover as ro
    except ImportError:
        import dsd_rollover as ro
    tables = ro.scan_tables(text)
    if ti < 0 or ti >= len(tables):
        raise EditError("LOCATOR_NOT_FOUND", f"표 {ti} 없음", idx)
    t = tables[ti]
    whole = text[t["start"]:t["end"]]
    if re.search(r"<TABLE(?=[\s>])", whole[1:]):
        raise EditError("NESTED_TABLE", f"표 {ti}: TABLE 요소가 중첩되어 {what}하지 않았습니다. 하위 표를 먼저 확인하세요.", idx)
    return tables, t, whole


def _plain_of(t: dict) -> str:
    return " ".join(c["text"] for r in t["rows"] for c in r["cells"])


def _refuse_form_table(whole: str, ti: int, idx: int, what: str) -> None:
    if re.search(r"<T[EU]\b", whole):
        if 'ACLASS="FINANCE"' in whole[:whole.find(">") + 1] and what == "행 추가":
            raise EditError("BAD_CHANGE", f"표 {ti}: 표준 재무제표 표의 계정 행은 kind=fin_rows 로 넣습니다(계정마다 한 행)", idx)
        raise EditError("BAD_CHANGE", f"표 {ti}: 입력필드가 든 표는 {what}하지 않습니다(값만 고치세요)", idx)
    head = whole[:whole.find(">") + 1]
    m = re.search(r'ACLASS="([^"]*)"', head)
    if m and m.group(1).upper() not in ("NORMAL", ""):
        raise EditError("BAD_CHANGE", f"표 {ti}: 서식 표(ACLASS={m.group(1)})는 {what}하지 않습니다", idx)


def _blank_table_markup(text: str, t: dict, carry_opening: bool) -> str:
    rows = t["rows"]
    heads = [r for r in rows if r["section"] == "thead"] or rows[:1]
    col_open = col_close = None
    for r in heads:
        for c in r["cells"]:
            lab = re.sub(r"\s+", "", c["text"])
            if c["colspan"] == 1 and col_open is None and "기초" in lab:
                col_open = c["col"]
            if c["colspan"] == 1 and col_close is None and "기말" in lab:
                col_close = c["col"]
    pieces: list[tuple[int, int, str]] = []
    for r in rows:
        if r["section"] != "tbody" or r in heads:
            continue
        by_col = {c["col"]: c for c in r["cells"]}
        for c in r["cells"]:
            if c["col"] == 0 or c["colspan"] != 1 or "<" in c["inner"] or not c["text"] or not _NUM_CELL_RE.match(c["text"]):
                continue
            new = ""
            if carry_opening and col_open is not None and col_close is not None and c["col"] == col_open:
                src = by_col.get(col_close)
                if src is not None and src["colspan"] == 1 and "<" not in src["inner"] and _NUM_CELL_RE.match(src["text"] or ""):
                    new = src["text"]
            pieces.append((c["start"], c["end"], new))
    out = []
    pos = t["start"]
    for s, e, new in sorted(pieces):
        out.append(text[pos:s]); out.append(new); pos = e
    out.append(text[pos:t["end"]])
    return "".join(out)


def _apply_replace_table(text: str, ch: dict, idx: int) -> str:
    ti = int(ch.get("table"))
    src_i = int(ch.get("from_table", ti))
    mode = str(ch.get("mode") or "copy")
    if mode not in ("copy", "blank"):
        raise EditError("BAD_CHANGE", "replace_table 의 mode 는 copy 또는 blank", idx)
    expect = str(ch.get("expect") or "").strip()
    if not expect:
        raise EditError("BAD_CHANGE", "replace_table 은 expect(원본 표 글자 일부)가 필요합니다", idx)
    tables, dst, dst_whole = _table_at(text, ti, idx, "교체")
    _, src, src_whole = _table_at(text, src_i, idx, "교체")
    if expect not in _plain_of(src) and expect not in src_whole:
        raise EditError("EXPECT_MISMATCH", f"표 {src_i} 에 '{expect[:30]}' 가 없습니다", idx)
    _refuse_form_table(src_whole, src_i, idx, "통째 교체")
    _refuse_form_table(dst_whole, ti, idx, "통째 교체")
    new = src_whole if mode == "copy" else _blank_table_markup(text, src, bool(ch.get("carry_opening", True)))
    return text[:dst["start"]] + new + text[dst["end"]:]


_TR_SPAN_RE = re.compile(r"<TR\b[^>]*>.*?</TR>", re.S)
_CELL_SPAN_RE = re.compile(r"<(TD|TH)\b([^>]*)>(.*?)</\1>", re.S)


def _apply_add_row(text: str, ch: dict, idx: int) -> str:
    ti = int(ch.get("table"))
    tables, t, whole = _table_at(text, ti, idx, "행 추가")
    _refuse_form_table(whole, ti, idx, "행 추가")
    trs = list(_TR_SPAN_RE.finditer(whole))
    r = int(ch.get("after_row", len(trs) - 1))
    if r < 0 or r >= len(trs):
        raise EditError("LOCATOR_NOT_FOUND", f"표 {ti} 행 {r} 없음", idx)
    tr = trs[r].group(0)
    cells = list(ch.get("cells") or [])
    n = [0]

    def rep(m):
        if _rowspan(m.group(2)) > 1:
            return ""
        k = n[0]; n[0] += 1
        val = _esc_cell(cells[k]) if k < len(cells) and cells[k] is not None else ""
        return f"<{m.group(1)}{m.group(2)}>{val}</{m.group(1)}>"
    new_tr = re.sub(r"(\r?\n)[ \t]*(?=\r?\n)", "", _CELL_SPAN_RE.sub(rep, tr))
    if not _CELL_SPAN_RE.search(new_tr):
        raise EditError("BAD_CHANGE", f"표 {ti} 행 {r}: 세로 병합 칸뿐인 행은 복제하지 않습니다", idx)
    count = max(1, int(ch.get("count") or 1))
    eol = "\r\n" if "\r\n" in text else "\n"
    ins = "".join(eol + new_tr for _ in range(count))
    whole2 = whole[:trs[r].end()] + ins + whole[trs[r].end():]
    whole2 = _bump_spans(whole2, trs, r, include_own=True, rows=count, height=_row_height(tr))
    return text[:t["start"]] + whole2 + text[t["end"]:]


def _rowspan(attrs: str) -> int:
    m = re.search(r'\bROWSPAN="(\d+)"', attrs)
    return int(m.group(1)) if m else 1


def _row_height(tr: str) -> int:
    for m in _CELL_SPAN_RE.finditer(tr):
        if _rowspan(m.group(2)) == 1:
            h = re.search(r'\bHEIGHT="(\d+)"', m.group(2))
            if h:
                return int(h.group(1))
    return 0


def _esc_cell(v) -> str:
    return str(v).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _bump_spans(whole: str, trs: list, r: int, include_own: bool, rows: int, height: int) -> str:
    edits = []
    for k in range(r + 1):
        for m in _CELL_SPAN_RE.finditer(trs[k].group(0)):
            span = _rowspan(m.group(2))
            if span <= 1 or k + span - 1 < r or (k == r and not include_own):
                continue
            attrs = re.sub(r'\bROWSPAN="\d+"', f'ROWSPAN="{span + rows}"', m.group(2), count=1)
            if height:
                attrs = re.sub(r'\bHEIGHT="(\d+)"',
                               lambda h: f'HEIGHT="{max(0, int(h.group(1)) + rows * height)}"', attrs, count=1)
            a = trs[k].start() + m.start(2)
            edits.append((a, a + len(m.group(2)), attrs))
    for a, b, new in sorted(edits, reverse=True):
        whole = whole[:a] + new + whole[b:]
    return whole


def _apply_drop_row(text: str, ch: dict, idx: int) -> str:
    ti = int(ch.get("table"))
    tables, t, whole = _table_at(text, ti, idx, "행 삭제")
    _refuse_form_table(whole, ti, idx, "행 삭제")
    trs = list(_TR_SPAN_RE.finditer(whole))
    r = int(ch.get("row"))
    if r < 0 or r >= len(trs):
        raise EditError("LOCATOR_NOT_FOUND", f"표 {ti} 행 {r} 없음", idx)
    tr = trs[r].group(0)
    expect = str(ch.get("expect") or "").strip()
    plain = re.sub(r"<[^>]+>", " ", tr)
    if not expect or expect not in plain:
        raise EditError("EXPECT_MISMATCH", f"표 {ti} 행 {r}: expect(첫 칸 글자)가 비었거나 다릅니다", idx)
    if re.search(r'\bROWSPAN="(?!1")\d+"', tr):
        raise EditError("BAD_CHANGE", f"표 {ti} 행 {r}: 세로 병합 칸이 시작되는 행은 지우지 않습니다. "
                                      "병합 안의 다른 행을 지우거나 칸 글자를 바꾸세요", idx)
    s, e = trs[r].start(), trs[r].end()
    while s > 0 and whole[s - 1] in "\r\n":
        s -= 1
    whole2 = _bump_spans(whole[:s] + whole[e:], trs, r, include_own=False, rows=-1, height=_row_height(tr))
    return text[:t["start"]] + whole2 + text[t["end"]:]


def _apply_add_col(text: str, ch: dict, idx: int) -> str:
    ti = int(ch.get("table"))
    tables, t, whole = _table_at(text, ti, idx, "열 추가")
    _refuse_form_table(whole, ti, idx, "열 추가")
    if re.search(r'\b(ROWSPAN|COLSPAN)="(?!1")\d+"', whole):
        raise EditError("BAD_CHANGE", f"표 {ti}: 병합 칸이 있는 표에는 열을 더하지 않습니다", idx)
    head_txt = str(ch.get("head") or "")
    c = int(ch.get("after_col"))
    out = []
    pos = 0
    for m in _TR_SPAN_RE.finditer(whole):
        tr = m.group(0)
        cells = list(_CELL_SPAN_RE.finditer(tr))
        if c < 0 or c >= len(cells):
            raise EditError("LOCATOR_NOT_FOUND", f"표 {ti}: 행에 {c}번째 칸이 없습니다", idx)
        cm = cells[c]
        thead_end = whole.find("</THEAD>")
        is_head = cm.group(1) == "TH" or (thead_end >= 0 and m.start() < thead_end)
        val = head_txt if (is_head and head_txt) else ""
        new_cell = f"<{cm.group(1)}{cm.group(2)}>{val}</{cm.group(1)}>"
        new_tr = tr[:cm.end()] + new_cell + tr[cm.end():]
        out.append(whole[pos:m.start()]); out.append(new_tr); pos = m.end()
    out.append(whole[pos:])
    new_whole = "".join(out)
    cols = list(re.finditer(r"<COL\b[^>]*>(?:</COL>)?", new_whole[:new_whole.find("<TR")]))
    if cols and c < len(cols):
        cm = cols[c]
        new_whole = new_whole[:cm.end()] + cm.group(0) + new_whole[cm.end():]
    return text[:t["start"]] + new_whole + text[t["end"]:]


_ROLL_WORDS_RE = re.compile(r"당분기|전분기|당반기|전반기|전전기|당기|전기|상반기|하반기|[1-4]분기|반기")
_ROLL_STRIP_RE = re.compile(r"\[\[[^\]]*\]\]|[\d,.\-()△▲%:/\s]|년|월|일")


def rollover_core(s: str) -> str:
    s = _ROLL_WORDS_RE.sub("", str(s or ""))
    return _ROLL_STRIP_RE.sub("", s)


def rollover_guard(old: str, new: str, idx: int, what: str) -> None:
    if rollover_core(old) != rollover_core(new):
        raise EditError("ROLLOVER_GUARD",
                        f"{what}: 이월 초안에서는 글자를 더하거나 지우지 않습니다. 숫자·날짜·기간 표기·토큰([[*****]]·[[OOOOO]])만 바꿀 수 있습니다. "
                        "사용자가 문구 수정을 지시한 경우에만 rewrite:true 와 reason 을 넣으세요.", idx)


EDITOR_CODEC = "cp949"


def editor_unencodable(s: str) -> list[str]:
    out = []
    for ch in str(s or ""):
        if ch in out:
            continue
        try:
            ch.encode(EDITOR_CODEC)
        except UnicodeEncodeError:
            out.append(ch)
    return out


def _encoding_check(ch: dict, idx: int) -> None:
    kind = str(ch.get("kind") or "")
    texts = []
    if kind in ("text", "para", "cell", "add_para"):
        texts.append(str(ch.get("new") or ""))
    elif kind == "field":
        texts.append(str(ch.get("value") or ""))
    elif kind == "repeat":
        for r in ch.get("rows") or []:
            texts.extend(str(v or "") for v in (r or {}).values())
    elif kind == "add_row":
        texts.extend(str(v or "") for v in (ch.get("cells") or []))
    elif kind == "fin_rows":
        for r in ch.get("rows") or []:
            vals = [r.get("name"), *(r.get("values") or [])] if isinstance(r, dict) else list(r or [])
            texts.extend(str(v or "") for v in vals)
    elif kind == "add_col":
        texts.append(str(ch.get("head") or ""))
    elif kind == "add_table":
        texts.append(str(ch.get("unit") or ""))
        for r in [*(ch.get("head") or []), *(ch.get("rows") or [])]:
            for c in (r or []):
                texts.append(str((c.get("text") if isinstance(c, dict) else c) or ""))
    elif kind == "para_to_table":
        texts.append(str(ch.get("unit") or ""))
    bad = []
    for t in texts:
        for c in editor_unencodable(t):
            if c not in bad:
                bad.append(c)
    if bad:
        shown = " ".join(f"'{c}'(U+{ord(c):04X})" for c in bad[:4])
        raise EditError("ENCODING", f"DART 편집기가 읽지 못하는 글자가 있습니다: {shown}. 줄표(—)는 '-' 나 ':' 로, 특수 기호는 한글·숫자로 바꾸세요.", idx)


def rollover_mode(dsd_path) -> bool:
    p = Path(dsd_path)
    return p.with_name(f".{p.stem}.rollover.json").is_file()


def _rollover_check(text: str, ch: dict, idx: int) -> None:
    if ch.get("rewrite") is True:
        return
    kind = str(ch.get("kind") or "")
    if kind in ("add_para", "drop_para"):
        raise EditError("ROLLOVER_GUARD",
                        "이월 초안에서는 문단을 더하거나 지우지 않습니다. 사용자가 문구 수정을 지시한 경우에만 "
                        "rewrite:true 와 reason 을 넣으세요.", idx)
    if kind == "text":
        rollover_guard(str(ch.get("expect") or ""), str(ch.get("new") or ""), idx, "text 변경")
    elif kind == "para":
        try:
            from core.codec import dsd_body_edit as be
        except ImportError:
            import dsd_body_edit as be
        recs = be.scan_paragraphs(text)
        i = int(ch.get("index", -1))
        if 0 <= i < len(recs):
            old = be.paragraph_plain(text[recs[i]["inner_start"]:recs[i]["inner_end"]])
            rollover_guard(old, str(ch.get("new") or ""), idx, f"문단 p{i}")
    elif kind == "cell":
        try:
            from core.codec import dsd_rollover as ro
        except ImportError:
            import dsd_rollover as ro
        tables = ro.scan_tables(text)
        ti = int(ch.get("table", -1))
        if 0 <= ti < len(tables):
            for r in tables[ti]["rows"]:
                if r["index"] != int(ch.get("row", -1)):
                    continue
                for c in r["cells"]:
                    if c["col"] == int(ch.get("col", -1)):
                        old, new = c["text"], str(ch.get("new") or "")
                        if not (_NUM_CELL_RE.match(old or "") or _NUM_CELL_RE.match(new or "")):
                            rollover_guard(old, new, idx, f"표 {ti} 행 {r['index']} 칸")


def _apply_unit(text: str, ch: dict, idx: int) -> str:
    from core.codec import dsd_port
    try:
        return dsd_port.fill_slot(text, int(ch.get("slot", -1)), str(ch.get("unit") or ""))
    except (ValueError, OSError) as e:
        raise EditError("BAD_CHANGE", str(e), idx)


def _apply_drop_table(text: str, ch: dict, idx: int) -> str:
    try:
        from core.codec import dsd_rollover as ro
    except ImportError:
        import dsd_rollover as ro
    ti = int(ch.get("table"))
    expect = str(ch.get("expect") or "").strip()
    if not expect:
        raise EditError("BAD_CHANGE", "drop_table 은 expect(표 안 글자 일부)가 필요합니다", idx)
    tables = ro.scan_tables(text)
    if ti >= len(tables):
        raise EditError("LOCATOR_NOT_FOUND", f"표 {ti} 없음", idx)
    t = tables[ti]
    whole = text[t["start"]:t["end"]]
    if re.search(r"<TABLE(?=[\s>])", whole[1:]):
        raise EditError("NESTED_TABLE", f"표 {ti}: 실제 TABLE 요소가 중첩되어 삭제하지 않았습니다. 편집 권한 문제가 아닙니다. 하위 표를 먼저 확인하세요.", idx)
    plain = " ".join(c["text"] for r in t["rows"] for c in r["cells"])
    if expect not in plain and expect not in whole:
        raise EditError("EXPECT_MISMATCH", f"표 {ti} 에 '{expect[:30]}' 가 없습니다", idx)
    end = t["end"]
    for eol in ("\r\n", "\n"):
        if text.startswith(eol, end):
            end += len(eol)
            break
    return text[:t["start"]] + text[end:]


def image_size(data: bytes) -> tuple[int, int] | None:
    import struct as _st
    if data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        w, h = _st.unpack(">II", data[16:24])
        return w, h
    if data[:6] in (b"GIF87a", b"GIF89a"):
        w, h = _st.unpack("<HH", data[6:10])
        return w, h
    if data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                i += 2
                continue
            seg = _st.unpack(">H", data[i + 2:i + 4])[0]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                h, w = _st.unpack(">HH", data[i + 5:i + 9])
                return w, h
            i += 2 + seg
    return None


_IMAGE_MAX_W = 600


def _apply_image(dc, text: str, ch: dict, idx: int, extras: list) -> str:
    name = str(ch.get("name") or "").strip().rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    data = ch.get("data")
    if not name or not isinstance(data, (bytes, bytearray)) or not data:
        raise EditError("BAD_CHANGE", "image 변경에는 name 과 data(바이트)가 필요합니다", idx)
    if not name.lower().endswith((".jpg", ".jpeg", ".png", ".gif", ".bmp")):
        raise EditError("BAD_CHANGE", f"이미지 확장자가 아닙니다: {name}", idx)
    try:
        nm_bytes = name.encode("cp949")
    except UnicodeEncodeError:
        raise EditError("BAD_CHANGE", f"파일명을 CP949 로 표현할 수 없습니다(DART 편집기 제약): {name}", idx)
    size = image_size(bytes(data))
    if size is None:
        raise EditError("BAD_CHANGE", "PNG·JPEG·GIF 머리를 읽을 수 없습니다(손상 또는 미지원 형식)", idx)
    w, h = size
    want_w = int(ch.get("width") or 0) or min(w, _IMAGE_MAX_W)
    want_h = max(1, round(h * want_w / max(w, 1)))
    if any(nm == nm_bytes for nm, _ in extras):
        raise EditError("BAD_CHANGE", f"같은 이름의 이미지를 두 번 넣었습니다: {name}", idx)
    pos = None
    if ch.get("after_para") is not None:
        try:
            from core.codec import dsd_body_edit as be
        except ImportError:
            import dsd_body_edit as be
        recs = be.scan_paragraphs(text)
        k = int(ch["after_para"])
        if k < 0 or k >= len(recs):
            raise EditError("LOCATOR_NOT_FOUND", f"문단 {k} 없음", idx)
        j = text.find("</P>", recs[k]["inner_end"])
        if j < 0:
            raise EditError("LOCATOR_NOT_FOUND", f"문단 {k} 의 닫는 태그 없음", idx)
        pos = j + len("</P>")
    elif ch.get("after_text"):
        anchor = str(ch["after_text"])
        hits = [m for m in _SEG_RE.finditer(text) if anchor in dc.unescape(m.group(1))]
        if not hits:
            raise EditError("LOCATOR_NOT_FOUND", f"본문에 '{anchor[:40]}' 텍스트 없음", idx)
        if len(hits) > 1:
            raise EditError("LOCATOR_AMBIGUOUS", f"'{anchor[:40]}' 가 {len(hits)}곳 — 더 긴 문장으로", idx)
        m = hits[0]
        cm = re.compile(r"</[A-Za-z][A-Za-z0-9-]*>").search(text, m.end(1))
        if not cm:
            raise EditError("LOCATOR_NOT_FOUND", "삽입 위치의 닫는 태그 없음", idx)
        pos = cm.end()
        if cm.group(0).upper() in ("</TD>", "</TH>", "</TE>", "</TU>"):
            j = text.find("</TABLE>", pos)
            if j < 0:
                raise EditError("LOCATOR_NOT_FOUND", "표 닫는 태그 없음", idx)
            pos = j + len("</TABLE>")
    else:
        raise EditError("BAD_CHANGE", "after_para 또는 after_text 가 필요합니다", idx)
    eol = "\r\n" if "\r\n" in text[:5000] else "\n"
    cap = str(ch.get("caption") or "").strip()
    block = (f'{eol}<IMAGE>{eol}<IMG WIDTH="{want_w}" HEIGHT="{want_h}" ALIGN="CENTER" HSPACE="0">'
             f"{dc.escape(name)}</IMG>{eol}")
    if cap:
        block += f'<IMG-CAPTION ATOC="N">{dc.escape(cap)}</IMG-CAPTION>{eol}'
    block += f"</IMAGE>{eol}"
    extras.append((nm_bytes, bytes(data)))
    return text[:pos] + block + text[pos:]


def _apply_para(text: str, ch: dict, idx: int) -> str:
    try:
        from core.codec import dsd_body_edit as be
    except ImportError:
        import dsd_body_edit as be
    try:
        return be.replace_paragraph(text, int(ch.get("index")), str(ch.get("new") or ""),
                                    expect=ch.get("expect"))
    except ValueError as e:
        raise EditError("PARA", str(e), idx)


def _para_at(text: str, i: int, expect, idx: int, what: str):
    try:
        from core.codec import dsd_body_edit as be
    except ImportError:
        import dsd_body_edit as be
    recs = be.scan_paragraphs(text)
    if i < 0 or i >= len(recs):
        raise EditError("LOCATOR_NOT_FOUND", f"문단 p{i} 없음(전체 {len(recs)}개)", idx)
    rec = recs[i]
    cur = be.paragraph_plain(text[rec["inner_start"]:rec["inner_end"]])
    want = re.sub(r"\s+", " ", str(expect)).strip() if expect is not None else None
    head = cur[:INSPECT_PARA_CHARS].strip()
    if want is None or not (want == cur or (len(cur) > INSPECT_PARA_CHARS and want == head)):
        raise EditError("EXPECT_MISMATCH", f"{what}: expect 가 문단 p{i} 의 현재 글자와 다릅니다. dsd_inspect 로 다시 확인하세요", idx)
    if _in_note(note_ranges(text), rec["start"]):
        raise EditError("GUIDE_NOTE", GUIDE_NOTE_MSG, idx)
    return be, rec


def _apply_add_para(text: str, ch: dict, idx: int) -> str:
    if ch.get("after") is None:
        raise EditError("BAD_CHANGE", "add_para 에는 after(앞 문단 번호)와 expect(그 문단의 글자)가 필요합니다", idx)
    new_v = str(ch.get("new") or "")
    if not new_v.strip():
        raise EditError("BAD_CHANGE", "add_para 의 new 가 비었습니다", idx)
    be, rec = _para_at(text, int(ch.get("after")), ch.get("expect"), idx, "문단 추가")
    if rec.get("self_closing"):
        open_tag = text[rec["start"]:rec["end"]].rstrip()[:-2].rstrip() + ">"
    else:
        open_tag = text[rec["start"]:rec["inner_start"]]
    eol = "\r\n" if "\r\n" in text else "\n"
    return text[:rec["end"]] + eol + open_tag + be._encode(new_v) + "</P>" + text[rec["end"]:]


_PARA_KEEP_RE = re.compile(r"<(INSERTION|IMAGE|IMG|A|TABLE|LIBRARY)\b")


def _apply_drop_para(text: str, ch: dict, idx: int) -> str:
    if ch.get("index") is None:
        raise EditError("BAD_CHANGE", "drop_para 에는 index 와 expect(그 문단의 글자)가 필요합니다", idx)
    i = int(ch.get("index"))
    be, rec = _para_at(text, i, ch.get("expect"), idx, "문단 삭제")
    if _PARA_KEEP_RE.search(text[rec["inner_start"]:rec["inner_end"]]):
        raise EditError("BAD_CHANGE", f"문단 p{i}: 단위서식 자리·그림·상호참조가 든 문단은 지우지 않습니다", idx)
    s = rec["start"]
    while s > 0 and text[s - 1] in "\r\n":
        s -= 1
    return text[:s] + text[rec["end"]:]


TABLE_WIDTH = 618
_NUM_CELL_RE = re.compile(r"^\(?[-+△▲]?\s*[\d,]+(\.\d+)?\)?\s*%?$")


def _cell_spec(c) -> tuple[str, int, int]:
    if isinstance(c, dict):
        return (str(c.get("text") or ""), max(1, int(c.get("colspan") or 1)), max(1, int(c.get("rowspan") or 1)))
    return ("" if c is None else str(c), 1, 1)


def _grid_width(rows: list, idx: int, what: str) -> int:
    cover: dict[int, int] = {}
    width = None
    for r, row in enumerate(rows):
        col, used = 0, 0
        for c in row:
            while cover.get(col, 0) > 0:
                col += 1; used += 1
            _, cs, rs = _cell_spec(c)
            for k in range(cs):
                if rs > 1:
                    cover[col + k] = rs
            col += cs; used += cs
        while cover.get(col, 0) > 0:
            col += 1; used += 1
        for k in list(cover):
            cover[k] -= 1
            if cover[k] <= 0:
                del cover[k]
        if width is None:
            width = used
        elif used != width:
            raise EditError("BAD_CHANGE", f"{what}: {r + 1}번째 행의 열 수({used})가 첫 행({width})과 다릅니다", idx)
    if not width:
        raise EditError("BAD_CHANGE", f"{what}: 표가 비었습니다", idx)
    if cover:
        raise EditError("BAD_CHANGE", f"{what}: 세로 병합(rowspan)이 표 아래로 넘칩니다", idx)
    return width


def _col_widths(n: int, widths, idx: int) -> list[int]:
    if widths:
        w = [float(x) for x in widths]
        if len(w) != n or min(w) <= 0:
            raise EditError("BAD_CHANGE", f"widths 는 열 수({n})만큼의 양수여야 합니다", idx)
    else:
        w = [1.0] * n
    tot = sum(w)
    out = [int(TABLE_WIDTH * x / tot) for x in w]
    out[-1] += TABLE_WIDTH - sum(out)
    return out


def table_markup(head: list, rows: list, widths=None, unit: str = "", eol: str = "\r\n", idx: int = 0) -> str:
    head = [list(r or []) for r in (head or [])]
    rows = [list(r or []) for r in (rows or [])]
    n = _grid_width(head + rows, idx, "표 만들기")
    cols = _col_widths(n, widths, idx)
    out = []
    if unit.strip():
        out += [f'<TABLE BORDER="0" WIDTH="{TABLE_WIDTH + 4}" ACLASS="NORMAL" AFIXTABLE="N">', "",
                f'<COLGROUP WIDTH="{TABLE_WIDTH + 4}">', f'<COL WIDTH="{TABLE_WIDTH + 4}"></COL>', "</COLGROUP>", "",
                "<TBODY>", "", '<TR ACOPY="Y" ADELETE="Y" HEIGHT="30">',
                f'<TD WIDTH="{TABLE_WIDTH - 5}" ALIGN="RIGHT" HEIGHT="23">{_esc_cell(unit.strip())}</TD>',
                "</TR>", "</TBODY>", "</TABLE>", ""]
    out += [f'<TABLE BORDER="1" WIDTH="{TABLE_WIDTH}" ACLASS="NORMAL" AFIXTABLE="N">', "",
            f'<COLGROUP WIDTH="{TABLE_WIDTH}">', *[f'<COL WIDTH="{w}"></COL>' for w in cols], "</COLGROUP>", ""]

    def section(tag: str, body: list, cell: str) -> None:
        if not body:
            return
        out.extend([f"<{tag}>", ""])
        cover: dict[int, int] = {}
        for row in body:
            out.append('<TR ACOPY="Y" ADELETE="Y" HEIGHT="30">')
            col = 0
            for c in row:
                while cover.get(col, 0) > 0:
                    col += 1
                txt, cs, rs = _cell_spec(c)
                w = sum(cols[col:col + cs]) - 9
                attrs = ""
                if cs > 1:
                    attrs += f' COLSPAN="{cs}"'
                if rs > 1:
                    attrs += f' ROWSPAN="{rs}"'
                    for k in range(cs):
                        cover[col + k] = rs
                if cell == "TH":
                    attrs += ' ACOPYCOL="Y" ADELETECOL="Y" AMOVECOL="N"'
                elif _NUM_CELL_RE.match(txt.strip()):
                    attrs += ' ALIGN="RIGHT"'
                out.append(f'<{cell}{attrs} VALIGN="MIDDLE" WIDTH="{w}" HEIGHT="{23 * rs + 7 * (rs - 1)}">{_esc_cell(txt)}</{cell}>')
                col += cs
            out.append("</TR>")
            for k in list(cover):
                cover[k] -= 1
                if cover[k] <= 0:
                    del cover[k]
            out.append("")
        out[-1:] = [f"</{tag}>", ""]

    section("THEAD", head, "TH")
    section("TBODY", rows, "TD")
    out.append("</TABLE>")
    return eol.join(out)


def _apply_add_table(text: str, ch: dict, idx: int) -> str:
    if ch.get("after") is None:
        raise EditError("BAD_CHANGE", "add_table 에는 after(앞 문단 번호)와 expect(그 문단의 글자)가 필요합니다", idx)
    if not ch.get("rows") and not ch.get("head"):
        raise EditError("BAD_CHANGE", "add_table 의 head·rows 가 비었습니다", idx)
    be, rec = _para_at(text, int(ch.get("after")), ch.get("expect"), idx, "표 추가")
    eol = "\r\n" if "\r\n" in text else "\n"
    tbl = table_markup(ch.get("head") or [], ch.get("rows") or [], ch.get("widths"), str(ch.get("unit") or ""), eol, idx)
    return text[:rec["end"]] + eol + eol + tbl + text[rec["end"]:]


def _apply_para_to_table(text: str, ch: dict, idx: int) -> str:
    if ch.get("first") is None or ch.get("last") is None:
        raise EditError("BAD_CHANGE", "para_to_table 에는 first·last(문단 번호)와 expect(first 문단의 글자)가 필요합니다", idx)
    a, b = int(ch.get("first")), int(ch.get("last"))
    if b < a:
        raise EditError("BAD_CHANGE", "para_to_table: last 가 first 보다 앞입니다", idx)
    be, first = _para_at(text, a, ch.get("expect"), idx, "문단을 표로")
    paras = be.scan_paragraphs(text)
    recs = [p for p in paras if a <= p["index"] <= b] if paras and "index" in paras[0] else paras[a:b + 1]
    if len(recs) != b - a + 1:
        raise EditError("LOCATOR_NOT_FOUND", f"문단 p{a}~p{b} 를 찾지 못했습니다", idx)
    notes = note_ranges(text)
    sep = str(ch.get("sep") or "|")
    lines = []
    for k, rec in enumerate(recs):
        inner = text[rec["inner_start"]:rec["inner_end"]] if not rec.get("self_closing") else ""
        if _PARA_KEEP_RE.search(inner) or _in_note(notes, rec["start"]):
            raise EditError("BAD_CHANGE", f"문단 p{a + k}: 단위서식 자리·그림·상호참조·기재상의 주의가 든 문단은 표로 바꾸지 않습니다", idx)
        plain = be.paragraph_plain(inner)
        if sep not in plain:
            raise EditError("BAD_CHANGE", f"문단 p{a + k} 에 구분자 '{sep}' 가 없습니다", idx)
        lines.append([c.strip() for c in plain.strip().strip(sep).split(sep)])
    for k in range(1, len(recs)):
        gap = text[recs[k - 1]["end"]:recs[k]["start"]]
        if gap.strip():
            raise EditError("BAD_CHANGE", f"문단 p{a + k - 1} 와 p{a + k} 사이에 다른 내용이 있습니다(표·단위서식 등). 연속 문단만 바꿉니다", idx)
    hr = int(ch.get("head_rows", 1))
    eol = "\r\n" if "\r\n" in text else "\n"
    tbl = table_markup(lines[:hr], lines[hr:], ch.get("widths"), str(ch.get("unit") or ""), eol, idx)
    return text[:recs[0]["start"]] + tbl + text[recs[-1]["end"]:]


def _apply_repeat(dc, fm, text: str, ch: dict, idx: int) -> str:
    fields = dc.scan_fields(text)
    _, _, gmeta = dc.repeat_map(text, fields)
    gid = int(ch.get("group"))
    g = gmeta.get(gid)
    if not g:
        raise EditError("LOCATOR_NOT_FOUND", f"반복 그룹 {gid} 없음", idx)
    rows = ch.get("rows") or []
    if not rows:
        raise EditError("BAD_CHANGE", "rows 가 비었습니다", idx)
    clones = []
    for r in rows:
        rec = [(c, dc.escape(fm.encode_value(str(r.get(c) if r.get(c) is not None else ""))), None)
               for c in g["sig"]]
        clones.append(dc.fill_tr_template(g["template"], rec))
    generic = "9" * 14
    codes = set(re.findall(r'ACODE="(\d{14})"', g["template"]))
    if codes and codes != {generic}:
        clones = [re.sub(r'ACODE="\d{14}"', f'ACODE="{generic}"', c) for c in clones]
    eol = "\r\n" if "\r\n" in text[:5000] else "\n"
    return text[:g["last_end"]] + "".join(eol + c for c in clones) + text[g["last_end"]:]


def reconcile_backdata(text: str, mapping: dict | None, loader) -> dict | None:
    if not mapping or loader is None:
        return None
    try:
        from core.backdata import impact
    except ImportError:
        return None
    try:
        rows = impact.reconcile(text, mapping, loader=loader)
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"[:160]}
    drift = [{"field": r.get("field"), "record_key": r.get("record_key"),
              "doc": r.get("doc_value"), "backdata": r.get("backdata_value")}
             for r in rows if r.get("status") == "drift"]
    return {"match": sum(1 for r in rows if r.get("status") == "match"),
            "drift": drift,
            "locator_fail": sum(1 for r in rows if r.get("status") == "locator_fail")}


_CELL_ID = re.compile(r"^t(\d+)-r(\d+)-c(\d+)$")


def _normalize_cells(text: str, changes: list[dict]) -> list[dict]:
    need = [i for i, ch in enumerate(changes) if str((ch or {}).get("kind") or "") == "cell"]
    if not need:
        return changes
    tables = None
    out = list(changes)
    for i in need:
        ch = dict(out[i])
        if ch.get("new") is None and ch.get("value") is not None:
            ch["new"] = ch["value"]
        if any(ch.get(k) is None for k in ("table", "row", "col")):
            m = _CELL_ID.match(str(ch.get("cell") or ch.get("cell_id") or "").strip())
            if not m:
                raise EditError("BAD_CHANGE", "표 칸 변경은 table·row·col(격자 좌표) 또는 cell(inspect 의 cell_id, "
                                              "예: t88-r2-c1) 과 new 로 준다", i)
            if tables is None:
                try:
                    from core.codec import dsd_rollover as ro
                except ImportError:
                    import dsd_rollover as ro
                tables = ro.scan_tables(text)
            t, r, c = (int(x) for x in m.groups())
            if t >= len(tables):
                raise EditError("LOCATOR_NOT_FOUND", f"cell {m.group(0)}: 표 {t} 없음", i)
            row = next((x for x in tables[t]["rows"] if x["index"] == r), None)
            if row is None or c >= len(row["cells"]):
                raise EditError("LOCATOR_NOT_FOUND", f"cell {m.group(0)}: 표 {t} 행 {r} 의 {c}번째 칸 없음", i)
            ch.update(table=t, row=r, col=row["cells"][c]["col"])
        out[i] = ch
    return out


def apply(dsd_path: str | Path, changes: list[dict], expect_sha256: str | None = None,
          snapshot: bool = True, mapping: dict | None = None, loader=None,
          strict_backdata: bool = False) -> dict:
    dc, fm, dg, ds = _codec()
    p = Path(dsd_path)
    orig = p.read_bytes()
    before = sha256(orig)
    errors: list[dict] = []
    if expect_sha256 and expect_sha256.lower() != before:
        return {"ok": False, "applied": 0, "sha256": before,
                "errors": [{"code": "BASE_MISMATCH",
                            "message": "문서가 그 사이 바뀌었습니다 — 다시 inspect 하세요"}]}
    info, text, enc = _load(orig)
    text0 = text
    try:
        changes = _normalize_cells(text, list(changes or []))
    except EditError as e:
        return {"ok": False, "applied": 0, "sha256": before,
                "errors": [e.as_dict()]}
    for i, ch in enumerate(changes or []):
        try:
            _encoding_check(ch, i)
        except EditError as e:
            errors.append(e.as_dict())
    if errors:
        return {"ok": False, "applied": 0, "sha256": before, "errors": errors}
    if rollover_mode(p):
        for i, ch in enumerate(changes or []):
            try:
                _rollover_check(text, ch, i)
            except EditError as e:
                errors.append(e.as_dict())
        if errors:
            return {"ok": False, "applied": 0, "sha256": before, "errors": errors}
    runs: list[tuple[str, list[tuple[int, dict]]]] = []
    for i, ch in enumerate(changes or []):
        kind = str(ch.get("kind") or "")
        tag = "fields" if kind == "field" else ("cells" if kind == "cell" else ("texts_all" if (kind == "text" and ch.get("all")) else ""))
        if tag and runs and runs[-1][0] == tag:
            runs[-1][1].append((i, ch))
        else:
            runs.append((tag, [(i, ch)]))
    extras: list[tuple[bytes, bytes]] = []
    for tag, items in runs:
        if not errors and tag == "fields" and len(items) > 1:
            try:
                text = _apply_fields(dc, fm, text, items)
            except EditError as e:
                errors.append(e.as_dict())
            continue
        if not errors and tag == "cells" and len(items) > 1:
            try:
                text = _apply_cells(dc, text, items)
            except EditError as e:
                errors.append(e.as_dict())
            continue
        if not errors and tag == "texts_all" and len(items) > 1:
            try:
                text = _apply_texts_all(dc, text, items)
            except EditError as e:
                errors.append(e.as_dict())
            continue
        for i, ch in items:
            text = _apply_one(dc, fm, text, ch, i, errors, extras)
    if errors:
        return {"ok": False, "applied": 0, "sha256": before, "errors": errors}
    if _notes_of(text) != _notes_of(text0):
        return {"ok": False, "applied": 0, "sha256": before,
                "errors": [{"code": "GUIDE_NOTE", "message": GUIDE_NOTE_MSG}]}
    return _finish(dc, fm, dg, ds, p, orig, before, info, text, text0, enc, snapshot,
                   mapping, loader, strict_backdata, changes, extras)


def _apply_one(dc, fm, text: str, ch: dict, i: int, errors: list, extras: list | None = None) -> str:
    kind = str(ch.get("kind") or "")
    if True:
        try:
            if kind == "image":
                text = _apply_image(dc, text, ch, i, extras if extras is not None else [])
            elif kind == "field":
                text = _apply_field(dc, fm, text, ch, i)
            elif kind == "text":
                text = _apply_text(dc, text, ch, i)
            elif kind == "para":
                text = _apply_para(text, ch, i)
            elif kind == "cell":
                text = _apply_cell(dc, text, ch, i)
            elif kind == "repeat":
                text = _apply_repeat(dc, fm, text, ch, i)
            elif kind == "drop_table":
                text = _apply_drop_table(text, ch, i)
            elif kind == "replace_table":
                text = _apply_replace_table(text, ch, i)
            elif kind == "add_row":
                text = _apply_add_row(text, ch, i)
            elif kind == "drop_row":
                text = _apply_drop_row(text, ch, i)
            elif kind == "add_col":
                text = _apply_add_col(text, ch, i)
            elif kind == "fin_rows":
                text = _apply_fin_rows(text, ch, i)
            elif kind == "fin_split":
                text = _apply_fin_split(text, ch, i)
            elif kind == "add_para":
                text = _apply_add_para(text, ch, i)
            elif kind == "drop_para":
                text = _apply_drop_para(text, ch, i)
            elif kind == "unit":
                text = _apply_unit(text, ch, i)
            elif kind == "add_table":
                text = _apply_add_table(text, ch, i)
            elif kind == "para_to_table":
                text = _apply_para_to_table(text, ch, i)
            elif kind == "normalize":
                pass
            else:
                raise EditError("BAD_CHANGE", f"모르는 kind: {kind}", i)
        except EditError as e:
            errors.append(e.as_dict())
    return text


_TAGTOK_RE = re.compile(r"<(/?)([A-Za-z][A-Za-z0-9]*)")


def _in_field(text: str, pos: int) -> bool:
    i = text.rfind("<", 0, pos)
    return i >= 0 and text[i + 1:i + 3] in ("TE", "TU") and text[i + 3:i + 4] in (" ", ">")


def _tag_balanced(new: str) -> bool:
    from collections import Counter
    cn = Counter(_TAGTOK_RE.findall(new))
    return all(cn[("", n)] == cn[("/", n)] for _, n in cn)


def _tag_stream_ok(old: str, new: str) -> bool:
    from collections import Counter
    co, cn = Counter(_TAGTOK_RE.findall(old)), Counter(_TAGTOK_RE.findall(new))
    names = {n for _, n in co} | {n for _, n in cn}
    for n in names:
        if cn[("", n)] != cn[("/", n)] and co[("", n)] == co[("/", n)]:
            return False
        if cn[("", n)] < co[("", n)]:
            return False
    return True


def _needs_tidy(orig: bytes) -> bool:
    try:
        from core.codec import dsd_meta
        return any(("BOM" in m) or ("FILE-INFO size" in m) or ("문서 문법 오류" in m)
                   for m in dsd_meta.check_openable(orig))
    except Exception:
        return False


SNAPSHOT_KEEP = 20


def _prune_snapshots(p: Path, keep: int = SNAPSHOT_KEEP) -> int:
    baks = sorted((b for b in p.parent.glob(f".{p.stem}.*.bak{p.suffix}")
                   if not b.name.endswith(f".day.bak{p.suffix}")), key=lambda x: x.name)
    gone = 0
    for old in baks[:max(0, len(baks) - (keep - 1))]:
        try:
            old.unlink()
            gone += 1
        except OSError:
            pass
    return gone


def _finish(dc, fm, dg, ds, p, orig, before, info, text, text0, enc, snapshot,
            mapping, loader, strict_backdata, changes, extras: list | None = None) -> dict:
    if text == text0 and not _needs_tidy(orig):
        return {"ok": True, "applied": 0, "sha256": before, "errors": [],
                "note": "바뀐 것이 없습니다"}
    try:
        new_bytes = text.encode("cp949" if enc.lower() in ("euc-kr", "cp949") else enc)
    except UnicodeEncodeError as e:
        return {"ok": False, "applied": 0, "sha256": before,
                "errors": [{"code": "ENCODING", "message": f"선언 인코딩으로 표현 불가한 글자: {e}"}]}
    from xml.dom import minidom
    try:
        minidom.parseString(new_bytes)
    except Exception as e:
        _amp = re.compile(rb"&(?!#?\w+;)")
        try:
            minidom.parseString(_amp.sub(b"&amp;", new_bytes))
        except Exception as e2:
            orig_ok = True
            try:
                minidom.parseString(_amp.sub(b"&amp;", text0.encode(new_bytes and enc)))
            except Exception:
                orig_ok = False
            structural = any(str((c or {}).get("kind") or "") in _STRUCT_KINDS for c in (changes or []))
            if orig_ok or not (_tag_balanced(text) if structural else _tag_stream_ok(text0, text)):
                return {"ok": False, "applied": 0, "sha256": before,
                        "errors": [{"code": "NOT_WELL_FORMED", "message": str(e2)[:200]}]}
    from core.codec import dsd_editor_checks as _ec
    _key = lambda ps: {(x["code"], x["id"]) for x in ps}
    open0, open1 = _ec.problems(text0), _ec.problems(text)
    fresh = [x for x in open1 if (x["code"], x["id"]) not in _key(open0)]
    if fresh:
        return {"ok": False, "applied": 0, "sha256": before, "editor_open": open1,
                "errors": [{"code": "EDITOR_OPEN", "message": " / ".join(x["message"] for x in fresh)[:400]}]}
    bd = reconcile_backdata(text, mapping, loader)
    if strict_backdata and bd and bd.get("drift"):
        return {"ok": False, "applied": 0, "sha256": before, "backdata": bd,
                "errors": [{"code": "BACKDATA_DRIFT",
                            "message": f"백데이터 정본과 다른 값 {len(bd['drift'])}건"}]}
    out = ds.splice_contents(orig, new_bytes, contents_name=info["contents_name"])
    if extras:
        try:
            out = ds.add_entries(out, extras)
        except ValueError as e:
            return {"ok": False, "applied": 0, "sha256": before,
                    "errors": [{"code": "IMAGE_ENTRY", "message": str(e)[:200]}]}
    guard = dg.audit(orig, out)
    if not guard["ok"]:
        return {"ok": False, "applied": 0, "sha256": before, "guard": guard,
                "errors": [{"code": "GUARD", "message": " / ".join(guard["hard"])[:300]}]}
    xsd = {"status": "skipped"}
    try:
        from core.revision import dsd_revision
        xsd = dsd_revision._xsd_check(info["contents"], new_bytes)
        if xsd.get("status") == "fail":
            return {"ok": False, "applied": 0, "sha256": before, "xsd": xsd,
                    "errors": [{"code": "XSD", "message": str(xsd)[:300]}]}
    except Exception:
        pass
    if sha256(p.read_bytes()) != before:
        return {"ok": False, "applied": 0, "sha256": before,
                "errors": [{"code": "BASE_MISMATCH", "message": "검증 중 문서가 바뀌었습니다. 다시 읽어 주세요."}]}
    snap = ""
    if snapshot:
        sp = p.with_name(f".{p.stem}.{time.strftime('%Y%m%dT%H%M%S')}.bak{p.suffix}")
        _prune_snapshots(p, keep=SNAPSHOT_KEEP)
        try:
            sp.write_bytes(orig)
            snap = sp.name
        except OSError:
            snap = ""
    try:
        from core import fsatomic
        fsatomic.write_bytes(p, out)
    except ImportError:
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_bytes(out)
        os.replace(tmp, p)
    res = {"ok": True, "applied": len(changes), "sha256": sha256(out), "sha256_before": before,
           "snapshot": snap, "guard": guard, "xsd": xsd, "errors": []}
    try:
        from core.codec import dsd_checks as _ck
        ar = _ck.arithmetic(text)
        vo = _ck.volatility(text)
        po = _ck.pair_order(text)
        res["checks"] = {"arithmetic_n": len(ar), "arithmetic": ar[:10],
                         "volatility_n": len(vo), "volatility": vo[:10],
                         "pair_order_n": len(po), "pair_order": po[:10]}
    except Exception:
        pass
    fin_reports = [c.pop("_finance") for c in (changes or []) if isinstance(c, dict) and c.get("_finance")]
    if fin_reports:
        res["finance"] = {"rows_added": sum(r.get("rows_added", 0) for r in fin_reports),
                          "codes_available": all(r.get("codes_available", True) for r in fin_reports),
                          "nonstandard": sorted({n for r in fin_reports for n in r.get("unmapped", [])})[:60]}
    if open1:
        res["editor_open"] = open1
    if bd is not None:
        res["backdata"] = bd
    return res

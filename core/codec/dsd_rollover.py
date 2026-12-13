from __future__ import annotations

import re

DEFAULT_GROUPS = ("table_shift", "pair_shift", "block_shift", "period_labels", "period_fields", "narrative_numbers")
PLACEHOLDER_NUMBER = "[[*****]]"

_TABLE_RE = re.compile(r"<TABLE(?=[\s>]).*?</TABLE>", re.S)
_TR_RE = re.compile(r"<TR\b[^>]*>.*?</TR>", re.S)
_CELL_RE = re.compile(r"<(TD|TH|TE|TU)\b([^>]*)>(.*?)</\1>", re.S)
_SPAN_RE = re.compile(r'\b(ROWSPAN|COLSPAN)="(\d+)"')
_TAG_RE = re.compile(r"<[^>]+>")
_PERIOD_HDR_RE = re.compile(
    r"^\s*(?:제\s*(\d{1,3})\s*기|(당기|전기|전전기))\s*(?:말)?\s*"
    r"(?:\(?\s*(?:20\d{2})\s*(?:년|\.\s*\d{1,2}\s*\.\s*\d{1,2}|\.\s*\d{1,2})?\s*(?:말)?\s*\)?)?\s*$")
_FISCAL_RE = re.compile(r"제\s*(\d{1,3})\s*(?:\(\s*(?:당|전|전전)\s*\)\s*)?기")
_YEAR_RE = re.compile(r"(?<!\d)(20\d{2})(?=\s*[.년\-/]|\s*$|\s*\))")
_RANK = {"당기": 0, "전기": 1, "전전기": 2}
_PERIOD_CODES = frozenset({"PERIODFROM", "PERIODTO", "RPT_REF_DT", "BAS_DT", "STD_DT"})
_INNER_TAGS = ("<INSERTION", "<IMG", "<P", "<TABLE", "<BR")


def plain(inner: str) -> str:
    return _TAG_RE.sub("", inner).replace("&amp;cr;", " ").replace("&cr;", " ").strip()


_YEAR_TAIL = r"(?:\(?20\d{2}(?:[년.\-/]\d{0,2}){0,2}[년.]?말?\)?)?"
_WORDS = r"(당기|전기|전전기|당분기|전분기|당반기|전반기)"
_QTR = r"(?:\d?\s*(?:분기|반기))?"
_HDR_FISCAL_RE = re.compile(r"^제(\d{1,3})(?:\((당|전|전전)\))?기" + _QTR + r"(?:말)?(?:\(" + _WORDS + r"(?:말)?\))?" + _YEAR_TAIL + "$")
_HDR_WORD_RE = re.compile(r"^" + _WORDS + r"(?:말)?(?:\(제(\d{1,3})기" + _QTR + r"(?:말)?\))?" + _YEAR_TAIL + "$")
_NUMERIC_RE = re.compile(r"^[\d,.\-()△▲\s%]*$")
_PAIR_LABEL_RE = re.compile(r"[<〈(\[]?\s*" + _WORDS + r"\s*(말)?\s*[>〉)\]]?\s*$")
_BLOCK_RE = re.compile(r"(전전기|전분기|전반기|전기|당분기|당반기|당기)\s*(초|말)?")
_FIRST_COL_PERIOD_RE = re.compile(r"(?:당|전|전전)(?:분기|반기|기)(?:초|말)")


def canon_word(word: str) -> str:
    return re.sub(r"(분|반)기$", "기", word or "")


def is_quarterly(text: str) -> bool:
    return bool(re.search(r"분기|반기", text or ""))


def period_mismatch(cur_text: str, prev_text: str) -> bool:
    return is_quarterly(cur_text) and not is_quarterly(prev_text)


def parse_period_head(text: str):
    s = re.sub(r"\s+", "", text or "")
    m = _HDR_FISCAL_RE.match(s)
    if m:
        word = m.group(2) or m.group(3)
        if word and not word.endswith("기"):
            word += "기"
        return int(m.group(1)), (canon_word(word) if word else None)
    m = _HDR_WORD_RE.match(s)
    if m:
        return (int(m.group(2)) if m.group(2) else None), canon_word(m.group(1))
    return None


def numeric_like(text: str) -> bool:
    return bool(_NUMERIC_RE.match(text or ""))


def _unescape(s: str) -> str:
    return s.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")


def scan_tables(text: str) -> list[dict]:
    tables = []
    for ti, tm in enumerate(_TABLE_RE.finditer(text)):
        t = tm.group(0)
        base = tm.start()
        thead_end = t.find("</THEAD>")
        rows = []
        carry: dict[int, int] = {}
        for ri, rm in enumerate(_TR_RE.finditer(t)):
            r = rm.group(0)
            cells = []
            col = 0
            for cm in _CELL_RE.finditer(r):
                while carry.get(col, 0) > 0:
                    col += 1
                tag, attrs, inner = cm.group(1), cm.group(2), cm.group(3)
                rs = cs = 1
                for k, v in _SPAN_RE.findall(attrs):
                    if k == "ROWSPAN":
                        rs = int(v)
                    else:
                        cs = int(v)
                istart = base + rm.start() + cm.start(3)
                cells.append({"row": ri, "col": col, "tag": tag, "colspan": cs, "rowspan": rs,
                              "start": istart, "end": istart + len(inner),
                              "inner": inner, "text": plain(inner)})
                if rs > 1:
                    for c in range(col, col + cs):
                        carry[c] = rs - 1
                col += cs
            for c in list(carry):
                if carry[c] > 0 and not any(x["col"] <= c < x["col"] + x["colspan"] for x in cells):
                    carry[c] -= 1
            rows.append({"index": ri, "cells": cells,
                         "section": "thead" if (thead_end > 0 and rm.start() < thead_end) else "tbody"})
        tables.append({"index": ti, "start": base, "end": tm.end(), "rows": rows})
    return tables


def period_columns(table: dict) -> tuple[list[dict], str]:
    heads = [r for r in table["rows"] if r["section"] == "thead"] or table["rows"][:1]
    groups = []
    for r in heads:
        for c in r["cells"]:
            got = parse_period_head(c["text"])
            if not got:
                continue
            n, word = got
            groups.append({"fiscal": n, "word": word,
                           "cols": list(range(c["col"], c["col"] + c["colspan"])), "cell": c})
    if len(groups) == 1 and groups[0]["word"] in ("당기", "전기"):
        return [], "단일 기간 표(당기 표와 전기 표가 따로) — 표 사이 복사는 판단 대상"
    if len(groups) < 2:
        return [], "기간 열 2개 미만"
    if any(g["fiscal"] is not None for g in groups) and any(g["fiscal"] is None for g in groups):
        return [], "제N기와 당기/전기 표기가 섞임"
    if groups[0]["fiscal"] is not None:
        groups.sort(key=lambda g: -g["fiscal"])
        for i, g in enumerate(groups):
            g["rank"] = i
        ns = [g["fiscal"] for g in groups]
        if any(ns[i] - ns[i + 1] != 1 for i in range(len(ns) - 1)):
            return [], f"기수가 연속이 아님 {ns}"
    else:
        for g in groups:
            g["rank"] = _RANK[g["word"]]
        if sorted(g["rank"] for g in groups) != list(range(len(groups))):
            return [], "당기/전기 순서가 불완전"
        groups.sort(key=lambda g: g["rank"])
    widths = {len(g["cols"]) for g in groups}
    if len(widths) != 1:
        return [], "기간 열 폭이 서로 다름"
    return groups, ""


def infer_fiscal(text: str) -> int | None:
    cnt: dict[int, int] = {}
    for m in _FISCAL_RE.finditer(text):
        n = int(m.group(1))
        cnt[n] = cnt.get(n, 0) + 1
    if not cnt:
        return None
    top = sorted(cnt.items(), key=lambda kv: -kv[1])[:3]
    return max(n for n, _ in top)


def _shift_years(s: str, cur_year: int, delta: int) -> str:
    def rep(m):
        y = int(m.group(1))
        if cur_year - 2 <= y <= cur_year + 1:
            return str(y + delta)
        return m.group(1)
    return _YEAR_RE.sub(rep, s)


def propose(text: str, fields: list[dict], doc_code: str = "", delta: int = 1,
            fiscal: int | None = None) -> dict:
    cur = fiscal if fiscal is not None else infer_fiscal(text)
    cur_year = None
    for f in fields:
        if f["locator"]["code"] in ("PERIODTO", "RPT_REF_DT", "PERIODFROM") and f.get("value"):
            m = re.search(r"(20\d{2})", f["value"])
            if m:
                cur_year = int(m.group(1))
                break
    if cur_year is None:
        ys: dict[int, int] = {}
        for m in _YEAR_RE.finditer(text):
            ys[int(m.group(1))] = ys.get(int(m.group(1)), 0) + 1
        cur_year = max(ys, key=ys.get) if ys else None
    out: dict = {"fiscal": cur, "fiscal_new": (cur + delta) if cur is not None else None,
                 "year": cur_year, "year_new": (cur_year + delta) if cur_year else None,
                 "groups": {"period_labels": [], "period_fields": [], "table_shift": [],
                            "pair_shift": [], "block_shift": [], "narrative_numbers": [],
                            "year_texts": [], "date_fields": [], "year_texts_old": []},
                 "review": [], "stats": {}}
    g = out["groups"]
    if cur is not None:
        seen = {}
        for m in _FISCAL_RE.finditer(text):
            n = int(m.group(1))
            if cur - 3 <= n <= cur + 1:
                seen.setdefault(m.group(0), n)
        for tok, n in sorted(seen.items(), key=lambda kv: -kv[1]):
            new = re.sub(r"\d+", str(n + delta), tok, count=1)
            g["period_labels"].append({"kind": "text", "expect": tok, "new": new, "all": True})
    if cur_year:
        for f in fields:
            v = f.get("value") or ""
            m = re.search(r"(20\d{2})", v)
            if not m:
                continue
            code = f["locator"]["code"]
            y = int(m.group(1))
            if code in _PERIOD_CODES:
                nv = _shift_years(v, cur_year, delta)
                dst = "period_fields"
            elif y in (cur_year, cur_year + 1):
                nv = _shift_years(v, cur_year, delta)
                dst = "date_fields"
            else:
                continue
            if nv != v:
                g[dst].append({"kind": "field", "code": code, "occ": f["locator"]["occ"],
                               "expect": v, "value": nv})
    tables = scan_tables(text)
    pos2field = _fields_by_pos(text)
    if cur_year:
        for t in tables:
            cover = 'ACLASS="COVER"' in text[t["start"]:text.find(">", t["start"]) + 1]
            for r in t['rows']:
                for c in r['cells']:
                    if c['col'] == 0 and _FIRST_COL_PERIOD_RE.search(_match_label(c['text'])) and '<' not in c['inner']:
                        shifted = _shift_years(c['text'], cur_year, delta)
                        if shifted != c['text']:
                            g['period_fields'].append(_cell_change(t['index'], r['index'], c, shifted, pos2field))
                    elif cover and c['tag'] in ('TD', 'TH') and '<' not in c['inner'] and _YEAR_RE.search(c['text']):
                        shifted = _shift_years(c['text'], cur_year, delta)
                        if shifted != c['text']:
                            g['period_fields'].append(_cell_change(t['index'], r['index'], c, shifted, pos2field))
    n_ok = n_rev = 0
    handled: set[int] = set()
    g["pair_shift"], g["block_shift"] = [], []
    blanked_values: set[str] = set()
    for a, b in paired_tables(text, tables):
        la, lb = a.get("label") or "당기", b.get("label") or "전기"
        a_whole, b_whole = text[a["start"]:a["end"]], text[b["start"]:b["end"]]
        has_fields = bool(re.search(r"<T[EU]\b", a_whole + b_whole))
        expect = next((c["text"] for r in a["rows"] for c in r["cells"] if c["text"].strip()), "")[:30]
        for r in a["rows"]:
            if r["section"] == "tbody":
                blanked_values.update(c["text"] for c in r["cells"] if c["col"] > 0 and c["text"] and numeric_like(c["text"]))
        if not has_fields and expect:
            if not period_mismatch(la, lb):
                g["pair_shift"].append({"kind": "replace_table", "table": b["index"], "from_table": a["index"],
                                        "mode": "copy", "expect": expect})
            else:
                out["review"].append({"table": b["index"],
                                      "reason": f"({lb}) 표는 직전 사업보고서 값으로 채울 것 · ({la}) 표 {a['index']} 값은 옮기지 않고 비움",
                                      "head": _head_preview(b)})
            g["pair_shift"].append({"kind": "replace_table", "table": a["index"], "from_table": a["index"],
                                    "mode": "blank", "carry_opening": True, "expect": expect})
            handled.update({a["index"], b["index"]})
            n_ok += 1
            continue
        if period_mismatch(la, lb):
            ch = _blank_table(a, pos2field)
            g["pair_shift"].extend(ch)
            handled.update({a["index"], b["index"]})
            n_ok += 1
            out["review"].append({"table": b["index"],
                                  "reason": f"({lb}) 표는 직전 사업보고서 값으로 채울 것 · ({la}) 표 {a['index']} 값은 옮기지 않고 비움",
                                  "head": _head_preview(b)})
            continue
        ch, skipped = _shift_pair(a, b, pos2field)
        if ch:
            g["pair_shift"].extend(ch)
            handled.update({a["index"], b["index"]})
            n_ok += 1
            if skipped:
                out["review"].append({"table": a["index"], "reason": f"짝 표 {b['index']} 로 옮김(입력필드 표) · 행 이름이 안 맞는 {skipped}행은 두다",
                                      "head": _head_preview(a)})
        else:
            handled.update({a["index"], b["index"]})
            n_rev += 1
            out["review"].append({"table": a["index"],
                                  "reason": f"짝 표 {b['index']} 와 열 구성이 달라 옮기지 않음(입력필드 표) · 값은 직접 옮기고 표 자리는 그대로(({la}) 위 · ({lb}) 아래)",
                                  "head": _head_preview(a)})
    for t in tables:
        if t["index"] in handled:
            continue
        groups, why = period_columns(t)
        if not groups:
            ch, note = _shift_blocks(t, pos2field)
            if ch:
                g["block_shift"].extend(ch)
                handled.add(t["index"])
                n_ok += 1
                if note:
                    out["review"].append({"table": t["index"], "reason": note, "head": _head_preview(t)})
                continue
            if note:
                out["review"].append({"table": t["index"], "reason": note, "head": _head_preview(t)})
                n_rev += 1
                continue
            if why != "기간 열 2개 미만":
                out["review"].append({"table": t["index"], "reason": why, "head": _head_preview(t)})
                n_rev += 1
            else:
                nums = sum(1 for r in t["rows"] if r["section"] == "tbody" for c in r["cells"]
                           if c["col"] > 0 and c["text"] and numeric_like(c["text"]) and "<" not in c["inner"])
                if nums:
                    out["review"].append({"table": t["index"], "reason": f"기간 구분 없음 · 숫자 칸 {nums}개(직접 판단)",
                                          "head": _head_preview(t)})
                    n_rev += 1
            continue
        col_of_rank = {gg["rank"]: gg["cols"] for gg in groups}
        head_of_rank = {gg["rank"]: gg["cell"]["text"] for gg in groups}
        mismatch = period_mismatch(head_of_rank.get(0, ""), head_of_rank.get(1, ""))
        body = [r for r in t["rows"] if r["section"] == "tbody"]
        changes = []
        skipped = 0
        for r in body:
            by_col = {}
            for c in r["cells"]:
                for cc in range(c["col"], c["col"] + c["colspan"]):
                    by_col[cc] = c
            for rank in sorted(col_of_rank, reverse=True):
                for k, col in enumerate(col_of_rank[rank]):
                    dst = by_col.get(col)
                    if dst is None:
                        continue
                    if dst["col"] != col or dst["colspan"] != 1:
                        skipped += 1
                        continue
                    if "<" in dst["inner"]:
                        skipped += 1
                        continue
                    if rank == 0:
                        new = ""
                        if dst["text"]:
                            blanked_values.add(dst["text"])
                    elif mismatch:
                        continue
                    else:
                        src = by_col.get(col_of_rank[rank - 1][k])
                        if src is None or src is dst or src["colspan"] != 1:
                            continue
                        new = src["text"]
                    if new == dst["text"]:
                        continue
                    changes.append(_cell_change(t["index"], r["index"], dst, new, pos2field,
                                                src if rank else None))
        n_ok += 1
        handled.add(t["index"])
        if mismatch:
            out["review"].append({"table": t["index"],
                                  "reason": f"'{_match_label(head_of_rank[1])}' 열은 직전 사업보고서 값으로 채울 것 · '{_match_label(head_of_rank[0])}' 열만 비움",
                                  "head": [gg["cell"]["text"] for gg in groups]})
        if skipped:
            out["review"].append({"table": t["index"],
                                  "reason": f"병합·서식 칸 {skipped}개는 옮기지 않음(직접 확인)",
                                  "head": [gg["cell"]["text"] for gg in groups]})
        g["table_shift"].extend(changes)
    try:
        from core.codec import dsd_body_edit as _be
    except ImportError:
        import dsd_body_edit as _be
    big = {v for v in blanked_values if len(re.sub(r"\D", "", v)) >= 4}
    if big:
        num_re = re.compile(r"\d{1,3}(?:,\d{3})+|\d{4,}")
        for i, rec in enumerate(_be.scan_paragraphs(text)):
            inner = text[rec["inner_start"]:rec["inner_end"]]
            plain = _be.paragraph_plain(inner)
            hits = [m for m in num_re.finditer(plain) if m.group(0) in big
                    and not re.match(r"\s*(년|월|일|기)", plain[m.end():m.end() + 2])]
            if not hits:
                continue
            if "<" in inner:
                out["review"].append({"table": -1, "reason": f"문단 p{i}: 당기 숫자 {hits[0].group(0)} 를 토큰으로 바꿀 것(서식 태그가 있어 직접 처리)",
                                      "head": [plain[:60]]})
                continue
            new = plain
            for m in reversed(hits):
                new = new[:m.start()] + PLACEHOLDER_NUMBER + new[m.end():]
            g["narrative_numbers"].append({"kind": "para", "index": i, "expect": plain, "new": new})
    if cur_year:
        seen_tok = {}
        for m in re.finditer(r"(?<![\d,])(20\d{2})(\s*(?:년|\.(?=\s*\d)|-(?=\d)|/(?=\d)))", text):
            tok = m.group(0)
            y = int(m.group(1))
            if cur_year - 2 <= y <= cur_year + 1:
                seen_tok[tok] = str(y + delta) + m.group(2)
        for tok, nt in sorted(seen_tok.items(), key=lambda kv: -int(re.search(r"20\d{2}", kv[0]).group(0))):
            y = int(re.search(r"20\d{2}", tok).group(0))
            dst = "year_texts" if y >= cur_year else "year_texts_old"
            g[dst].append({"kind": "text", "expect": tok, "new": nt, "all": True,
                           "skip_fields": True})
    out["stats"] = {"tables": len(tables), "tables_shifted": n_ok, "tables_review": n_rev,
                    **{k: len(v) for k, v in g.items()}}
    return out


def _fields_by_pos(text: str) -> dict:
    try:
        from core.codec import dsd_codec as dc
    except ImportError:
        import dsd_codec as dc
    return {f["inner_start"]: f for f in dc.scan_fields(text)}


def _head_preview(t: dict) -> list[str]:
    return [c["text"][:20] for c in (t["rows"][0]["cells"] if t["rows"] else [])][:6]


def _cell_change(ti: int, ri: int, dst: dict, new: str, pos2field: dict, src: dict | None = None) -> dict:
    f = pos2field.get(dst["start"]) if dst["tag"] in ("TE", "TU") else None
    if not f:
        return {"kind": "cell", "table": ti, "row": ri, "col": dst["col"], "expect": dst["text"], "new": new}
    ch = {"kind": "field", "code": f["code"], "occ": f["occ"], "expect": dst["text"], "value": new}
    if f["tag"] == "TU":
        sf = pos2field.get(src["start"]) if src is not None else None
        ch["aunitvalue"] = (sf.get("aunitvalue") or "") if (new and sf) else ("" if not new else None)
        if ch["aunitvalue"] is None:
            ch.pop("aunitvalue")
    return ch


def _label_before(text: str, tables: list[dict], i: int) -> str | None:
    t = tables[i]
    lo = tables[i - 1]["end"] if i else max(0, t["start"] - 400)
    seg = _unescape(plain(text[max(lo, t["start"] - 400):t["start"]]))
    m = _PAIR_LABEL_RE.search(seg[-40:])
    return (m.group(1) + (m.group(2) or "")) if m else None


def _single_word(t: dict) -> str | None:
    groups, why = period_columns(t)
    if groups or not why.startswith("단일 기간 표"):
        return None
    for r in ([r for r in t["rows"] if r["section"] == "thead"] or t["rows"][:1]):
        for c in r["cells"]:
            got = parse_period_head(c["text"])
            if got and got[1] in ("당기", "전기"):
                return _match_label(c["text"])
    return None


def label_table(t: dict) -> str | None:
    rows = t["rows"]
    if len(rows) != 1 or not rows[0]["cells"] or len(rows[0]["cells"]) > 2:
        return None
    for c in rows[0]["cells"]:
        m = _PAIR_LABEL_RE.fullmatch(_match_label(c["text"]))
        if m:
            return m.group(1) + (m.group(2) or "")
    return None


def _is_note_table(t: dict) -> bool:
    rows = t["rows"]
    if len(rows) != 1:
        return False
    return not any(c["text"] and re.search(r"\d", c["text"]) and numeric_like(c["text"]) for c in rows[0]["cells"])


def label_word(raw: str | None) -> str | None:
    got = parse_period_head(raw or "")
    return got[1] if got else None


def labelled_tables(text: str, tables: list[dict]) -> list[tuple[dict, str]]:
    out = []
    pending = None
    for i, t in enumerate(tables):
        lt = label_table(t)
        if lt:
            pending = lt
            continue
        if _is_note_table(t):
            continue
        label = pending or _label_before(text, tables, i) or _single_word(t)
        pending = None
        if label and label_word(label) in ("당기", "전기", "전전기"):
            out.append((t, label))
    return out


def paired_tables(text: str, tables: list[dict]) -> list[tuple[dict, dict]]:
    pairs = []
    seq = labelled_tables(text, tables)
    i = 0
    while i + 1 < len(seq):
        (a, la), (b, lb) = seq[i], seq[i + 1]
        if label_word(la) == "당기" and label_word(lb) == "전기":
            ra = [r for r in a["rows"] if r["section"] == "tbody"]
            rb = [r for r in b["rows"] if r["section"] == "tbody"]
            if ra and rb:
                a["label"], b["label"] = la, lb
                pairs.append((a, b))
                i += 2
                continue
        i += 1
    return pairs


def _blank_table(a: dict, pos2field: dict) -> list[dict]:
    out = []
    for r in a["rows"]:
        if r["section"] != "tbody":
            continue
        for c in r["cells"]:
            if c["col"] == 0 or c["colspan"] != 1 or "<" in c["inner"] or not c["text"] or not numeric_like(c["text"]):
                continue
            out.append(_cell_change(a["index"], r["index"], c, "", pos2field))
    return out


def _row_label(r: dict) -> str:
    return next((c["text"] for c in r["cells"] if c["col"] == 0), "")


def _copy_row(ti_a: int, ra: dict, ti_b: int, rb: dict, pos2field: dict) -> list[dict]:
    by_b = {c["col"]: c for c in rb["cells"]}
    out = []
    for ca in ra["cells"]:
        if ca["col"] == 0 or ca["colspan"] != 1 or "<" in ca["inner"] or not numeric_like(ca["text"]):
            continue
        cb = by_b.get(ca["col"])
        if cb is None or cb["colspan"] != 1 or "<" in cb["inner"] or (cb["text"] and not numeric_like(cb["text"])):
            continue
        if cb["text"] != ca["text"]:
            out.append(_cell_change(ti_b, rb["index"], cb, ca["text"], pos2field, ca))
        if ca["text"]:
            out.append(_cell_change(ti_a, ra["index"], ca, "", pos2field))
    return out


def _shift_pair(a: dict, b: dict, pos2field: dict) -> tuple[list[dict], int]:
    ra = [r for r in a["rows"] if r["section"] == "tbody"]
    rb = [r for r in b["rows"] if r["section"] == "tbody"]
    def header(t):
        return [(c['col'], c['colspan'], c['rowspan'], '기간' if parse_period_head(c['text']) else _match_label(c['text']))
                for r in t['rows'] if r['section'] == 'thead' for c in r['cells']]
    if header(a) != header(b):
        return [], len(ra) + len(rb)
    changes = []
    pairs, skipped = _match_rows(ra, rb)
    for x, y in pairs:
        changes.extend(_copy_row(a["index"], x, b["index"], y, pos2field))
    return changes, skipped


def _match_label(text: str) -> str:
    return re.sub(r'\s+', '', text)


def _match_rows(current: list, prior: list, key=None) -> tuple[list, int]:
    key = key or (lambda r: _match_label(_row_label(r)))
    def index(rows):
        result = {}
        for r in rows:
            result.setdefault(key(r), []).append(r)
        return result
    a, b = index(current), index(prior)
    def compatible(x, y):
        shape = lambda r: [(c['col'], c['colspan'], c['rowspan']) for c in r['cells']]
        if shape(x) != shape(y):
            return False
        for ca, cb in zip(x['cells'], y['cells']):
            if ca['col'] > 0 and numeric_like(ca['text']):
                if ca['colspan'] != 1 or ca['rowspan'] != 1 or '<' in ca['inner'] or '<' in cb['inner'] or not numeric_like(cb['text']):
                    return False
        return True
    pairs = [(rs[0], b[k][0]) for k, rs in a.items() if k and len(rs) == 1 and len(b.get(k, [])) == 1
             and compatible(rs[0], b[k][0])]
    return pairs, len(current) + len(prior) - len(pairs) * 2


def _shift_blocks(t: dict, pos2field: dict) -> tuple[list[dict], str]:
    body = [r for r in t["rows"] if r["section"] == "tbody"]
    marks = []
    for r in body:
        m = _BLOCK_RE.search(_row_label(r))
        marks.append(canon_word(m.group(1)) if m else None)
    if "당기" not in marks or "전기" not in marks:
        return [], ""
    first_prev = marks.index("전기")
    first_cur = marks.index("당기")
    if first_prev >= first_cur:
        return [], ""
    prev_rows = body[first_prev:first_cur]
    cur_rows = body[first_cur:]
    cut = next((k for k, m in enumerate(marks[first_cur:]) if m and m not in ("당기",)), None)
    if cut is not None:
        cur_rows = cur_rows[:cut]
    def key(r):
        label = _match_label(_row_label(r))
        m = re.search(r'(?:당|전)(?:분기|반기|기)(초|말)', label)
        return '기간' + m.group(1) if m else label
    pairs, skipped = _match_rows(cur_rows, prev_rows, key)
    changes = []
    for x, y in pairs:
        changes.extend(_copy_row(t["index"], x, t["index"], y, pos2field))
    return changes, (f"전기·당기 대응을 확인하지 못한 행 {skipped}개 · 행 구성 확인 필요" if skipped else "")


def flatten(prop: dict, groups: list[str] | None = None) -> list[dict]:
    order = ["table_shift", "pair_shift", "block_shift", "narrative_numbers", "period_labels", "year_texts",
             "year_texts_old", "period_fields", "date_fields"]
    want = [x for x in order if not groups or x in groups]
    global_dates = [c['expect'] for k in ('year_texts', 'year_texts_old') if k in want
                    for c in prop['groups'].get(k, [])]
    return [c for k in want for c in prop["groups"].get(k, [])
            if not (k == 'period_fields' and c['kind'] == 'cell'
                    and any(tok in c['expect'] for tok in global_dates))]

from __future__ import annotations

import json
import re
from pathlib import Path

_NUM_RE = re.compile(r"^\(?-?[\d,]+(?:\.\d+)?\)?$")
_SUM_LABEL_RE = re.compile(r"^\s*(합\s*계|총\s*계|소\s*계|계|기\s*말(?:\s*잔액)?)\s*$")
_SUB_LABEL_RE = re.compile(r"^\s*(소\s*계|기\s*말(?:\s*잔액)?)\s*$")
VOL_RATIO = 1.0
VOL_REL = 0.05


def to_number(s: str):
    t = (s or "").strip().replace(" ", "")
    if not t or t in ("-", "–", "—", "해당없음", "해당사항없음"):
        return None
    if t.endswith("%"):
        return None
    tri = t.startswith("△")
    if tri:
        t = t[1:]
    if not _NUM_RE.match(t):
        return None
    neg = tri or (t.startswith("(") and t.endswith(")"))
    t = t.strip("()").replace(",", "")
    try:
        v = float(t)
    except ValueError:
        return None
    return -v if neg else v


def _fmt(v: float) -> str:
    if abs(v - round(v)) < 1e-9:
        return f"{int(round(v)):,}"
    return f"{v:,.2f}"


def arithmetic(text: str, tables: list[dict] | None = None) -> list[dict]:
    from core.codec import dsd_rollover as ro
    tables = tables if tables is not None else ro.scan_tables(text)
    out = []
    for t in tables:
        body = [r for r in t["rows"] if r["section"] == "tbody"]
        if len(body) < 3:
            continue
        plain_rows = []
        sub_rows = []
        since_sub = []
        heads = []
        leaves = []
        for r in body:
            cells = sorted(r["cells"], key=lambda c: c["col"])
            if not cells:
                continue
            label_cells = [c for c in cells if to_number(c["text"]) is None and c["text"]]
            label = label_cells[0]["text"] if label_cells else ""
            nums = {c["col"]: to_number(c["text"]) for c in cells}
            if _SUM_LABEL_RE.match(label):
                is_sub = bool(_SUB_LABEL_RE.match(label))
                for col, v in nums.items():
                    if v is None:
                        continue

                    def _sum(rows):
                        xs = [x.get(col) for x in rows]
                        return sum(xs) if xs and all(x is not None for x in xs) else None
                    cand = [c for c in (_sum(plain_rows),) if c is not None]
                    if not is_sub:
                        for c in (_sum(sub_rows), _sum(sub_rows + since_sub) if sub_rows else None,
                                  _sum(heads) if heads and leaves else None,
                                  _sum(leaves) if heads and leaves else None):
                            if c is not None:
                                cand.append(c)
                    if not cand:
                        continue
                    if not any(abs(v - c) <= max(1.0, abs(c) * 1e-6) for c in cand):
                        out.append({"table": t["index"], "row": r["index"], "col": col,
                                    "label": label.strip(), "value": _fmt(v),
                                    "expected": " 또는 ".join(_fmt(c) for c in cand)})
                if is_sub:
                    sub_rows.append(nums)
                    plain_rows, since_sub = [], []
                else:
                    plain_rows, sub_rows, since_sub, heads, leaves = [], [], [], [], []
            else:
                if any(v is not None for v in nums.values()):
                    plain_rows.append(nums)
                    since_sub.append(nums)
                    (heads if any(c["col"] == 0 for c in cells) else leaves).append(nums)
    return out


def volatility(text: str, tables: list[dict] | None = None,
               ratio: float = VOL_RATIO, rel_min: float = VOL_REL) -> list[dict]:
    from core.codec import dsd_rollover as ro
    tables = tables if tables is not None else ro.scan_tables(text)
    out = []
    for t in tables:
        groups, why = ro.period_columns(t)
        if len(groups) < 2:
            continue
        col_of = {g["rank"]: g["cols"] for g in groups}
        if 0 not in col_of or 1 not in col_of:
            continue
        body = [r for r in t["rows"] if r["section"] == "tbody"]
        colmax = {}
        for r in body:
            for c in r["cells"]:
                v = to_number(c["text"])
                if v is not None:
                    colmax[c["col"]] = max(colmax.get(c["col"], 0.0), abs(v))
        for r in body:
            by = {c["col"]: c for c in r["cells"]}
            label = next((c["text"] for c in sorted(r["cells"], key=lambda c: c["col"])
                          if to_number(c["text"]) is None and c["text"]), "")
            for k, c0 in enumerate(col_of[0]):
                c1 = col_of[1][k] if k < len(col_of[1]) else None
                a = to_number(by[c0]["text"]) if c0 in by else None
                b = to_number(by[c1]["text"]) if c1 in by else None
                if a is None or b is None or b == 0:
                    continue
                d = a - b
                floor = max(colmax.get(c0, 0.0), colmax.get(c1, 0.0)) * rel_min
                if abs(d) >= floor and floor > 0 and abs(d) / abs(b) >= ratio:
                    out.append({"table": t["index"], "row": r["index"], "col": c0,
                                "label": label.strip()[:30], "current": _fmt(a), "prior": _fmt(b),
                                "change": f"{d / abs(b) * 100:+.0f}%"})
    return out


def holders(text: str, tables: list[dict] | None = None) -> dict:
    from core.codec import dsd_rollover as ro
    tables = tables if tables is not None else ro.scan_tables(text)
    n = 0
    tabs = set()
    for t in tables:
        groups, _ = ro.period_columns(t)
        if not groups:
            continue
        cols = next((g["cols"] for g in groups if g["rank"] == 0), [])
        for r in t["rows"]:
            if r["section"] != "tbody":
                continue
            for c in r["cells"]:
                if c["col"] in cols and c["colspan"] == 1 and not c["text"] and "<" not in c["inner"]:
                    n += 1
                    tabs.add(t["index"])
    return {"empty_cells": n, "tables": len(tabs)}


PLACEHOLDER_NUMBER = "[[*****]]"
PLACEHOLDER_TEXT = "[[OOOOO]]"
_PLACEHOLDER_RE = re.compile(r"\[\[(\*{3,}|O{3,}|o{3,}|ㅇ{3,})\]\]")
_INSERTED_NOTE_RE = re.compile(r"확인\s*필요|확인\s*요망|검토\s*필요|검토\s*요망|TODO|FIXME|TBD|추후\s*확인"
                               r"|★\s*\[|여부\s*(?:확인|결정)|작성\s*여부|단락\s*검토|확인\s*후\s*기재")


def placeholders(text: str) -> dict:
    plain = re.sub(r"<[^>]+>", " ", text)
    nums = texts = 0
    for m in _PLACEHOLDER_RE.finditer(plain):
        if m.group(1).startswith("*"):
            nums += 1
        else:
            texts += 1
    notes = [m.group(0) for m in _INSERTED_NOTE_RE.finditer(plain)]
    whole = 0
    try:
        from core.codec import dsd_body_edit as be
        for rec in be.scan_paragraphs(text):
            p = be.paragraph_plain(text[rec["inner_start"]:rec["inner_end"]])
            if _PLACEHOLDER_RE.search(p) and not re.sub(r"[\s\W]", "", _PLACEHOLDER_RE.sub("", p)):
                whole += 1
    except Exception:
        pass
    return {"numbers": nums, "texts": texts, "notes": len(notes), "note_samples": notes[:5],
            "whole_paragraphs": whole}


def editor_encoding(text: str) -> list[dict]:
    from core.codec import dsd_direct as dd
    plain = re.sub(r"<[^>]+>", " ", text)
    out = []
    seen = set()
    for i, ch in enumerate(plain):
        if ch in seen or ch.isascii():
            continue
        if dd.editor_unencodable(ch):
            seen.add(ch)
            out.append({"char": ch, "code": f"U+{ord(ch):04X}", "count": plain.count(ch),
                        "context": plain[max(0, i - 30):i + 20].strip()})
    return out


def pair_order(text: str, tables: list[dict] | None = None) -> list[dict]:
    from core.codec import dsd_rollover as ro
    tables = tables if tables is not None else ro.scan_tables(text)
    seq = ro.labelled_tables(text, tables)
    out = []
    for k in range(len(seq) - 1):
        (t0, l0), (t1, l1) = seq[k], seq[k + 1]
        if ro.label_word(l0) != "전기" or ro.label_word(l1) != "당기":
            continue
        if k > 0 and ro.label_word(seq[k - 1][1]) == "당기":
            continue
        out.append({"table": t0["index"], "pair": t1["index"], "label": l0,
                    "reason": f"({l0}) 표 {t0['index']}가 ({l1}) 표 {t1['index']}보다 앞에 있음 · 당기 표가 위, 전기 표가 아래"})
    return out


def readiness(dsd_path: str | Path) -> dict:
    from core.codec import dsd_direct as dd
    p = Path(dsd_path)
    raw = p.read_bytes()
    _, text, _ = dd._load(raw)
    insp = dd.inspect(raw, what="fields")
    fields = insp["fields"]
    empty_fields = [f for f in fields if not (f.get("value") or "").strip()]
    from core.codec import dsd_rollover as ro
    tables = ro.scan_tables(text)
    ar = arithmetic(text, tables)
    vo = volatility(text, tables)
    ho = holders(text, tables)
    po = pair_order(text, tables)
    review = []
    side = p.with_name(f".{p.stem}.rollover.json")
    prop = {}
    if side.is_file():
        try:
            prop = json.loads(side.read_text(encoding="utf-8")) or {}
            review = prop.get("review") or []
        except Exception:
            review = []
    port_parts = []
    pside = p.with_name(f".{p.stem}.port.json")
    if pside.is_file():
        try:
            from core.codec import dsd_port
            port_parts = dsd_port.part_status(text, (json.loads(pside.read_text(encoding="utf-8")) or {}).get("new_parts") or [])
        except Exception:
            port_parts = []
    holder_tokens = len(re.findall(r"XX+|xx+|\(단위\s*:\s*\)", text))
    ph = placeholders(text)
    enc_bad = editor_encoding(text)
    try:
        from core.codec import dsd_meta
        editor_open = dsd_meta.check_openable(raw)
    except Exception:
        editor_open = []
    try:
        from core.codec import dsd_finance as _fin
        fin_crammed = _fin.crammed(text)
        fin_nonstd = _fin.nonstandard(text)
    except Exception:
        fin_crammed, fin_nonstd = [], []
    return {"sha256": insp["sha256"], "doc_code": insp.get("doc_code"),
            "finance_crammed": fin_crammed[:20], "finance_crammed_n": len(fin_crammed),
            "finance_nonstandard": fin_nonstd[:60], "finance_nonstandard_n": len(fin_nonstd),
            "fields_total": len(fields), "fields_empty": len(empty_fields),
            "fields_empty_codes": [f["locator"]["code"] for f in empty_fields[:40]],
            "holders": ho, "template_tokens": holder_tokens,
            "placeholders": ph,
            "editor_encoding": enc_bad,
            "arithmetic": ar[:50], "arithmetic_n": len(ar),
            "volatility": vo[:50], "volatility_n": len(vo),
            "rollover_review": review[:30], "rollover_review_n": len(review),
            "pair_order": po[:30], "pair_order_n": len(po),
            "editor_open": editor_open,
            "port_new_parts": port_parts[:60],
            "port_new_parts_open": sum(1 for x in port_parts if not x.get("filled")),
            "ready": (ho["empty_cells"] == 0 and not ar and holder_tokens == 0
                      and len(review) == 0 and not editor_open and not po
                      and ph["numbers"] == 0 and ph["texts"] == 0 and ph["notes"] == 0
                      and ph.get("whole_paragraphs", 0) == 0 and not enc_bad and not fin_crammed),
            **_rollover_stage(prop, fields, ho, review, editor_open, po)}


def _rollover_stage(prop: dict, fields: list, ho: dict, review: list, editor_open: list,
                    pair_order_items: list | None = None) -> dict:
    if not prop:
        return {"stage": "document"}
    year_new = prop.get("year_new")
    rolled = True
    if year_new:
        tos = [f for f in fields if f["locator"]["code"] in ("PERIODTO", "PERIODFROM")]
        if tos:
            rolled = all(str(year_new) in (f.get("value") or "") for f in tos)
    pending = prop.get("pending_groups") or []
    applied = bool(prop.get("applied_groups"))
    ok = applied and rolled and not editor_open and not review and not pending and not pair_order_items
    return {"stage": "rollover_draft", "rollover_ready": ok,
            "rollover_pending": pending, "rollover_applied": applied,
            "rollover_note": ("이월 초안: 비워 둔 당기 칸 " + str(ho["empty_cells"]) + "개는 정상. "
                              + ("기간 필드·미처리 표가 정리돼 이월은 끝났다. 당기 값 채우기는 다음 일이다."
                                 if ok else "미적용 이월 묶음·기간 필드·미처리 표·짝 표 순서(pair_order)를 확인하세요."))}

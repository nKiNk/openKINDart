from __future__ import annotations

import re
from pathlib import Path


def _norm(s: str) -> str:
    return re.sub(r"[\s()\[\]·,]+", "", str(s or ""))


def _ledger_index(wb) -> dict:
    from core.codec import dsd_codec as dc
    if dc.BACKDATA_SHEET not in wb.sheetnames:
        return {}
    ws = wb[dc.BACKDATA_SHEET]
    out = {}
    for r in range(2, ws.max_row + 1):
        rk = str(ws.cell(r, 1).value or "")
        mid = str(ws.cell(r, 8).value or "")
        if not rk:
            continue
        out.setdefault(_norm(rk), rk)
        if mid:
            out.setdefault(_norm(mid.split(".")[-1]), rk)
    return out


def autolink(wb, placements: list[dict]) -> int:
    idx = _ledger_index(wb)
    if not idx:
        return 0
    n = 0
    for p in placements or []:
        sh = p.get("sheet")
        if sh not in wb.sheetnames:
            continue
        rk = idx.get(_norm(p.get("label")))
        if not rk:
            continue
        cell = wb[sh].cell(int(p["row"]), int(p["col"]))
        orig = cell.value
        if isinstance(orig, str) and orig.startswith("="):
            continue
        fallback = orig if orig not in (None, "") else '""'
        cell.value = (f'=IFERROR(INDEX(_백데이터!C:C,MATCH("{rk}",_백데이터!A:A,0)),'
                      f'{fallback})')
        n += 1
    return n


def fill_bound_fields(wb, mapping: dict, loader) -> int:
    from core.backdata import impact
    n = 0
    cache: dict = {}
    for rule in (mapping or {}).values():
        b = (rule or {}).get("binding") or {}
        cell = str((rule or {}).get("cell") or "")
        if not b or "!" not in cell:
            continue
        sh, addr = cell.split("!", 1)
        if sh not in wb.sheetnames:
            continue
        try:
            tgt = wb[sh][addr]
        except Exception:
            continue
        if tgt.value not in (None, ""):
            continue
        ds = str(b.get("dataset") or "")
        if ds not in cache:
            try:
                cache[ds] = impact._yaml_load(loader(ds) or "") or {}
            except Exception:
                cache[ds] = {}
        rec = (cache[ds].get("records") or {}).get(str(b.get("record_key") or ""), {})
        f = rec.get(str(b.get("field") or "")) if isinstance(rec, dict) else None
        val = f.get("value") if isinstance(f, dict) else f
        if val in (None, ""):
            continue
        tgt.value = str(val)
        n += 1
    return n

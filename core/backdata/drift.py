from __future__ import annotations

import re


def _norm(v) -> str:
    return re.sub(r"[\s,]+", "", str(v if v is not None else ""))


def compare(rows: list[dict], loader) -> list[dict]:
    from core.backdata import impact
    out = []
    cache: dict = {}
    for r in rows or []:
        ds = str(r.get("dataset") or "")
        rk = str(r.get("record_key") or "")
        fd = str(r.get("field") or "")
        if not (ds and rk):
            continue
        if ds not in cache:
            try:
                cache[ds] = impact._yaml_load(loader(ds) or "") or {}
            except Exception:
                cache[ds] = {}
        rec = (cache[ds].get("records") or {}).get(rk)
        f = rec.get(fd) if isinstance(rec, dict) else None
        canon = f.get("value") if isinstance(f, dict) else f
        sheet_v = r.get("값")
        if canon is None:
            state = "missing"
        elif _norm(sheet_v) == _norm(canon):
            state = "match"
        else:
            state = "drift"
        out.append({"record_key": rk, "field": fd, "dataset": ds,
                    "sheet_value": sheet_v, "canon_value": canon, "state": state})
    return out

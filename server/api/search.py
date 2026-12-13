from __future__ import annotations

import json
import re

from fastapi import APIRouter, Query

from core.dart import catalog as _catalog
from core.forms import store, taxonomy

router = APIRouter(prefix="/api/search", tags=["search"])

RULES_PATH = "data/reference/disclosure_rules.json"


def _norm(v: str) -> str:
    return re.sub(r"[\s()\[\]·ㆍ,/\-]", "", str(v or ""))


def _events(want: str, limit: int) -> list[dict]:
    from pathlib import Path
    from core.rules import calendar as cr
    try:
        rules = cr._R if hasattr(cr, "_R") else {}
        evs = rules.get("EVENTS") or []
    except Exception:
        evs = []
    if not evs:
        try:
            root = Path(__file__).resolve().parent.parent.parent
            evs = json.loads((root / RULES_PATH).read_text(encoding="utf-8"))["EVENTS"]
        except Exception:
            return []
    w = _norm(want)
    out = []
    for e in evs:
        hay = _norm(e.get("name")) + _norm(e.get("category")) + "".join(
            _norm(d.get("name")) for d in e.get("disclosures", []))
        if w in hay:
            out.append({"id": e.get("id"), "name": e.get("name"),
                        "category": e.get("category"),
                        "baseLabel": e.get("baseLabel"),
                        "count": len(e.get("disclosures") or [])})
        if len(out) >= limit:
            break
    return out


def _businesses(want: str, limit: int) -> list[dict]:
    w = _norm(want)
    seen: dict = {}
    for it in taxonomy.load():
        biz = it.get("business") or ""
        if not biz:
            continue
        if w in _norm(biz) or w in _norm(it.get("category")):
            e = seen.setdefault(biz, {"name": biz, "category": it.get("category"),
                                      "forms": 0})
            e["forms"] += 1
    return sorted(seen.values(), key=lambda x: -x["forms"])[:limit]


def _forms(want: str, limit: int) -> list[dict]:
    w = _norm(want)
    out: list[dict] = []
    tax = {it.get("code"): it for it in taxonomy.load() if it.get("code")}
    for code, meta in store.krx_index().items():
        name = meta.get("name") or ""
        if w and w not in _norm(name) and w not in code:
            continue
        t = tax.get(code) or {}
        out.append({"code": code, "name": name, "kind": "krx", "held": True,
                    "version": meta.get("version") or "",
                    "business": t.get("business") or "", "category": t.get("category") or ""})
    if _catalog.is_available():
        try:
            codes = json.loads((_catalog.catalog_dir() / "codes.json")
                               .read_text(encoding="utf-8"))
        except Exception:
            codes = {}
        for code, meta in codes.items():
            if meta.get("kind") != "report":
                continue
            name = meta.get("name") or ""
            if w and w not in _norm(name) and w not in code:
                continue
            out.append({"code": code, "name": name, "kind": "dart",
                        "held": store.have("dart", code), "version": "",
                        "business": "", "category": (meta.get("categories") or [""])[0]})
    ev = event_by_code()
    for it in out:
        it["event"] = ev.get(it["code"]) or None
    def rank(x):
        n = _norm(x["name"])
        r = 0 if n == w else (1 if n.startswith(w) else 2)
        return (r, 0 if x.get("event") else 1, x["kind"] != "krx", len(n), x["code"])
    out.sort(key=rank)
    return out[:limit]


@router.get("")
def unified_search(q: str = Query(""), limit: int = Query(40)):
    want = (q or "").strip()
    limit = max(1, min(int(limit or 40), 200))
    if not want:
        return {"ok": True, "query": "", "events": [], "businesses": [], "forms": [],
                "note": "찾을 말을 입력하세요."}
    return {"ok": True, "query": want,
            "events": _events(want, limit),
            "businesses": _businesses(want, limit),
            "forms": _forms(want, limit),
            "taxonomy": bool(taxonomy.load())}

_EVENT_BY_CODE: dict | None = None


def _load_events() -> list[dict]:
    from pathlib import Path
    from core.rules import calendar as cr
    evs = (getattr(cr, "_R", {}) or {}).get("EVENTS") or []
    if evs:
        return evs
    try:
        root = Path(__file__).resolve().parent.parent.parent
        return json.loads((root / RULES_PATH).read_text(encoding="utf-8"))["EVENTS"]
    except Exception:
        return []


def event_by_code(rebuild: bool = False) -> dict:
    global _EVENT_BY_CODE
    if _EVENT_BY_CODE is not None and not rebuild:
        return _EVENT_BY_CODE
    out: dict = {}
    for e in _load_events():
        for d in e.get("disclosures", []):
            au = (d.get("authority") or "").upper()
            nm = d.get("name") or ""
            cands = []
            if "KRX" in au:
                cands += store.find_krx_by_name(nm)[:1]
            if "DART" in au:
                cands += store.find_dart_by_name(nm)[:1]
            for c in cands:
                out.setdefault(str(c.get("code")), {
                    "id": e.get("id"), "name": e.get("name"),
                    "baseLabel": d.get("baseLabel") or e.get("baseLabel") or "",
                    "legalBasis": d.get("legalBasis") or ""})
    _EVENT_BY_CODE = out
    return out


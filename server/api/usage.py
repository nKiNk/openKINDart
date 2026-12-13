from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from fastapi import APIRouter, Body, Query

from core.config import home

router = APIRouter(prefix="/api/usage", tags=["usage"])

_LOCK = threading.Lock()


PRICES_USD = {
    "claude-opus-5":       {"in": 15.0, "out": 75.0},
    "claude-sonnet-5":     {"in": 3.0,  "out": 15.0},
    "claude-haiku-4-5":    {"in": 1.0,  "out": 5.0},
    "gemini-3.6-flash":    {"in": 0.30, "out": 2.50},
    "gemini-3.6-pro":      {"in": 1.25, "out": 10.0},
    "gemini-2.5-flash":    {"in": 0.30, "out": 2.50},
    "gemini-2.5-pro":      {"in": 1.25, "out": 10.0},
    "gpt-5":               {"in": 1.25, "out": 10.0},
    "gpt-5-mini":          {"in": 0.25, "out": 2.0},
    "gpt-4.1":             {"in": 2.0,  "out": 8.0},
    "gpt-4o":              {"in": 2.5,  "out": 10.0},
    "gpt-4o-mini":         {"in": 0.15, "out": 0.60},
    "solar-pro2":          {"in": 0.25, "out": 0.25},
    "solar-mini":          {"in": 0.15, "out": 0.15},
}
LOCAL_ENGINES = {"ollama", "claude_code", "codex", "antigravity"}
PRICE_ASOF = "2026-08"


def _price(model: str) -> dict | None:
    m = str(model or "").strip()
    if m in PRICES_USD:
        return PRICES_USD[m]
    for k, v in PRICES_USD.items():
        if m.startswith(k):
            return v
    return None


def _cost(model: str, tokens_in: int, tokens_out: int) -> float | None:
    p = _price(model)
    if not p:
        return None
    return (tokens_in / 1_000_000) * p["in"] + (tokens_out / 1_000_000) * p["out"]


def _load(tid: str = "") -> list[dict]:
    from core.metadata import connect
    with connect() as con:
        sql = "SELECT tid,engine,model,SUM(input) AS input,SUM(output) AS output,COUNT(*) AS calls,COALESCE(SUM(cache_read),0) AS cache_read,COALESCE(SUM(cache_write),0) AS cache_write FROM usage LEFT JOIN usage_cache ON usage.id=usage_cache.usage_id"
        args = ()
        if tid:
            sql += " WHERE tid=?"
            args = (tid,)
        return [dict(r) for r in con.execute(sql + " GROUP BY tid,engine,model", args)]


def record_usage(tid: str, engine: str, model: str,
                 tokens_in: int, tokens_out: int, *, cache_read=0, cache_write=0) -> None:
    if not (tokens_in or tokens_out):
        return
    from core.metadata import connect
    with connect() as con:
        cursor = con.execute("INSERT INTO usage(tid,engine,model,input,output,ts) VALUES(?,?,?,?,?,?)",
                    (str(tid or ""), engine, model, int(tokens_in), int(tokens_out),
                     time.strftime("%Y-%m-%dT%H:%M:%S")))
        con.execute("INSERT INTO usage_cache VALUES(?,?,?)", (cursor.lastrowid, int(cache_read), int(cache_write)))


def _row_cost(row):
    if row.get("engine") in LOCAL_ENGINES:
        return 0.0
    if row.get("cache_read") or row.get("cache_write"):
        return None
    return _cost(row.get("model") or "", int(row.get("input") or 0), int(row.get("output") or 0))


def _titles() -> dict:
    from core.metadata import documents
    return {str(w.get("tid")): str(w.get("title") or w.get("question") or "")
            for w in documents(home()) if w.get("tid")}


def brief_map(tids=None) -> dict:
    want = set(tids) if tids else None
    per: dict = {}
    for r in _load():
        t = r.get("tid") or ""
        if not t or (want is not None and t not in want):
            continue
        e = per.setdefault(t, {"input": 0, "output": 0, "calls": 0,
                               "usd": 0.0, "priced": True})
        ti, to = int(r.get("input") or 0), int(r.get("output") or 0)
        e["input"] += ti
        e["output"] += to
        e["calls"] += int(r.get("calls") or 1)
        e["cache_read"] = e.get("cache_read", 0) + r.get("cache_read", 0)
        e["cache_write"] = e.get("cache_write", 0) + r.get("cache_write", 0)
        c = _row_cost(r)
        if c is None:
            e["priced"] = False
        else:
            e["usd"] += c
    for e in per.values():
        e["usd"] = round(e["usd"], 4)
    return per


@router.get("")
def get_usage(tid: str = Query("")):
    rows = _load(tid)
    per: dict = {}
    unpriced = set()
    for r in rows:
        e = per.setdefault(r.get("tid") or "(작업 없음)",
                           {"tid": r.get("tid") or "(작업 없음)", "input": 0,
                            "output": 0, "calls": 0, "models": [], "usd": 0.0,
                            "priced": True})
        ti, to = int(r.get("input") or 0), int(r.get("output") or 0)
        e["input"] += ti
        e["output"] += to
        e["calls"] += int(r.get("calls") or 1)
        m = r.get("model") or ""
        if m and m not in e["models"]:
            e["models"].append(m)
        e["cache_read"] = e.get("cache_read", 0) + r.get("cache_read", 0)
        e["cache_write"] = e.get("cache_write", 0) + r.get("cache_write", 0)
        c = _row_cost(r)
        if c is None:
            e["priced"] = False
            if m:
                unpriced.add(m)
        else:
            e["usd"] += c
    names = _titles()
    for w in per.values():
        w["title"] = names.get(w["tid"], "")
    works = sorted(per.values(), key=lambda x: -(x["input"] + x["output"]))
    for w in works:
        w["usd"] = round(w["usd"], 4)
    total_usd = round(sum(w["usd"] for w in works), 4)
    all_priced = all(w["priced"] for w in works) if works else True
    return {"ok": True,
            "total": {"input": sum(w["input"] for w in works),
                      "output": sum(w["output"] for w in works),
                      "calls": sum(w["calls"] for w in works),
                      "cache_read": sum(w.get("cache_read", 0) for w in works),
                      "cache_write": sum(w.get("cache_write", 0) for w in works),
                      "usd": total_usd, "priced": all_priced},
            "works": works,
            "price_asof": PRICE_ASOF,
            "unpriced_models": sorted(unpriced),
            "note": (f"금액은 {PRICE_ASOF} 공개 정가 기준 **어림값**입니다. 실제 청구액은 "
                     "LLM공급자·계약·할인·캐시 적중에 따라 달라집니다."
                     + (" 모델 또는 캐시 요율을 확인하지 못해 일부 금액은 빠져 있습니다: "
                        + ", ".join(sorted(unpriced)) if unpriced else ""))}


@router.post("/dart/note")
def dart_note(payload: dict = Body(default={})):
    from core.dart.opendart import note_call
    api = str((payload or {}).get("api") or "script")[:40]
    try:
        n = max(0, min(int((payload or {}).get("n") or 0), 100_000))
    except Exception:
        n = 0
    if n:
        note_call(api, n)
    return {"ok": True, "counted": n}


@router.get("/calls")
def api_calls():
    from core.dart import opendart
    today = opendart.calls_today()
    total = sum(today.values())
    limit = opendart.DAILY_CALL_LIMIT
    try:
        from core import settings_store as ss
        keys = len(ss.load_secrets().get("opendart_api_keys") or [])
    except Exception:
        keys = 0
    keys = max(1, keys)
    return {"ok": True, "today": today, "total": total,
            "limit_per_key": limit, "keys": keys, "limit": limit * keys,
            "pct": round(total / (limit * keys) * 100, 1) if limit else 0,
            "history": opendart.calls_history(30)}

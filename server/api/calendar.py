from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException, Query

from core.rules import calendar as cr
from core.config import Settings, home

router = APIRouter(prefix="/api/calendar", tags=["calendar"])

MAX_ITEMS = 2000


def _path() -> Path:
    return home() / "calendar.json"


def _load() -> list[dict]:
    p = _path()
    if not p.exists():
        return []
    try:
        got = json.loads(p.read_text(encoding="utf-8"))
        return got if isinstance(got, list) else []
    except Exception:
        return []


def _save(items: list[dict]) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")


def _periodic(year: int) -> list[dict]:
    comp = Settings.load().company
    profile = {"fiscalYearEndMonth": int(comp.get("fiscal_year_end_month") or 12),
               "listingDate": comp.get("listing_date") or None,
               "ifrs": comp.get("ifrs", True)}
    out = []
    for s in cr.generate_periodic_schedule(year, profile):
        out.append({"id": "periodic:" + s["deadline"] + ":" + s["name"],
                    "date": s["deadline"], "title": s["name"],
                    "note": " · ".join(x for x in (s.get("specialNote"),
                                                   s.get("extendedNote")) if x),
                    "source": "정기공시", "fixed": True,
                    "periodEnd": s.get("periodEnd")})
    return out


@router.get("")
def list_items(year: int = Query(...)):
    y = str(int(year))
    saved = [i for i in _load() if str(i.get("date", ""))[:4] == y]
    items = _periodic(int(year)) + saved
    items.sort(key=lambda x: (str(x.get("date") or ""), str(x.get("title") or "")))
    return {"ok": True, "year": int(year), "items": items,
            "counts": {"정기공시": sum(1 for i in items if i.get("source") == "정기공시"),
                       "저장": len(saved)}}


@router.post("")
def add_item(payload: dict = Body(...)):
    date = str((payload or {}).get("date") or "").strip()
    title = str((payload or {}).get("title") or "").strip()
    if len(date) != 10 or date[4] != "-" or date[7] != "-":
        raise HTTPException(400, "날짜는 YYYY-MM-DD 형식이어야 합니다.")
    if not title:
        raise HTTPException(400, "일정 이름이 필요합니다.")
    items = _load()
    if len(items) >= MAX_ITEMS:
        raise HTTPException(400, f"저장할 수 있는 일정은 {MAX_ITEMS}건까지입니다.")
    item = {"id": uuid.uuid4().hex[:12], "date": date, "title": title[:200],
            "note": str((payload or {}).get("note") or "")[:500],
            "source": str((payload or {}).get("source") or "직접 입력")[:40],
            "authority": str((payload or {}).get("authority") or "")[:20],
            "created": time.strftime("%Y-%m-%dT%H:%M:%S"), "fixed": False}
    items.append(item)
    _save(items)
    return {"ok": True, **item}


@router.delete("/{item_id}")
def delete_item(item_id: str):
    items = _load()
    left = [i for i in items if i.get("id") != item_id]
    if len(left) == len(items):
        raise HTTPException(404, "그런 일정이 없습니다(정기공시는 지울 수 없습니다).")
    _save(left)
    return {"ok": True, "deleted": item_id}

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
RULES_FILE = ROOT / "data" / "reference" / "disclosure_rules.json"


def _load() -> dict:
    try:
        return json.loads(RULES_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {"COMPANY": {}, "HOLIDAYS": [], "EVENTS": [], "EVENT_CRITERIA": {}}


_R = _load()
COMPANY: dict = {}
HOLIDAYS = set(_R.get("HOLIDAYS", []))
EVENTS = _R.get("EVENTS", [])
EVENT_CRITERIA = _R.get("EVENT_CRITERIA", {})
DART_EXAMPLES = _R.get("DART_EXAMPLES", {})


def get_dart_mapping(event_id: str) -> dict:
    return DART_EXAMPLES.get(event_id) or {}

def parse_iso(iso: str):
    try:
        y, m, d = str(iso).split("-")
        return date(int(y), int(m), int(d))
    except Exception:
        return None


def to_iso(d: date) -> str:
    return d.isoformat()


def _is_weekend(d: date) -> bool:
    return d.weekday() >= 5


def _is_holiday(d: date) -> bool:
    return d.isoformat() in HOLIDAYS


def _is_business_day(d: date) -> bool:
    return not _is_weekend(d) and not _is_holiday(d)


def roll_to_business_day(d: date) -> date:
    while not _is_business_day(d):
        d = d + timedelta(days=1)
    return d


def roll_back_to_business_day(d: date) -> date:
    while not _is_business_day(d):
        d = d - timedelta(days=1)
    return d


def add_business_days(d: date, n: int) -> date:
    cur, counted = d, 0
    while counted < n:
        cur = cur + timedelta(days=1)
        if _is_business_day(cur):
            counted += 1
    return cur


def _next_month_day(d: date, day: int = 10) -> date:
    y, m = d.year + (1 if d.month == 12 else 0), (d.month % 12) + 1
    return roll_to_business_day(date(y, m, day))


def _add_months(d: date, n: int) -> date:
    total = (d.month - 1) + n
    y = d.year + total // 12
    m = total % 12 + 1
    last = _last_day_of_month(y, m).day
    return date(y, m, min(d.day, last))


def compute_deadline_date(base: date, dl: dict) -> date:
    mode = dl.get("mode")
    if mode == "sameDay":
        return base
    if mode == "nextDay":
        return roll_to_business_day(base + timedelta(days=1))
    if mode == "calendarDays":
        return roll_to_business_day(base + timedelta(days=int(dl["n"])))
    if mode == "businessDays":
        return add_business_days(base, int(dl["n"]))
    if mode == "nextMonth10":
        return _next_month_day(base, 10)
    if mode == "afterMonths":
        return roll_to_business_day(_add_months(base, int(dl["n"])))
    if mode == "beforeDays":
        d = base - timedelta(days=int(dl["n"]))
        return d if dl.get("roll") == "none" else roll_back_to_business_day(d)
    raise ValueError(f"알 수 없는 기한 모드: {mode}")


def deadline_mode_label(dl: dict) -> str:
    mode = dl.get("mode"); n = dl.get("n")
    return {
        "sameDay": "결정·발생 당일",
        "nextDay": "사유발생 다음 날까지(휴일이면 익영업일)",
        "calendarDays": f"{n}일 이내(달력일, 말일 휴일이면 익영업일)",
        "businessDays": f"{n}영업일 이내(초일불산입)",
        "nextMonth10": "익월 10일까지",
        "afterMonths": f"{n}개월 이내(응당일, 휴일이면 익영업일)",
        "beforeDays": f"기준일 {n}일 전까지" + ("" if dl.get("roll") == "none" else "(휴일이면 그 전 영업일)"),
    }.get(mode, str(mode))


def list_categories() -> list[str]:
    out, seen = [], set()
    for e in EVENTS:
        c = e.get("category", "")
        if c and c not in seen:
            seen.add(c); out.append(c)
    return out


def list_events() -> list[dict]:
    return [{"id": e["id"], "category": e.get("category", ""), "name": e.get("name", ""),
             "baseLabel": e.get("baseLabel", ""), "criteria": EVENT_CRITERIA.get(e["id"], ""),
             "count": len(e.get("disclosures", []))} for e in EVENTS]


def get_event(eid: str):
    return next((e for e in EVENTS if e.get("id") == eid), None)


def compute_event_deadlines(event_id: str, base_iso: str) -> dict:
    ev = get_event(event_id)
    if not ev:
        raise ValueError(f"알 수 없는 주요사항: {event_id}")
    base = parse_iso(base_iso)
    if not base:
        raise ValueError(f"기준일 형식 오류(YYYY-MM-DD): {base_iso}")
    rows = []
    for d in ev.get("disclosures", []):
        dd = compute_deadline_date(base, d["deadline"])
        rows.append({
            "name": d["name"], "authority": d["authority"],
            "deadline": to_iso(dd), "deadlineLabel": deadline_mode_label(d["deadline"]),
            "baseLabel": d.get("baseLabel", ""), "legalBasis": d.get("legalBasis", ""),
            "note": d.get("note", ""),
        })
    return {"eventId": ev["id"], "eventName": ev["name"], "category": ev.get("category", ""),
            "baseLabel": ev.get("baseLabel", ""), "criteria": EVENT_CRITERIA.get(ev["id"], ""),
            "baseDate": base_iso, "disclosures": rows}


def _period_end_month(fy_end: int, months_before: int) -> int:
    return ((fy_end - months_before - 1 + 1200) % 12) + 1


def _last_day_of_month(y: int, m: int) -> date:
    return (date(y + (1 if m == 12 else 0), (m % 12) + 1, 1) - timedelta(days=1))


def generate_periodic_schedule(year: int, profile: dict | None = None) -> list[dict]:
    profile = profile or {}
    m = int(profile.get("fiscalYearEndMonth") or COMPANY.get("fiscalYearEndMonth") or 12)
    ifrs = profile.get("ifrs", COMPANY.get("ifrs"))
    assets = profile.get("assetsOver2tn", COMPANY.get("assetsOver2tn"))
    conn = profile.get("connectedExt", COMPANY.get("connectedExt"))
    listing = parse_iso(profile.get("listingDate") or COMPANY.get("listingDate"))
    qd = 60 if conn else 45
    types = [
        {"name": "사업보고서", "em": _period_end_month(m, 0), "days": 90},
        {"name": "1분기보고서", "em": _period_end_month(m, 9), "days": qd},
        {"name": "반기보고서", "em": _period_end_month(m, 6), "days": qd},
        {"name": "3분기보고서", "em": _period_end_month(m, 3), "days": qd},
    ]
    out = []
    for t in types:
        for ey in (year - 1, year):
            end = _last_day_of_month(ey, t["em"])
            dl = roll_to_business_day(end + timedelta(days=t["days"]))
            if dl.year != year:
                continue
            special = ""
            if listing and end < listing:
                special = f"상장일({to_iso(listing)}) 이전 종료 — 신규상장 특례(면제/상장 후 제출) 확인 필요"
            extended = ""
            if t["name"] == "사업보고서" and not ifrs and not assets:
                extended = "연결재무제표·연결감사보고서 제출기한 30일 연장 대상(연결 120일) 확인"
            elif t["name"] != "사업보고서" and not conn:
                extended = "연결 분·반기 최초 2년이면 15일 연장(60일) 적용 가능 — 회사 설정에서 선택"
            out.append({"name": t["name"], "periodEnd": to_iso(end), "deadline": to_iso(dl),
                        "days": t["days"], "category": "정기공시", "authority": "DART+KRX",
                        "specialNote": special, "extendedNote": extended})
    out.sort(key=lambda x: x["deadline"])
    return out

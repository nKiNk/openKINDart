from __future__ import annotations

import math
import threading
import time

RUN_LIMIT = 1000
YEARLY = 60
PAGE = 100
PAGE_CAP = 8

_LOCK = threading.Lock()
_RUNS: dict[str, dict] = {}


def _span_days(args: dict) -> int:
    def ymd(v):
        try:
            return time.mktime(time.strptime("".join(c for c in str(v or "") if c.isdigit())[:8], "%Y%m%d"))
        except ValueError:
            return None
    b, e = ymd(args.get("bgn")), ymd(args.get("end"))
    if b is not None and e is not None and e >= b:
        return int((e - b) // 86400) + 1
    try:
        return max(1, int(args.get("days") or 365))
    except (TypeError, ValueError):
        return 365


def _count(v) -> int:
    if isinstance(v, (list, tuple)):
        return len(v)
    if isinstance(v, str) and v.strip():
        return len([x for x in v.replace(",", " ").split() if x])
    return 0


def estimate(name: str, args: dict | None, units: int | None = None) -> int:
    args = args if isinstance(args, dict) else {}
    if name == "dart_list_disclosures":
        if units is not None or args.get("anchors") or args.get("anchors_csv"):
            return units if units is not None else _count(args.get("anchors"))
        span = _span_days(args)
        corps = _count(args.get("corp_codes")) or (1 if args.get("corp_code") else 0)
        if corps:
            if args.get("detail_ty") or not str(args.get("keyword") or "").strip():
                return corps
            return corps * min(PAGE_CAP, max(1, math.ceil(span / 365 * YEARLY / PAGE)))
        windows = max(1, math.ceil(span / 90))
        return windows * (PAGE_CAP if str(args.get("keyword") or "").strip() else 1)
    if name in ("dart_get_document", "dart_get_section"):
        return _count(args.get("rcpnos")) or 1
    if name == "research_ipo":
        spec = args.get("spec") if isinstance(args.get("spec"), dict) else {}
        return 3 * max(1, _count(spec.get("corp_codes")))
    if name in ("dart_get_financials", "dart_statements", "financial_brief", "dart_get_bond_issues",
                "research_document_fields"):
        return 3
    return 0


def steps_estimate(steps: list[dict]) -> int:
    return sum(estimate(step["tool"], step.get("args")) for step in steps)


def plan_estimate(plan: dict) -> int:
    try:
        said = int(str(plan.get("예상_원격") or 0).replace(",", ""))
    except (TypeError, ValueError):
        said = 0
    counted = 0
    for s in plan.get("단계") or []:
        if isinstance(s, dict) and s.get("유형") == "도구":
            counted += estimate(str(s.get("도구") or "").replace("mcp__kindart__", ""), s.get("인자") or {})
    return max(said, counted)


def begin(key: str, followup: bool = False) -> None:
    if not key:
        return
    with _LOCK:
        prev = _RUNS.get(key) or {}
        _RUNS[key] = {"used": 0, "asked": 0, "confirmed": bool(followup and prev.get("asked"))}


def ask(key: str, total: int, block: bool = False) -> None:
    if not key:
        return
    with _LOCK:
        st = _RUNS.setdefault(key, {"used": 0, "asked": 0, "confirmed": False})
        st["asked"] = int(total)
        if block and not st["confirmed"]:
            st["blocked"] = True


def confirmed(key: str) -> bool:
    with _LOCK:
        return bool((_RUNS.get(key) or {}).get("confirmed"))


def used(key: str) -> int:
    with _LOCK:
        return int((_RUNS.get(key) or {}).get("used") or 0)


def over_text(total: int) -> str:
    minutes = max(1, math.ceil(total / 600))
    return (f"예상 OpenDART 요청이 약 {total:,}건으로 한 실행의 작업 한계({RUN_LIMIT:,}건)를 넘는다(다 받으면 {minutes}분 이상). "
            "① 같은 범위를 더 적은 요청으로 받는 경로를 먼저 찾는다: 회사마다 기준일(상장일·결정일)이 있으면 anchors 로 그 주변만, "
            "유형을 알면 detail_ty, 사건이 회사보다 적으면 사건 목록부터. 모르면 consult_expert 에 묻는다. "
            "② 더 적은 경로가 없으면 조회하지 말고, 범위를 스스로 줄이지도 말고, 사용자에게 예상 요청 수·걸리는 시간·대안"
            "(그대로 진행·표본·나눠 받기)을 알려 확인을 구하며 답을 끝낸다. "
            "사용자가 확인한 다음 실행에서는 이 조회가 통과한다. 기다리려고 sleep 하지 않는다.")


def charge(key: str, n: int) -> str:
    if not key or n <= 0:
        return ""
    with _LOCK:
        st = _RUNS.get(key)
        if st is None:
            return ""
        if st.get("blocked") and not st["confirmed"]:
            return over_text(max(int(st.get("asked") or 0), st["used"] + int(n)))
        total = st["used"] + int(n)
        if total > RUN_LIMIT and not st["confirmed"]:
            st["asked"] = total
            return over_text(total)
        st["used"] = total
        return ""

from __future__ import annotations

import json
import socket
import time
from pathlib import Path

HOLD_SECONDS = 3600
SHORT_HOLD_SECONDS = 600
HEAVY_WINDOW_CALLS = 100
NETWORK_HOLD_SECONDS = 60

CAUSES = {
    "reset_twice": "새 연결·교체 키로도 끊김",
    "transport": "교체 키 시험이 응답 없이 끝남",
    "probe_timeout": "교체 키 시험 응답 시간 초과",
    "legacy": "연결 끊김",
    "network": "이 PC 에서 OpenDART 주소를 찾지 못함(네트워크 문제)",
}


class OpenDartHeld(RuntimeError):
    pass


def path() -> Path:
    from .client import home
    return home() / "opendart_hold.json"


def is_dns_error(e: BaseException) -> bool:
    seen = 0
    cur: BaseException | None = e
    while cur is not None and seen < 4:
        if isinstance(cur, socket.gaierror):
            return True
        nxt = getattr(cur, "reason", None)
        cur = nxt if isinstance(nxt, BaseException) else cur.__cause__
        seen += 1
    return False


def is_reset_error(e: BaseException, chain: bool = True) -> bool:
    if is_dns_error(e):
        return False
    seen = 0
    cur: BaseException | None = e
    while cur is not None and seen < 4:
        if isinstance(cur, ConnectionError):
            return True
        s = str(cur)
        if "10054" in s or "Connection reset" in s or "Connection was reset" in s:
            return True
        cur = getattr(cur, "reason", None) if isinstance(getattr(cur, "reason", None), BaseException) \
            else (cur.__cause__ or (cur.__context__ if chain else None))
        seen += 1
    return False


def hold_seconds(cause: str, calls_in_window: int) -> int:
    if cause == "network":
        return NETWORK_HOLD_SECONDS
    if cause == "reset_twice" and calls_in_window >= HEAVY_WINDOW_CALLS:
        return HOLD_SECONDS
    return SHORT_HOLD_SECONDS


def _diagnostics() -> dict:
    diagnostics: dict = {}
    try:
        from . import ratewindow
        from .client import usage_history
        diagnostics = ratewindow.snapshot()
        diagnostics["api_calls_today"] = usage_history().get(time.strftime("%Y-%m-%d"), {})
    except Exception:
        diagnostics["unavailable"] = True
    return diagnostics


def set_hold(reason: str = "", seconds: int | None = None, cause: str = "legacy", where: str = "") -> float:
    diagnostics = _diagnostics()
    if seconds is None:
        seconds = hold_seconds(cause, int(diagnostics.get("calls_in_window") or 0))
    until = time.time() + max(60, int(seconds))
    try:
        import os, sys, tempfile
        path().parent.mkdir(parents=True, exist_ok=True)
        name = os.path.basename(sys.argv[0] or "")
        payload = json.dumps(
            {"until": until, "since": time.strftime("%Y-%m-%dT%H:%M:%S"), "seconds": int(seconds),
             "cause": cause, "where": str(where)[:80],
             "process": f"{name if name not in ('', '-', '-c') else 'python'}#{os.getpid()}",
             "reason": str(reason)[:200], "diagnostics": diagnostics}, ensure_ascii=False)
        fd, tmp = tempfile.mkstemp(dir=path().parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(payload)
            os.replace(tmp, path())
        finally:
            Path(tmp).unlink(missing_ok=True)
    except Exception:
        pass
    return until


def info() -> dict:
    try:
        p = path()
        if not p.is_file():
            return {"active": False}
        d = json.loads(p.read_text(encoding="utf-8"))
        left = int(float(d.get("until") or 0) - time.time())
        if left <= 0:
            return {"active": False}
        cause = str(d.get("cause") or "legacy")
        diag = d.get("diagnostics") or {}
        return {"active": True, "remaining": left, "since": d.get("since", ""), "cause": cause,
                "cause_text": CAUSES.get(cause, CAUSES["legacy"]), "where": d.get("where", ""),
                "process": d.get("process", ""), "calls_in_window": diag.get("calls_in_window"),
                "seconds": d.get("seconds")}
    except Exception:
        return {"active": False}


def remaining() -> int:
    return int(info().get("remaining") or 0)


def clear() -> None:
    try:
        path().unlink(missing_ok=True)
    except Exception:
        pass


def message(left: int | None = None) -> str:
    d = info()
    left = (d.get("remaining") or 0) if left is None else left
    text = f"OpenDART 연결이 끊겨 수집을 잠시 멈췄습니다. {max(1, -(-int(left) // 60))}분 뒤 다시 시도합니다"
    if d.get("active") and d.get("cause") == "network":
        return (f"이 PC 에서 OpenDART 주소를 찾지 못해 수집을 잠시 멈췄습니다(네트워크 문제, OpenDART 의 차단이 아님). "
                f"{max(1, -(-int(left) // 60))}분 뒤 다시 시도합니다")
    if d.get("active"):
        n = d.get("calls_in_window")
        text += f" (사유: {d['cause_text']}" + (f", 직전 75초 호출 {n}건" if n is not None else "") + ")"
    return text


def check() -> None:
    left = remaining()
    if left > 0:
        raise OpenDartHeld(message(left))


def guard(e: BaseException, where: str = "") -> bool:
    if is_reset_error(e):
        set_hold(f"{where}: {type(e).__name__}"[:200], cause="legacy", where=where)
        return True
    return False

from __future__ import annotations

import re
import threading
import time
from datetime import datetime, timedelta

from core.automations import runner, store

TICK = 60
_STOP = threading.Event()
_THREAD: threading.Thread | None = None

_DAILY = re.compile(r"^daily\s+(\d{1,2}):(\d{2})$")
_WEEKLY = re.compile(r"^weekly\s+([0-6])\s+(\d{1,2}):(\d{2})$")
_MONTHLY = re.compile(r"^monthly\s+([1-9]|1\d|2[0-8])\s+(\d{1,2}):(\d{2})$")


def describe(spec: str) -> str:
    s = (spec or "").strip()
    m = _DAILY.match(s)
    if m:
        return f"매일 {int(m.group(1)):02d}:{m.group(2)}"
    m = _WEEKLY.match(s)
    if m:
        ko = "월화수목금토일"[int(m.group(1))]
        return f"매주 {ko} {int(m.group(2)):02d}:{m.group(3)}"
    m = _MONTHLY.match(s)
    if m:
        return f"매월 {m.group(1)}일 {int(m.group(2)):02d}:{m.group(3)}"
    return "" if not s else f"알 수 없는 주기: {s}"


def valid(spec: str) -> bool:
    s = (spec or "").strip()
    if not s:
        return True
    match = _DAILY.fullmatch(s) or _WEEKLY.fullmatch(s) or _MONTHLY.fullmatch(s)
    return bool(match and 0 <= int(match.groups()[-2]) <= 23
                and 0 <= int(match.groups()[-1]) <= 59)


def next_after(spec: str, after: datetime) -> datetime | None:
    s = (spec or "").strip()
    m = _DAILY.match(s)
    if m:
        h, mi = int(m.group(1)), int(m.group(2))
        cand = after.replace(hour=h, minute=mi, second=0, microsecond=0)
        return cand if cand > after else cand + timedelta(days=1)
    m = _WEEKLY.match(s)
    if m:
        wd, h, mi = int(m.group(1)), int(m.group(2)), int(m.group(3))
        cand = after.replace(hour=h, minute=mi, second=0, microsecond=0)
        delta = (wd - cand.weekday()) % 7
        cand += timedelta(days=delta)
        return cand if cand > after else cand + timedelta(days=7)
    m = _MONTHLY.match(s)
    if m:
        day, h, mi = int(m.group(1)), int(m.group(2)), int(m.group(3))
        cand = after.replace(day=day, hour=h, minute=mi, second=0, microsecond=0)
        if cand > after:
            return cand
        y, mo = (cand.year + 1, 1) if cand.month == 12 else (cand.year, cand.month + 1)
        return cand.replace(year=y, month=mo)
    return None


def due(meta: dict, now: datetime | None = None) -> bool:
    if not meta.get("enabled", True) or not (meta.get("schedule") or "").strip():
        return False
    now = now or datetime.now()
    last = (meta.get("last") or {}).get("ts") or meta.get("scheduled_from") or ""
    try:
        base = datetime.strptime(last, "%Y-%m-%dT%H:%M:%S")
    except Exception:
        return False
    nxt = next_after(meta["schedule"], base)
    return bool(nxt and nxt <= now)


def tick(env: dict | None = None) -> list[str]:
    fired = []
    for meta in store.list_all():
        try:
            if due(meta):
                from server.api.automations import _fill_secrets
                result = runner.run_async(meta["name"],
                                          _fill_secrets(meta, meta.get("defaults") or {}),
                                          env=env, trigger="schedule")
                if result.get("started"):
                    fired.append(meta["name"])
        except Exception:
            continue
    return fired


DEFAULT_REFRESH_DAYS = {"dart_refs": 30, "krx_materials": 30, "krx_rules": 30, "dart_catalog": 30,
                        "kicpa_checklists": 30}


def refresh_every(cfg: dict) -> dict:
    every = dict(DEFAULT_REFRESH_DAYS)
    for k, v in (cfg.get("refresh_days") or {}).items():
        try:
            n = int(v or 0)
        except Exception:
            continue
        if n <= 0 and k in DEFAULT_REFRESH_DAYS and not cfg.get("refresh_defaults_seen"):
            continue
        every[k] = n
    return every


def refresh_due(env: dict | None = None) -> list[str]:
    import time as _t

    from core import settings_store as _ss
    cfg = _ss.load_config() or {}
    every = refresh_every(cfg)
    chosen = cfg.get("refresh_days") or {}
    seen = dict(cfg.get("refresh_last") or {})
    now = _t.time()
    done = []
    for ds_id, days in every.items():
        try:
            n = int(days or 0)
        except Exception:
            continue
        if n <= 0:
            continue
        last = float(seen.get(ds_id) or 0)
        if not last and ds_id not in chosen:
            seen[ds_id] = now
            _ss.save_config({"refresh_last": seen})
            continue
        if now - last < n * 86400:
            continue
        seen[ds_id] = now
        _ss.save_config({"refresh_last": seen})
        try:
            from server.api.settings import datasets_refresh
            datasets_refresh({"id": ds_id})
            done.append(ds_id)
        except Exception:
            continue
    return done


def start(env_fn=None) -> None:
    global _THREAD
    if _THREAD and _THREAD.is_alive():
        return
    _STOP.clear()

    def _loop():
        while not _STOP.is_set():
            try:
                tick(env_fn() if env_fn else None)
            except Exception:
                pass
            try:
                refresh_due(env_fn() if env_fn else None)
            except Exception:
                pass
            _STOP.wait(TICK)

    from contextvars import copy_context
    context = copy_context()
    _THREAD = threading.Thread(target=lambda: context.run(_loop), daemon=True)
    _THREAD.start()


def stop() -> None:
    _STOP.set()
    if _THREAD and _THREAD is not threading.current_thread():
        _THREAD.join(timeout=5)

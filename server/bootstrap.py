from __future__ import annotations

import os
import threading

_LOCK = threading.Lock()
_STATE: dict = {"running": False, "done": False, "steps": [], "error": ""}


def _off() -> bool:
    return str(os.environ.get("KINDART_NO_AUTOSETUP")
               or os.environ.get("KINDART_NO_AUTOSETUP") or "").strip() not in ("", "0")


def needs_setup() -> bool:
    try:
        from core.dart import catalog
        from core.knowledge import store as ks
    except Exception:
        return False
    if not catalog.is_available():
        return True
    return not ks.stats().get("chunks")


def status() -> dict:
    return dict(_STATE)


PARTS = [
    {"key": "catalog", "label": "서식 목록(카탈로그)", "cost": "금방", "slow": False},
    {"key": "dart_refs", "label": "기업공시서식 작성기준 · 실무안내", "cost": "몇 분", "slow": False},
    {"key": "krx_materials", "label": "공시상장관리해설서 · 가이드라인", "cost": "몇 분", "slow": False},
    {"key": "krx_rules", "label": "거래소 규정", "cost": "몇 분", "slow": False},
    {"key": "dart_forms", "label": "DART 편집기 서식", "cost": "10분 이상", "slow": True},
]
DEFAULT_PARTS = {p["key"] for p in PARTS if not p["slow"]}
ALL_PARTS = {p["key"] for p in PARTS}


def run_setup(with_forms: bool = False, parts: set | None = None,
              refresh: bool = False) -> dict:
    if _off():
        return {"skipped": "off"}
    want = set(parts) if parts is not None else set(DEFAULT_PARTS)
    if with_forms:
        want.add("dart_forms")
    out: dict = {"catalog": {}, "guides": {}, "index": {}, "forms": {},
                 "parts": sorted(want), "refresh": bool(refresh)}
    with _LOCK:
        _STATE.update(running=True, done=False, steps=[], error="")
        try:
            if parts is None:
                _mark({"started": True})
            from core.dart import catalog
            if "catalog" in want and (refresh or not catalog.is_available()):
                _STATE["steps"].append("서식 카탈로그 받는 중")
                out["catalog"] = catalog.fetch()
            else:
                out["catalog"] = {"codes": len(catalog._load_codes() or {})}

            from core.knowledge import refs, store as ks
            fresh = refresh or not refs.held()
            if "dart_refs" in want and fresh:
                _STATE["steps"].append("작성기준·실무안내 받는 중")
                try:
                    out["guides"]["dart"] = refs.sync_dart()
                except Exception as e:
                    out["guides"]["dart"] = {"error": type(e).__name__}
            if "krx_materials" in want and fresh:
                _STATE["steps"].append("해설서·가이드라인 받는 중")
                try:
                    out["guides"]["krx_materials"] = refs.sync_krx_materials()
                except Exception as e:
                    out["guides"]["krx_materials"] = {"error": type(e).__name__}
            if "krx_rules" in want and fresh:
                _STATE["steps"].append("거래소 규정 받는 중")
                try:
                    items, op, csrf = refs.list_krx_rules()
                    n = 0
                    for it in items:
                        try:
                            if refs.fetch_krx_rule(it["bookid"], it["noform"],
                                                   it["title"], op, csrf).get("ok"):
                                n += 1
                        except Exception:
                            pass
                    out["guides"]["krx_rules"] = {"fetched": n}
                except Exception as e:
                    out["guides"]["krx_rules"] = {"error": type(e).__name__}

            if "dart_forms" in want:
                _STATE["steps"].append("DART 서식 받는 중")
                out["forms"] = _fetch_dart_forms()

            _STATE["steps"].append("작성안내 색인 중")
            out["index"] = ks.rebuild()
        except Exception as e:
            _STATE["error"] = f"{type(e).__name__}: {e}"[:160]
            out["error"] = _STATE["error"]
        finally:
            _STATE.update(running=False, done=True)
    return out


RETRY_RUNS = 3


def _mark_path():
    from core.settings_store import home
    return home() / "setup_state.json"


def _marks() -> dict:
    import json
    try:
        got = json.loads(_mark_path().read_text(encoding="utf-8"))
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def _mark(patch: dict) -> None:
    import json
    p = _mark_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps({**_marks(), **patch}, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)
REF_PARTS = ("dart_refs", "krx_materials", "krx_rules")


def missing_parts() -> set:
    from core.knowledge import refs
    names = [str(x.get("name") or "") for x in refs.held()]
    have = {
        "krx_rules": any(n.startswith("[거래소규정]") for n in names),
        "krx_materials": any(n.startswith("[거래소자료]") for n in names),
        "dart_refs": any(not n.startswith(("[거래소규정]", "[거래소자료]")) for n in names),
    }
    return {k for k in REF_PARTS if not have[k]}


def retry_missing() -> set:
    if _off() or _STATE["running"]:
        return set()
    cfg = _marks()
    if not cfg.get("started"):
        return set()
    try:
        runs = int(cfg.get("retry_runs") or 0)
    except (TypeError, ValueError):
        runs = 0
    if runs >= RETRY_RUNS:
        return set()
    miss = missing_parts()
    if not miss:
        return set()
    _mark({"retry_runs": runs + 1})
    start_background(parts=miss, refresh=True)
    return miss


def _fetch_dart_forms(limit: int = 400) -> dict:
    from core.dart import catalog
    from core.forms import store
    codes = [c for c, m in (catalog._load_codes() or {}).items()
             if m.get("kind") == "report"][:limit]
    ok = fail = 0
    for c in codes:
        if store.have("dart", c):
            continue
        try:
            ok += 1 if store.fetch_dart(c).get("ok") else 0
        except Exception:
            fail += 1
    return {"fetched": ok, "failed": fail, "tried": len(codes)}


def hold(with_forms: bool = False) -> None:
    _mark({"pending": True, "pending_forms": bool(with_forms)})


def resume_held() -> bool:
    cfg = _marks()
    if not cfg.get("pending") or _off() or _STATE["running"]:
        return False
    _mark({"pending": False})
    if not needs_setup():
        return False
    start_background(with_forms=bool(cfg.get("pending_forms")))
    return True


def start_background(with_forms: bool = False, parts: set | None = None,
                     refresh: bool = False) -> None:
    if _off() or _STATE["running"]:
        return
    threading.Thread(target=run_setup, kwargs={"with_forms": with_forms,
                                               "parts": parts, "refresh": refresh},
                     daemon=True).start()

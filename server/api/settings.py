from __future__ import annotations

import shutil
import subprocess

from fastapi import APIRouter, BackgroundTasks, Body, HTTPException, Request

from core import settings_store as ss
from server.adapters.agent.engines import (CLI_BIN, CLI_MODELS, CLI_ONLY,
                                           DEFAULT_MODELS, ENGINE_PARSERS, ENGINES,
                                           install_for, cli_cmd, cli_model_used,
                                           codex_model,
                                           MODEL_CHOICES, list_models,
                                           resolve_model, resolve_cli)
from core.config import Settings

router = APIRouter(prefix="/api/settings", tags=["settings"])

from pathlib import Path as _Path
ROOT_DATA = _Path(__file__).resolve().parents[2] / "data" / "reference"


@router.get("")
def get_settings(request: Request):
    s = Settings.load()
    return {"ok": True,
            "runner": s.runner, "engine": s.engine, "workspace": s.workspace,
            "auth": s.auth, "allowed_domain": s.allowed_domain,
            "company": s.company,
            "model": s.model,
            "extraction_model": s.extraction_model,
            "jev_enabled": s.jev_enabled,
            "effort": s.effort,
            "model_effective": resolve_model(s.engine, s.model),
            "model_choices": MODEL_CHOICES,
            "model_defaults": DEFAULT_MODELS,
            "secrets": ss.masked_secrets(),
            "cli_only": sorted(CLI_ONLY),
            "engine_cli": {b: bool(resolve_cli(b)) for b in sorted(set(CLI_BIN.values()))}}


@router.post("")
def post_settings(request: Request, payload: dict = Body(...)):
    p = payload or {}
    if "jev_enabled" in p:
        if type(p["jev_enabled"]) is not bool:
            raise HTTPException(400, "JEV 모드 사용 여부를 선택하세요.")
        saved = ss.load_secrets()
        sent = p.get("secrets") or {}
        def _ready(name):
            fresh = str(sent.get(name) or "").strip()
            return (fresh and "*" not in fresh) or bool(saved.get(name))
        if p["jev_enabled"] and not (_ready("typesafe_api_key") or _ready("vercel_api_key")):
            raise HTTPException(400, "JEV 모드를 사용하려면 TypeSafe 또는 Vercel AI Gateway API 키를 입력하세요.")
    ss.save_config({"runner": p.get("runner"), "engine": p.get("engine"),
                    "workspace": p.get("workspace"), "auth": p.get("auth"),
                    "allowed_domain": p.get("allowed_domain"),
                    "model": p.get("model"),
                    "extraction_model": p.get("extraction_model"),
                    "effort": p.get("effort"),
                    "company": p.get("company") or {}})
    try:
        had_dart = ss.has_dart_key()
        ss.save_secrets(p.get("secrets") or {})
        if "jev_enabled" in p:
            ss.save_config({"jev_enabled": p["jev_enabled"]})
    except ValueError as e:
        raise HTTPException(400, str(e))
    request.app.state.settings = Settings.load()
    started = False
    try:
        from server import bootstrap
        if bootstrap.needs_setup():
            if p.get("defer_setup"):
                bootstrap.hold(with_forms=bool(p.get("fetch_forms")))
            else:
                bootstrap.start_background(with_forms=bool(p.get("fetch_forms")))
                started = True
    except Exception:
        pass
    return {"ok": True, "saved": True, "setup_started": started}


@router.get("/install")
def install_state():
    from core import install_place
    return {"ok": True, **install_place.state()}


@router.get("/install/browse")
def install_browse(request: Request, path: str = ""):
    _same_origin(request, "폴더를 골라주세요")
    from core import install_place
    try:
        return {"ok": True, **install_place.browse(path)}
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@router.post("/install")
def install_apply(request: Request, payload: dict = Body(...)):
    _same_origin(request, "설치 폴더를 정해주세요")
    from core import install_place
    if not install_place.needed():
        raise HTTPException(409, "이미 사용 중인 PC에서는 환경설정에서 작업 폴더를 바꾸세요.")
    try:
        out = install_place.apply(str((payload or {}).get("parent") or ""))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    request.app.state.settings = Settings.load()
    restart = getattr(request.app.state, "request_restart", None)
    moved = bool(out["program"] and restart)
    if moved:
        request.app.state.restart_program = out["program"]
    return {"ok": True, **out, "moved": moved}


@router.post("/install/restart")
def install_restart(request: Request, background_tasks: BackgroundTasks):
    _same_origin(request, "다시 시작해주세요")
    restart = getattr(request.app.state, "request_restart", None)
    if not restart or not getattr(request.app.state, "restart_program", ""):
        raise HTTPException(400, "다시 시작할 수 없습니다.")
    background_tasks.add_task(restart)
    from server.version import version
    return {"ok": True, "version": version()}


def _after_first_dart_key(had_dart: bool) -> None:
    if had_dart or not ss.has_dart_key():
        return
    try:
        from server import bootstrap
        if bootstrap.needs_setup():
            bootstrap.start_background()
    except Exception:
        pass


@router.post("/dart-keys")
def dart_keys_add(payload: dict = Body(...)):
    had = ss.has_dart_key()
    res = ss.add_dart_keys((payload or {}).get("keys"))
    if not res["added"]:
        raise HTTPException(400, "추가할 새 키가 없습니다" if res["duplicate"] and not res["rejected"]
                            else "키 형식을 확인하세요")
    _after_first_dart_key(had)
    return {"ok": True, **res}


@router.get("/dart-keys/status")
def dart_keys_status():
    import time as _t
    from contextlib import closing as _closing
    from core.dart import hold as _hold
    from core.dart.client import keys as _keys, _db as _kdb, _id as _kid
    labels = {"020": "일일 한도 초과", "010": "인증키 오류", "011": "인증키 오류", "012": "인증키 오류",
              "901": "인증키 오류", "connection_reset": "연결 끊김 뒤 잠시 제외"}
    rows = []
    try:
        with _closing(_kdb()) as c:
            state = {i: (st, until) for i, st, until in c.execute("SELECT id,status,until FROM keys")}
    except Exception:
        state = {}
    now = _t.time()
    for k in _keys():
        st, until = state.get(_kid(k), ("", 0))
        active = bool(st) and float(until or 0) > now
        rows.append({"masked": ss.mask(k), "status": st if active else "",
                     "text": (labels.get(st, "제외 중") + " · " + _t.strftime("%H:%M", _t.localtime(until)) + "까지") if active else "정상"})
    return {"ok": True, "keys": rows, "hold": _hold.info()}


@router.post("/dart-keys/remove")
def dart_keys_remove(payload: dict = Body(...)):
    p = payload or {}
    try:
        index = int(p.get("index"))
    except (TypeError, ValueError):
        raise HTTPException(400, "지울 키를 고르세요")
    try:
        res = ss.remove_dart_key(index, str(p.get("masked") or ""))
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {"ok": True, **res}


@router.get("/setup")
def setup_status():
    from server import bootstrap
    return {"ok": True, "needed": bootstrap.needs_setup(), **bootstrap.status()}


@router.get("/companies")
def companies_status():
    from core.dart import listed
    raw = listed._load_raw()
    comps = raw.get("companies") or []
    return {"ok": True,
            "listed": len(comps),
            "with_financials": sum(1 for c in comps if c.get("assets") is not None),
            "with_market": sum(1 for c in comps if c.get("market")),
            "fy_end": raw.get("fy_end_common") or raw.get("fy_end") or "",
            "updated": raw.get("updated") or "",
            "markets_updated": raw.get("markets_updated") or "",
            "corp_codes": len(listed.corp_codes()),
            "stale": listed.stale(), "corp_stale": listed.corp_codes_stale()}


@router.post("/companies/refresh")
def companies_refresh(payload: dict = Body(default={})):
    from core.dart import listed
    what = str((payload or {}).get("what") or "all")
    out: dict = {"ok": True}
    if what in ("all", "corp"):
        out["corp"] = listed.refresh_corp_codes()
    if what in ("all", "market"):
        out["market"] = listed.refresh_markets()
    if what in ("all", "financials"):
        out["financials"] = listed.refresh(year=str((payload or {}).get("year") or ""))
    return out


@router.get("/setup/parts")
def setup_parts():
    from server import bootstrap
    return {"ok": True, "parts": bootstrap.PARTS,
            "default": sorted(bootstrap.DEFAULT_PARTS)}


@router.post("/setup")
def setup_run(payload: dict = Body(default={})):
    from server import bootstrap
    p = payload or {}
    raw = p.get("parts")
    parts = None
    if isinstance(raw, list):
        parts = {str(x) for x in raw} & bootstrap.ALL_PARTS
    bootstrap.start_background(with_forms=bool(p.get("fetch_forms")),
                               parts=parts, refresh=bool(p.get("refresh")))
    return {"ok": True, **bootstrap.status()}


@router.get("/models")
def models(engine: str = ""):
    s = Settings.load()
    eng = (engine or s.engine or "").strip()
    key = (ss.load_secrets().get(f"{eng}_api_key") or "").strip()
    from server.adapters.agent.api_runner import needs_key as _needs_key
    if eng in CLI_ONLY:
        items = list(CLI_MODELS.get(eng, []))
        if eng == "antigravity":
            from server.adapters.agent.engines import antigravity_models
            exe = resolve_cli(CLI_BIN[eng])
            items = (antigravity_models(exe) if exe else []) or items
        for m in _seen_cli_models(eng):
            if not any(x["id"] == m for x in items):
                items.append({"id": m, "label": m})
        return {"ok": True, "engine": eng, "source": "cli", "models": items,
                "default": "", "current": s.model,
                "note": f"{CLI_BIN.get(eng, eng)} 가 로그인된 구독으로 실행합니다"}
    can_ask = bool(key) or not _needs_key(eng)
    live = list_models(eng, key) if can_ask else []
    return {"ok": True, "engine": eng,
            "source": "live" if live else ("no_key" if not can_ask else "fallback"),
            "models": live or MODEL_CHOICES.get(eng, []),
            "default": DEFAULT_MODELS.get(eng, ""),
            "current": s.model}


_OLLAMA_SEEN = {"at": 0.0, "up": False}
OLLAMA_PROBE_SECONDS = 20


def _ollama_up() -> bool:
    import socket
    import time as _time
    import urllib.parse as _up
    now = _time.monotonic()
    if _OLLAMA_SEEN["at"] and now - _OLLAMA_SEEN["at"] < OLLAMA_PROBE_SECONDS:
        return _OLLAMA_SEEN["up"]
    from server.adapters.agent.api_runner import base_url
    u = _up.urlparse(base_url("ollama") or "")
    up = False
    if u.hostname:
        try:
            with socket.create_connection((u.hostname, u.port or (443 if u.scheme == "https" else 80)), timeout=0.3):
                up = True
        except OSError:
            up = False
    _OLLAMA_SEEN.update(at=now, up=up)
    return up


def connected_engines() -> list[str]:
    secrets = ss.load_secrets() or {}
    key = lambda e: bool(str(secrets.get(f"{e}_api_key") or "").strip())
    out = [e for e in ("claude_code", "codex", "antigravity") if resolve_cli(CLI_BIN[e])]
    if key("gemini") or resolve_cli(CLI_BIN["gemini"]):
        out.append("gemini")
    out += [e for e in ("anthropic", "openai", "solar") if key(e)]
    if _ollama_up():
        out.append("ollama")
    return out


@router.get("/pick")
def pick(request: Request, engine: str = "", model: str = "", task: str = "document"):
    from server.api.works import with_engine
    from server.adapters.agent.engines import resolve_model, tier_notice
    base = getattr(request.app.state, "settings", None) or Settings.load()
    s2 = with_engine(base, engine, model)
    used = resolve_model(s2.engine, s2.model) if s2.engine not in CLI_ONLY else (s2.model or "")
    return {"ok": True, "settings_engine": base.engine or "",
            "settings_model": resolve_model(base.engine, base.model) if base.engine not in CLI_ONLY else (base.model or ""),
            "engine": s2.engine, "model": used, "connected": connected_engines(),
            "notice": tier_notice(s2.engine, used, task if task in ("document", "research") else "document")}


def _seen_cli_models(engine: str) -> list[str]:
    d = (ss.load_config() or {}).get("cli_models_seen") or {}
    return [str(x) for x in (d.get(engine) or []) if x]


def _remember_cli_model(engine: str, name: str) -> None:
    seen = _seen_cli_models(engine)
    if name in seen:
        return
    cfg = ss.load_config() or {}
    d = dict(cfg.get("cli_models_seen") or {})
    d[engine] = (seen + [name])[-12:]
    ss.save_config({"cli_models_seen": d})


CHECK_TIMEOUT = 60


@router.post("/models/check")
def models_check(payload: dict = Body(default={})):
    import shutil as _sh
    import subprocess as _sp
    import time as _t

    p = payload or {}
    s = Settings.load()
    eng = str(p.get("engine") or s.engine or "").strip()
    if "model" in p:
        model = str(p.get("model") or "").strip()
    else:
        model = str(s.model or "").strip() if eng == s.engine else ""
    if not eng:
        raise HTTPException(400, "LLM공급자를 고르세요.")

    ask = "1+1=? 숫자만."
    t0 = _t.time()

    if eng in CLI_ONLY or (p.get("transport") == "cli" and eng in CLI_BIN):
        binname = CLI_BIN.get(eng, eng)
        exe = resolve_cli(binname)
        if not exe:
            ins = install_for(eng)
            return {"ok": False, "engine": eng, "missing": True,
                    "detail": f"{binname} 가 설치돼 있지 않습니다",
                    "fix": ins.get("cmd") or "",
                    "hint": ((ins["app"] + "과 별도로 CLI가 필요합니다 · ") if ins.get("app") else "")
                            + "[설치]를 누르면 설치 창이 열립니다",
                    "install": ins}
        from server.adapters.agent.engines import cli_prompt
        cmd, stdin = cli_prompt(eng, cli_cmd(eng, model), ask)
        cmd[0] = exe
        import tempfile as _tf
        try:
            import os as _os
            from server.agent_auth import login_env
            env = login_env({**_os.environ, **ss.agent_env(eng)})
            with _tf.TemporaryDirectory(ignore_cleanup_errors=True) as _d:
                r = _sp.run(cmd, capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=CHECK_TIMEOUT,
                            cwd=_d, env=env,
                            **({"input": stdin} if stdin is not None else {"stdin": _sp.DEVNULL}))
        except _sp.TimeoutExpired:
            return {"ok": False, "engine": eng,
                    "detail": f"{CHECK_TIMEOUT}초 안에 답이 없습니다",
                    "hint": f"터미널에서 {binname} 가 바로 답하는지 보세요"}
        except Exception as e:
            return {"ok": False, "engine": eng, "detail": f"{type(e).__name__}"}
        used = cli_model_used(r.stdout)
        if not used and eng == "codex":
            used = model or codex_model()
        if used:
            _remember_cli_model(eng, used)
        ok, out = ENGINE_PARSERS[eng](r.stdout)
        if not ok or not (out or "").strip():
            why = (r.stderr or out or "").strip()
            first = why.splitlines()[0][:200] if why else f"{binname} 가 답하지 않았습니다"
            ins = install_for(eng)
            low = why.lower()
            from server.agent_auth import recovery
            action = recovery(eng, why, cli=True)
            if action:
                return {"ok": False, "engine": eng, "recovery": action,
                        "detail": action["title"], "fix": action["command"],
                        "hint": action["message"]}
            if "quota" in low or "rate limit" in low or "usage limit" in low:
                return {"ok": False, "engine": eng, "took": round(_t.time() - t0, 1),
                        "detail": "구독 사용 한도에 걸렸습니다",
                        "hint": "한도가 풀린 뒤 다시 확인하세요"}
            return {"ok": False, "engine": eng, "took": round(_t.time() - t0, 1),
                    "detail": first,
                    "fix": ins.get("login") or "",
                    "hint": f"터미널에서 {binname} 를 직접 실행해 보세요"}
        return {"ok": True, "engine": eng, "model": used or (model or "CLI 기본값"),
                "took": round(_t.time() - t0, 1), "answer": out.strip()[:80]}

    from server.adapters.agent.api_runner import ask_once
    from server.adapters.agent.api_runner import needs_key as _needs_key
    key = (ss.load_secrets().get(f"{eng}_api_key") or "").strip()
    if _needs_key(eng) and not key:
        return {"ok": False, "engine": eng, "detail": "키가 없습니다"}
    used = resolve_model(eng, model)
    try:
        out = ask_once(eng, key, used, ask, timeout=60)
    except Exception as e:
        detail = str(e).strip() or type(e).__name__
        from server.agent_auth import recovery
        return {"ok": False, "engine": eng, "model": used, "recovery": recovery(eng, detail, cli=False),
                "took": round(_t.time() - t0, 1), "detail": detail[:300]}
    if not (out or "").strip():
        return {"ok": False, "engine": eng, "model": used,
                "took": round(_t.time() - t0, 1), "detail": "빈 답이 왔습니다"}
    return {"ok": True, "engine": eng, "model": used,
            "took": round(_t.time() - t0, 1), "answer": out.strip()[:80]}


@router.get("/catalog")
def catalog_status():
    from core.dart import catalog as _c
    info = {"available": _c.is_available(), "dir": str(_c.catalog_dir())}
    if info["available"]:
        try:
            import json as _j
            codes = _j.loads((_c.catalog_dir() / "codes.json").read_text(encoding="utf-8"))
            info["codes"] = len(codes)
        except Exception:
            info["codes"] = 0
    return {"ok": True, **info}


@router.post("/catalog")
def catalog_fetch():
    from core.dart import catalog as _c
    try:
        r = _c.fetch()
    except Exception as e:
        raise HTTPException(400, f"카탈로그를 받지 못했습니다: {type(e).__name__}: {e}")
    return {"ok": True, **r}


MEMORY_MAX = 20_000


def _memory_path():
    from pathlib import Path
    return Path(Settings.load().workspace) / "AGENTS.md"


@router.get("/memory")
def get_memory():
    p = _memory_path()
    text = ""
    if p.exists():
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except Exception:
            text = ""
    builtin = ""
    try:
        from server.adapters.agent.api_runner import KINDART_SYSTEM_PROMPT
        builtin = KINDART_SYSTEM_PROMPT
    except Exception:
        pass
    return {"ok": True, "text": text, "path": str(p), "builtin": builtin,
            "empty_reason": ("" if text else
                             "아직 저장한 내용이 없습니다 — 아래 기본 지침만 전달되고 "
                             "있습니다. 저장하면 " + str(p) + " 에 기록됩니다."),
            "note": ("여기 적은 내용은 기본 지침 뒤에 덧붙여, 에이전트를 부를 때마다 "
                     "함께 전달됩니다. 회사 표기 규칙·자주 쓰는 단위·담당자처럼 "
                     "매번 말하기 번거로운 것을 적어 두세요.")}


@router.post("/memory")
def save_memory(payload: dict = Body(...)):
    text = str((payload or {}).get("text") or "")
    if len(text) > MEMORY_MAX:
        raise HTTPException(400, f"{MEMORY_MAX:,}자를 넘을 수 없습니다.")
    p = _memory_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    from core import knowledge_history as kh,fsatomic
    with kh.LOCK:
        if "previous" in payload and payload["previous"] != (p.read_text(encoding="utf-8") if p.exists() else ""):
            raise HTTPException(409,"지침이 변경되었습니다. 다시 불러오세요.")
        if p.is_symlink():
            raise HTTPException(409,"링크된 지침 파일은 변경할 수 없습니다.")
        kh.record("memory",kh.key("memory"))
        fsatomic.write_text(p,text)
        kh.record("memory",kh.key("memory"),str(payload.get("reason") or "사용자 지침 직접 저장"),"사용자")
    return {"ok": True, "path": str(p), "chars": len(text)}


DATASETS = [
    {"id": "companies", "group": "auto", "name": "상장사 목록",
     "what": "시장 구분 · 업종 · 상장일 · 결산월",
     "source": "거래소 상장법인목록", "needs_key": False},
    {"id": "financials", "group": "auto", "name": "상장사 재무",
     "what": "자산 · 매출 · 영업이익 (규모 필터의 근거)",
     "source": "DART 다중회사 주요계정", "needs_key": True},
    {"id": "corp", "group": "auto", "name": "DART 고유번호",
     "what": "회사명 → 고유번호 (모든 DART 조회의 출발점)",
     "source": "DART 고유번호 전체", "needs_key": True},
    {"id": "taxonomy", "group": "manual", "name": "거래소 서식 분류표",
     "what": "분류 · 업무 · 서식 코드",
     "source": "기본 (거래소 공개 분류표)", "needs_key": False},
    {"id": "dart_refs", "group": "auto", "name": "기업공시서식 작성기준 · 실무안내",
     "what": "지식베이스 색인", "source": "DART 자료실", "needs_key": False,
     "part": "dart_refs"},
    {"id": "krx_materials", "group": "auto", "name": "공시상장관리해설서 · 가이드라인",
     "what": "지식베이스 색인", "source": "KIND 자료실", "needs_key": False,
     "part": "krx_materials"},
    {"id": "krx_rules", "group": "auto", "name": "거래소 규정",
     "what": "지식베이스 색인", "source": "거래소 규정", "needs_key": False,
     "part": "krx_rules"},
    {"id": "dart_catalog", "group": "auto", "name": "DART 서식 카탈로그",
     "what": "서식 코드 · 첨부서류 목록 (서식검색·유사사례의 바탕)",
     "source": "금융감독원 공개 배포처", "needs_key": False},
    {"id": "dart_forms", "group": "auto", "name": "DART 편집기 서식",
     "what": "DART 서식 정의(.dsl)", "source": "DART 편집기", "needs_key": False,
     "part": "dart_forms", "slow": True, "cost": "10분 이상"},
    {"id": "kicpa_checklists", "group": "auto", "name": "공시사항점검표",
     "what": "K-IFRS · 일반기업회계기준 (8400 · 7540)",
     "source": "한국공인회계사회", "needs_key": False},
    {"id": "krxforms", "group": "manual", "name": "거래소 서식 파일",
     "what": "빈 서식 정의(.xfm) · 새 공시 작성의 바탕",
     "source": "거래소 공시서식 편집기(로그인 필요)", "needs_key": False},
    {"id": "rules", "group": "bundled", "name": "기한 규칙",
     "what": "절차별 제출 기한 계산 규칙",
     "source": "기본", "needs_key": False},
]


def _bundled_at() -> str:
    try:
        p = ROOT_DATA / "BUNDLED_AT"
        if p.is_file():
            v = p.read_text(encoding="utf-8").strip()
            if v:
                return v
    except Exception:
        pass
    try:
        import subprocess as _sp
        r = _sp.run(["git", "log", "-1", "--format=%cs", "--",
                     str(ROOT_DATA), f":(exclude){ROOT_DATA.name}/BUNDLED_AT"],
                    capture_output=True, text=True,
                    encoding="utf-8", errors="replace", timeout=10)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    except Exception:
        pass
    return ""


def _mtime_date(p) -> str:
    try:
        import time as _t
        return _t.strftime("%Y-%m-%d", _t.localtime(p.stat().st_mtime))
    except Exception:
        return ""


@router.get("/datasets")
def datasets_status():
    import json as _j
    from core.dart import listed
    from core.forms import taxonomy as _tx

    raw = listed._load_raw()
    comps = raw.get("companies") or []
    cfg = ss.load_config() or {}
    from server.schedule import refresh_every
    every = refresh_every(cfg)

    def days_of(k):
        try:
            return int(every.get(k) or 0) or None
        except Exception:
            return None

    bundled_at = _bundled_at()
    last_auto = (cfg.get("refresh_last") or {})
    out = []
    for d in DATASETS:
        i = dict(d)
        i["bundled"] = bundled_at
        try:
            import time as _t2
            ts = float(last_auto.get(d["id"]) or 0)
            i["auto_at"] = (_t2.strftime("%Y-%m-%d", _t2.localtime(ts)) if ts else "")
        except Exception:
            i["auto_at"] = ""
        i["every_days"] = days_of(d["id"]) or (
            listed.REFRESH_DAYS if d["id"] in ("companies", "financials")
            else listed.CORP_REFRESH_DAYS if d["id"] == "corp" else 0)
        if d["id"] == "companies":
            i.update(count=len(comps), unit="건",
                     detail=f"시장 {sum(1 for c in comps if c.get('market')):,}건",
                     updated=raw.get("markets_updated") or "",
                     stale=listed.stale())
        elif d["id"] == "financials":
            fin = sum(1 for c in comps if c.get("assets") is not None)
            i.update(count=fin, unit="건",
                     detail=f"기준 {raw.get('fy_end_common') or raw.get('fy_end') or '?'}",
                     updated=raw.get("updated") or "", stale=listed.stale())
        elif d["id"] == "corp":
            i.update(count=len(listed.corp_codes()), unit="건", detail="",
                     updated=listed.corp_codes_updated_at(),
                     stale=listed.corp_codes_stale())
        elif d["id"] == "dart_catalog":
            from core.dart import catalog as _c
            n = 0
            if _c.is_available():
                try:
                    import json as _j2
                    n = len(_j2.loads((_c.catalog_dir() / "codes.json")
                                      .read_text(encoding="utf-8")))
                except Exception:
                    n = 0
            i.update(count=n, unit="종", detail="",
                     updated=_mtime_date(_c.catalog_dir() / "codes.json") if n else "",
                     stale=not n)
        elif d["id"] == "kicpa_checklists":
            from core import checklists as _cl
            cs = _cl.status()
            i.update(count=cs["files"], unit="종", detail=(f"{cs['edition']}년 판" if cs["edition"] else ""),
                     updated=cs["fetched"] if cs["downloaded"] else "", stale=cs["files"] < len(_cl.PICK))
        elif d["id"] == "dart_forms":
            from core.forms import store as _fs2
            n = len(list((_fs2.forms_dir() / "dart").glob("*"))) \
                if (_fs2.forms_dir() / "dart").is_dir() else 0
            i.update(count=n, unit="건", detail="", updated="", stale=not n)
        elif d["id"] in ("dart_refs", "krx_materials", "krx_rules"):
            from core.knowledge import refs as _rf
            names = [str(x.get("name") or "") for x in _rf.held()]
            if d["id"] == "krx_rules":
                got = [n for n in names if n.startswith("[거래소규정]")]
            elif d["id"] == "krx_materials":
                got = [n for n in names if n.startswith("[거래소자료]")]
            else:
                got = [n for n in names
                       if not n.startswith("[거래소규정]")
                       and not n.startswith("[거래소자료]")]
            up = ""
            try:
                import time as _t3
                ts = max((( _rf.guide_dir() / n).stat().st_mtime for n in got),
                         default=0)
                up = _t3.strftime("%Y-%m-%d", _t3.localtime(ts)) if ts else ""
            except Exception:
                up = ""
            i.update(count=len(got), unit="건", detail="", updated=up,
                     stale=not got)
        elif d["id"] == "krxforms":
            from core.forms import store as _fs
            idx = _fs.krx_index()
            try:
                newest = _fs.krx_saved_date()
            except Exception:
                newest = ""
            try:
                from core.forms import taxonomy as _tx2
                codes = {str(r.get("code")) for r in (_tx2.load() or [])
                         if isinstance(r, dict) and r.get("code")}
            except Exception:
                codes = set()
            have = len(codes & set(idx)) if codes else len(idx)
            i.update(count=len(idx), unit="건",
                     detail=(f"분류표 {len(codes):,}건 중 {have:,}건" if codes else ""),
                     updated=newest, stale=not idx)
        elif d["id"] == "taxonomy":
            try:
                t = _tx.load()
                rows = t if isinstance(t, list) else (t.get("forms") or [])
                n = len(rows)
                cats = len({str(r.get("category") or "").split(">")[0].strip()
                            for r in rows if isinstance(r, dict)} - {""})
            except Exception:
                n, cats = 0, 0
            up = _tx.dated() if _tx.source() == "user" else bundled_at
            i.update(count=n, unit="건", detail=f"분류 {cats}개",
                     updated=up, stale=False)
        else:
            try:
                rl = _j.loads((ROOT_DATA / "disclosure_rules.json").read_text(encoding="utf-8"))
                n = len(rl.get("EVENTS") or []) if isinstance(rl, dict) else len(rl)
                hol = len(rl.get("HOLIDAYS") or []) if isinstance(rl, dict) else 0
            except Exception:
                n, hol = 0, 0
            i.update(count=n, unit="건", detail=f"휴일 {hol}일",
                     updated="", stale=False)
        out.append(i)
    return {"ok": True, "datasets": out}


@router.post("/datasets/refresh")
def datasets_refresh(payload: dict = Body(default={})):
    from core.dart import listed
    what = str((payload or {}).get("id") or "").strip()
    out: dict = {"ok": True}
    if what in ("companies", "all"):
        out["companies"] = listed.refresh_markets()
    if what in ("corp", "all"):
        out["corp"] = listed.refresh_corp_codes()
    if what in ("financials", "all"):
        out["financials"] = listed.refresh()
    if what in ("dart_catalog", "all"):
        from core.dart import catalog as _c
        out["dart_catalog"] = _c.fetch()
    if what in ("kicpa_checklists", "all"):
        from core import checklists as _cl
        out["kicpa_checklists"] = _cl.update()
    part = next((d.get("part") for d in DATASETS
                 if d["id"] == what and d.get("part")), "")
    if part:
        from server import bootstrap
        bootstrap.start_background(parts={part}, refresh=True)
        out["started"] = part
    if len(out) == 1:
        raise HTTPException(400, f"받을 수 없는 자료입니다: {what or '(없음)'}")
    return out


@router.post("/datasets/every")
def datasets_every(payload: dict = Body(...)):
    p = payload or {}
    ids = {d["id"] for d in DATASETS}
    cfg = ss.load_config() or {}
    every = dict(cfg.get("refresh_days") or {})
    for k, v in (p.get("every") or {}).items():
        if k not in ids:
            continue
        try:
            n = max(0, min(int(v), 365))
        except Exception:
            continue
        every[k] = n
    ss.save_config({"refresh_days": every, "refresh_defaults_seen": True})
    return {"ok": True, "every": every}


def _same_origin(request: Request, what: str) -> None:
    from urllib.parse import urlsplit
    origin = request.headers.get("origin")
    if origin and urlsplit(origin).netloc != request.url.netloc:
        raise HTTPException(403, f"KINDart 화면에서 {what}.")


@router.get("/desktop")
def desktop_state():
    from core import desktop
    return {"ok": True, **desktop.state()}


@router.post("/desktop/autostart")
def desktop_autostart(request: Request, payload: dict = Body(...)):
    _same_origin(request, "자동 실행을 바꿔주세요")
    from core import desktop
    try:
        return desktop.set_autostart(bool((payload or {}).get("on")))
    except (ValueError, OSError) as exc:
        raise HTTPException(400, str(exc))


@router.post("/desktop/shortcuts")
def desktop_shortcuts(request: Request):
    _same_origin(request, "바로가기를 만들어주세요")
    from core import desktop
    try:
        out = desktop.create_shortcuts()
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        raise HTTPException(400, str(exc))
    plat = desktop.state()["platform"]
    out["message"] = {"win": "바탕화면과 시작 메뉴에 만들었습니다. 작업 표시줄에는 시작 메뉴의 KINDart를 우클릭해 고정하세요.",
                      "mac": "바탕화면에 만들었습니다. Dock에는 바탕화면의 KINDart를 끌어다 놓으세요."}.get(
                          plat, "바탕화면과 앱 목록에 만들었습니다.")
    return out


@router.post("/engines/install")
def install_engine(request: Request, payload: dict = Body(...)):
    from urllib.parse import urlsplit
    origin = request.headers.get("origin")
    if origin and urlsplit(origin).netloc != request.url.netloc:
        raise HTTPException(403, "KINDart 화면에서 설치 창을 열어주세요.")
    from server.agent_auth import open_install
    try:
        return open_install(str(payload.get("engine") or ""))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except (OSError, subprocess.SubprocessError):
        raise HTTPException(503, "설치 창을 열지 못했습니다. 표시된 명령을 터미널에서 실행하세요.")


@router.post("/engines/login")
def login_engine(request: Request, payload: dict = Body(...)):
    from urllib.parse import urlsplit

    origin = request.headers.get("origin")
    if origin and urlsplit(origin).netloc != request.url.netloc:
        raise HTTPException(403, "KINDart 화면에서 로그인 창을 열어주세요.")
    from server.agent_auth import open_login

    try:
        return open_login(str(payload.get("engine") or ""))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except (OSError, subprocess.SubprocessError):
        raise HTTPException(
            503, "로그인 창을 열지 못했습니다. 표시된 명령을 터미널에서 실행하세요."
        )


@router.get("/knowledge")
def knowledge_get(id: int = 0, run: str = "", compare: str = ""):
    from core import knowledge_history as kh

    try:
        if run:
            return kh.compare(run, compare) if compare else kh.run_info(run)
        return kh.detail(id) if id else kh.overview()
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/knowledge")
def knowledge_change(payload: dict = Body(...)):
    from core import knowledge_history as kh

    try:
        action = payload.get("action")
        if action == "submit":
            return {"id": kh.submit(payload)}
        return {
            "id": kh.decide(
                int(payload.get("id", 0)),
                action,
                str(payload.get("reason", "")),
                payload.get("expected"),
            )
        }
    except (ValueError, TypeError, KeyError, SyntaxError) as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/knowledge/replay")
async def knowledge_replay(request: Request, payload: dict = Body(...)):
    from contextlib import ExitStack
    from fastapi import UploadFile
    from core import knowledge_history as kh
    from server.api import research, works
    import time, uuid

    if payload.get("confirmed") is not True:
        raise HTTPException(400, "별도 실행에 동의해야 합니다.")
    try:
        old = kh.run_info(str(payload.get("run", "")))
        work = works._load(old["tid"]) or {}
        sources = kh.replay_inputs(old, work)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    d = old["details"]
    question = d["question"]
    if old["kind"] == "research":
        with ExitStack() as stack:
            files = [
                UploadFile(file=stack.enter_context(path.open("rb")), filename=name)
                for name, path in sources.items()
            ]
            result = await research.create_research(request, question, "", "", files)
    else:
        tid = "wt_" + uuid.uuid4().hex[:16]
        folder = kh.workspace() / "disclosure" / ("재검증-" + tid)
        folder.mkdir(parents=True)
        for name, path in sources.items():
            shutil.copyfile(path, folder / name)
        works._save(
            dict(
                tid=tid,
                title="재검증 " + d["document"],
                dir=str(folder),
                document=str(folder / d["document"]),
                created=time.strftime("%Y-%m-%dT%H:%M:%S"),
                status="작성중",
                activity=[],
            )
        )
        result = works.fire_work(
            request, tid, dict(instructions=question, role=d["role"])
        )
        result["tid"] = tid
    with kh.db() as c:
        c.execute("INSERT INTO replays VALUES(?,?)", (result["run_id"], old["run"]))
    return result

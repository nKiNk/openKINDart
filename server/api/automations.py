from __future__ import annotations

import json
from pathlib import Path
from datetime import datetime

from fastapi import APIRouter, Body, HTTPException, Request

from core.contrib import incoming as _inc
from core.config import home as _home
from core.automations import dates, promote, runner, promotion
from server import schedule
from core.automations import store as au
from core.skills import store as sk

router = APIRouter(prefix="/api/automations", tags=["automations"])


def _brief(m: dict) -> dict:
    last = m.get("last") or {}
    spec = m.get("schedule", "")
    nxt = schedule.next_after(spec, datetime.now()) if spec and schedule.valid(spec) and m.get("enabled", True) else None
    params = []
    for p in (m.get("params") or []):
        p = dict(p)
        if not p.get("secret"):
            ref = _secret_ref(str(p.get("key") or ""), str(p.get("label") or ""))
            if ref:
                p["secret"] = ref
                p["help"] = "환경설정에 저장된 키를 씁니다"
        params.append(p)
    return {"name": m.get("name"), "summary": m.get("summary", ""),
            "params": params, "schedule": m.get("schedule", ""),
            "schedule_ko": schedule.describe(m.get("schedule", "")),
            "next_run": nxt.isoformat(timespec="minutes") if nxt else None,
            "enabled": m.get("enabled", True), "runs": m.get("runs", 0),
            "timeout": runner.timeout_of(m), "running": bool(runner.running(m.get("name") or "")),
            "source": m.get("source", ""), "notes": m.get("notes", ""),
            "pipeline": m.get("pipeline") or [],
            "last": {"ts": last.get("ts", ""), "ok": last.get("ok"),
                     "took": last.get("took"), "files": last.get("files") or [],
                     "reason": [_reason_line(last.get("stderr") or "")]}
            if last else None}


def _reason_line(stderr: str) -> str:
    ls = [x.strip() for x in (stderr or "").strip().splitlines() if x.strip()]
    if not ls:
        return ""
    guide = next((x for x in reversed(ls) if x.startswith("[안내]")), "")
    core = ls[0]
    argument_error = next((x for x in reversed(ls) if ': error:' in x), '')
    if argument_error:
        core = argument_error
    elif core.startswith("Traceback"):
        core = next((x for x in reversed(ls)
                     if not x.startswith(("[안내]", "File ", "Traceback"))), core)
    return (core + ((" · " + guide) if guide else ""))[:160]


def _candidates() -> list[dict]:
    have = {au.slug(value) for m in au.list_all() for value in (m["name"], m.get("source")) if value}
    out = []
    for s in sk.list_skills():
        if not s.get("automatable") or au.slug(s["name"]) in have:
            continue
        if s.get("no_candidate"):
            continue
        out.append({"skill": s["name"], "when_to_use": s.get("when_to_use", ""),
                    "script": s.get("script", ""), "missing": s.get("missing", ""),
                    "sources": s.get("sources") or []})
    return out


def _adopted() -> list[dict]:
    have = {au.slug(value) for m in au.list_all() for value in (m["name"], m.get("source")) if value}
    out = []
    for s in sk.list_skills():
        if not s.get("from_catalog") or s.get("automatable"):
            continue
        if au.slug(s["name"]) in have or s.get("no_candidate"):
            continue
        st = _shared_settings(s["name"])
        out.append({"skill": s["name"], "when_to_use": s.get("when_to_use", ""),
                    "risk": s.get("risk", ""),
                    "refs": list(s.get("refs") or []),
                    "settings": bool(st),
                    "settings_params": len((st or {}).get("params") or []),
                    "settings_name": (st or {}).get("name") or ""})
    return out


def _shared_settings(skill_name: str) -> dict | None:
    from core.skills import attach
    p = attach.ref_dir(_home(), skill_name) / attach.SETTINGS_FILE
    if not p.is_file():
        return None
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None
    return d if isinstance(d, dict) and d.get("kindart_settings") and d.get("pipeline") else None


@router.post("/register-shared")
def register_shared(payload: dict = Body(default={})):
    from core.skills import attach
    skill = str((payload or {}).get("skill") or "").strip()
    s = sk.get(skill)
    if not s:
        raise HTTPException(404, "그런 스킬이 없습니다.")
    st = _shared_settings(skill)
    if not st:
        raise HTTPException(400, "작성자 설정이 없는 스킬입니다 — [자동 작업 설정]으로 등록하세요.")
    d = attach.ref_dir(_home(), skill)
    entry = str(st["pipeline"][0])
    if not (d / entry).is_file():
        raise HTTPException(400, f"실행 파일이 없습니다: {entry}")
    blocked = []
    for f in sorted(d.rglob("*.py")):
        r = _inc.inspect(f.read_text(encoding="utf-8", errors="replace"))
        if r["block"]:
            blocked.append(f.relative_to(d).as_posix())
    if blocked:
        raise HTTPException(400, "코드를 확인해야 합니다: " + ", ".join(blocked))
    name = str((payload or {}).get("name") or st.get("name") or skill).strip()
    if au.load(name):
        raise HTTPException(409, f"같은 이름의 자동 작업이 있습니다: {name}")
    try:
        plan = promotion.bundle(d, entry)
    except (ValueError, SyntaxError) as e:
        raise HTTPException(422, str(e)) from e
    params = _redact_secrets([dict(p) for p in (st.get("params") or [])])
    known = {p.get("key") for p in params}
    for p in plan.get("params") or []:
        if p.get("key") not in known:
            params.append(p)
    defaults = {p["key"]: p.get("default", "") for p in params if p.get("key")}
    defaults.update({k: v for k, v in (st.get("defaults") or {}).items() if k in defaults and v not in (None, "")})
    for p in params:
        if p.get("key") in defaults and not p.get("secret"):
            p["default"] = defaults[p["key"]]
    meta = {"name": name, "summary": st.get("summary", "") or s.get("when_to_use", ""), "source": skill,
            "params": params, "defaults": defaults, "pipeline": plan["pipeline"],
            "contract": st.get("contract") or plan.get("contract", {}),
            "expected": st.get("expected") or [], "output_rules": st.get("output_rules") or [],
            "output_mode": st.get("output_mode", "files"), "schedule": "",
            "timeout": st.get("timeout") or 900,
            "workspace": str(_home() / "workspace" / "automations" / au.slug(name)),
            "notes": "작성자 설정으로 등록. 첫 실행 결과를 확인한 뒤 주기를 정하세요."}
    au.save_pipeline(meta, plan["files"])
    runner.workspace_of(meta).mkdir(parents=True, exist_ok=True)
    return {"ok": True, "name": name, "params": len(params)}


@router.get("")
def list_all():
    drafts = promotion.listing()
    preparing = {d['source'] for d in drafts if not d.get('editing')}
    return {"ok": True, "items": [_brief(m) for m in au.list_all()],
            "candidates": [c for c in _candidates() if c['skill'] not in preparing],
            "adopted": [c for c in _adopted() if c['skill'] not in preparing],
            "hidden": [{"skill": s['name']} for s in sk.list_skills()
                       if s.get('no_candidate') and (s.get('automatable') or s.get('from_catalog'))],
            "date_tokens": dates.TOKEN_HELP, "drafts": drafts}


@router.post("/tryout")
def tryout(payload: dict = Body(...)):
    name = str((payload or {}).get("skill") or "").strip()
    s = sk.get(name)
    if not s:
        raise HTTPException(404, f"스킬을 찾을 수 없습니다: {name}")
    body = str(s.get("body") or "")
    risk = _inc.inspect(body)
    if not risk["ok"]:
        raise HTTPException(400, "돌리지 않았습니다 · " + _inc.summary(risk))
    refs = list(s.get("refs") or [])
    head = (f"받은 스킬 [{name}] 의 절차서를 시운전한다. "
            "절차를 따르되 아래 [시운전 규칙]이 절차서보다 우선한다.")
    tail = ""
    if refs:
        from core.skills import attach
        d = attach.ref_dir(_home(), name)
        tail = ("\n\n[참고 스크립트] " + str(d) + "\n"
                + "\n".join(f"- {r}" for r in refs)
                + "\n먼저 읽어라. 그대로 돌리지 말고 이 환경에 맞게 고쳐 쓴다"
                  " — 경로·키·한도가 만든 사람 것이다.")
    return {"ok": True, "skill": name, "warn": risk["warn"], "refs": refs,
            "prompt": f"{head}\n\n{body}{tail}{TRYOUT_RULES}"}


TRYOUT_RULES = (
    "\n\n[시운전 규칙: 절차 검증이 목적이다. 전체 수집이 아니다]\n"
    "1) 조회 범위를 최소로 줄여라. 기간 조건은 최근 7일, 대상·건수 조건은 "
    "표본 3건 이내. 절차서가 더 긴 기간을 요구해도 시운전에서는 이 표본이 "
    "우선이다.\n"
    "2) 기간·대상·건수는 반드시 스크립트 인자로 남겨라(기본값=시운전 표본). "
    "하드코딩하면 본 실행에서 늘릴 수 없다.\n"
    "3) 표본이 절차 끝까지 통과하면 즉시 보고서를 쓰고 종료하라. 범위를 "
    "늘려 다시 돌리지 마라.\n"
    "4) 보고서에 시운전 표본 범위와, 본 실행 때 늘릴 인자·권장값을 명시하라.\n"
    "5) 같은 데이터를 두 번 수집하지 마라. 작업 폴더에 이미 있는 산출물은 "
    "재사용한다.\n")


@router.post("/promote")
def promote_research(payload: dict = Body(...)):
    from pathlib import Path as _P

    from server.api.works import _load
    tid = str((payload or {}).get("tid") or "").strip()
    if not tid:
        raise HTTPException(400, "tid 가 필요합니다.")
    work = _load(tid)
    base = _P(work.get("dir") or "")
    if not base.is_dir():
        raise HTTPException(404, "작업 폴더가 없습니다.")
    scripts = sorted(
        (f for f in base.rglob("*.py")
         if not any(seg.startswith(".") or seg in ("site-packages", "__pycache__",
                                                   "node_modules", "venv", ".venv")
                    for seg in f.relative_to(base).parts)),
        key=lambda f: f.stat().st_mtime, reverse=True)
    rels = [str(f.relative_to(base)) for f in scripts]
    if not rels:
        raise HTTPException(422, "작업 폴더에 스크립트(.py)가 없어 승격할 수 없습니다.")


    q = str(work.get("question") or work.get("title") or "")
    name = str((payload or {}).get("name") or "").strip()         or (str(work.get("title") or "자동 작업").replace("리서치: ", "")[:40])
    pick = str((payload or {}).get("script") or "").strip()
    order_note = ""
    if not pick and len(rels) == 1:
        pick = rels[0]
    if not pick:
        from server.api.ask import start_job, step
        from core.config import home as _home2
        root_p = _home2()

        def _work_p(job):
            step(job, f"접수 · 스크립트 {len(rels)}개")
            got = _judge_runner(base, q, rels[:20], _heads(scripts, base), job=job)
            pick2 = (got or {}).get("script") or ""
            order2 = str((got or {}).get("order") or "")
            name2 = str((got or {}).get("name") or name)[:40]
            if pick2 and pick2 not in rels:
                tail = pick2.replace(chr(92), "/").rsplit("/", 1)[-1]
                hit = [r for r in rels
                       if r.replace(chr(92), "/").rsplit("/", 1)[-1] == tail]
                pick2 = hit[0] if len(hit) == 1 else ""
            if pick2 not in rels:
                raise RuntimeError("AI 판정을 못 불러 승격하지 못했습니다. "
                                   "환경설정 AI 에이전트의 [지금 확인]으로 점검하세요.")
            step(job, f"대표 러너 판정 · {pick2}")
            _register_promoted(work, tid, name2, pick2, order2, q)
            step(job, f"등록 · {name2}")
            try:
                import time as _t2
                w2 = _load(tid, root_p)
                if w2 is not None:
                    w2.setdefault("activity", []).append(
                        {"role": "system",
                         "text": f"자동 작업 후보로 승격: {name2} ({pick2})",
                         "ts": _t2.strftime("%Y-%m-%dT%H:%M:%S")})
                    from server.api.works import _save as _wsave2
                    _wsave2(w2, root_p)
            except Exception:
                pass
            return {"name": name2, "script": pick2}

        return {"ok": True, "ask": start_job("자동 작업으로 승격", tid, _work_p)["id"]}
    if pick not in rels:
        raise HTTPException(404, f"그 스크립트가 없습니다: {pick}")
    _register_promoted(work, tid, name, pick, order_note, q)
    return {"ok": True, "name": name, "script": pick}


def _register_promoted(work: dict, tid: str, name: str, pick: str,
                       order_note: str, q: str) -> None:
    body = (f"## 언제\n{q[:300]}\n\n## 순서\n"
            + (order_note + "\n" if order_note else
               f"1. run_command 로 `{pick}` 를 실행한다 (인자는 미리보기에서 확인)\n"
               f"2. 산출물을 확인하고 보고서를 갱신한다\n")
            + "\n## 함정\n- 강제 승격한 스킬 — 시운전으로 인자·경로를 확인할 것")
    sk.save({"name": name, "when_to_use": q[:120] or name,
             "tools": ["run_command"], "why": "사용자 강제 승격",
             "automatable": True, "script": pick,
             "missing": "시운전으로 인자·하드코딩 확인",
             "sources": [tid], "body": body}, pending=False)


def _heads(scripts, base) -> dict:
    out = {}
    for f in scripts[:20]:
        try:
            head = "\n".join(
                f.read_text(encoding="utf-8", errors="replace").splitlines()[:12])[:500]
        except Exception:
            head = "(읽기 실패)"
        out[str(f.relative_to(base))] = head
    return out


def _judge_runner(base, question: str, rels: list, heads: dict,
                  job: dict | None = None) -> dict | None:
    try:
        import json as _js

        from core import settings_store as ss
        from server.adapters.agent import api_runner as ar
        from server.adapters.agent.engines import resolve_model
        from core.config import Settings
        st = Settings.load()
        key = (ss.load_secrets().get(f"{st.engine}_api_key") or "")
        if ar.needs_key(st.engine) and not key:
            return None
        blocks = "\n\n".join(f"### {r}\n{heads.get(r) or '(내용 없음)'}" for r in rels)
        prompt = (
            "다음 조사를 자동 작업(사람 개입 없는 스크립트 실행)으로 굳힌다. "
            "스크립트 중 **매번 실행할 대표 러너 하나**를 골라라. 수집→가공→보고처럼 "
            "여러 개를 차례로 돌려야 하면 그 순서를 번호 목록으로 적어라.\n\n"
            f"[조사 지시]\n{question[:800]}\n\n[스크립트 머리]\n{blocks}\n\n"
            '[출력 — JSON 하나만]\n'
            '{"script": "대표 러너 상대경로(목록에 있는 그대로)", '
            '"order": "여러 개를 차례로 돌려야 하면 번호 목록(마크다운), 아니면 \"\"", '
            '"name": "자동 작업 이름 — 한국어 명사형 짧게"}')
        if job is not None:
            from server.api.ask import ask_in_job
            raw = ask_in_job(job, prompt, what="대표 러너 판정")
        else:
            raw = ar.ask_once(st.engine, key, resolve_model(st.engine, st.model),
                              prompt, tid="promote-judge")
        i, j = raw.find("{"), raw.rfind("}")
        return _js.loads(raw[i:j + 1]) if i >= 0 and j > i else None
    except Exception:
        if job is not None:
            raise
        return None


@router.get("/{name}/preview")
def preview_params(name: str):
    m = au.load(name)
    if not m:
        raise HTTPException(404, "그런 자동 작업이 없습니다.")
    d = m.get("defaults") or {}
    return {"ok": True, "resolved": dates.resolve_params(d),
            "relative": {k: v for k, v in d.items() if dates.is_relative(v)}}


@router.get("/{name}")
def get_one(name: str):
    m = au.load(name)
    if not m:
        raise HTTPException(404, "그런 자동 작업이 없습니다.")
    return {"ok": True, **_brief(m), "code": au.code_of(name),
            "dir": str(runner.workspace_of(m)),
            "revisions": m.get("revisions") or [],
            "versions": au.versions(name),
            "history": au.runs(name, limit=20),
            "asks": _asks_of(name)}


def _asks_of(name: str) -> list[dict]:
    from server.api.ask import ask_log
    try:
        items = ask_log(target=name, limit=30)["items"]
    except Exception:
        return []
    return [{"id": a.get("id"), "ts": a.get("ts"), "label": a.get("label"), "status": a.get("status"),
             "took": a.get("took"), "error": a.get("error", ""),
             "summary": next((s.get("text") for s in reversed(a.get("steps") or []) if "저장" in str(s.get("text"))), "")}
            for a in items]


@router.post("/{name}/run")
def run_one(name: str, payload: dict = Body(default={})):
    from core import settings_store as ss
    m = au.load(name)
    if not m:
        raise HTTPException(404, "그런 자동 작업이 없습니다.")
    typed = (payload or {}).get("params") or {}
    if typed:
        keys = {str(p.get("key") or "") for p in (m.get("params") or [])
                if not p.get("secret") and p.get("mode", "exposed") == "exposed"}
        d = dict(m.get("defaults") or {})
        changed = False
        for k, v in typed.items():
            if k in keys and str(d.get(k, "")) != str(v):
                d[k] = v
                changed = True
        if changed:
            m["defaults"] = d
            for p in m.get("params") or []:
                if p.get("key") in d and not p.get("secret"):
                    p["default"] = d[p["key"]]
            au.save(m)
            m = au.load(name)
    allowed = {p["key"] for p in m.get("params", []) if p.get("mode", "exposed") == "exposed" and not p.get("secret")}
    params = _fill_secrets(m, {**(m.get("defaults") or {}), **{k: v for k, v in typed.items() if k in allowed}})
    from core.config import Settings as _S
    out = runner.run_async(name, params, env=ss.agent_env(_S.load().engine),
                           trigger="manual")
    if not out.get("ok"):
        raise HTTPException(409 if "실행 중" in (out.get("reason") or "") else 400,
                            out.get("reason") or "실행에 실패했습니다.")
    return out


@router.post("/{name}/cancel")
def cancel_run(name: str):
    if not au.load(name):
        raise HTTPException(404, "그런 자동 작업이 없습니다.")
    return {"ok": runner.request_cancel(name)}


@router.get("/{name}/status")
def status(name: str):
    m = au.load(name)
    if not m:
        raise HTTPException(404, "그런 자동 작업이 없습니다.")
    return {"ok": True, "running": runner.running(name),
            "last": au.last_run(name), "timeout": runner.timeout_of(m)}


@router.post("/{name}/timeout")
def set_timeout(name: str, payload: dict = Body(default={})):
    m = au.load(name)
    if not m:
        raise HTTPException(404, "그런 자동 작업이 없습니다.")
    try:
        m["timeout"] = int((payload or {}).get("timeout") or runner.TIMEOUT)
    except Exception:
        raise HTTPException(400, "초 단위 숫자를 넣으세요.")
    au.save(m)
    return {"ok": True, "timeout": runner.timeout_of(au.load(name))}


@router.post("/{name}/schedule")
def set_schedule(name: str, payload: dict = Body(default={})):
    m = au.load(name)
    if not m:
        raise HTTPException(404, "그런 자동 작업이 없습니다.")
    spec = str((payload or {}).get("schedule") or "").strip()
    if not schedule.valid(spec):
        raise HTTPException(400, "주기 형식이 아닙니다 — 예: daily 09:00 · weekly 0 09:00 · monthly 15 09:00")
    m["schedule"] = spec
    if "enabled" in (payload or {}):
        m["enabled"] = bool(payload["enabled"])
    import time as _t
    m["scheduled_from"] = _t.strftime("%Y-%m-%dT%H:%M:%S")
    au.save(m)
    return {"ok": True, **_brief(au.load(name))}


@router.post("/{name}/code")
def set_code(name: str, payload: dict = Body(default={})):
    m = au.load(name)
    if not m:
        raise HTTPException(404, "그런 자동 작업이 없습니다.")
    code = str((payload or {}).get("code") or "")
    if not code.strip():
        raise HTTPException(400, "코드가 비어 있습니다.")
    au.save(m, code=code)
    return {"ok": True}


@router.get("/{name}/files")
def list_files(name: str):
    m = au.load(name)
    if not m:
        raise HTTPException(404, "그런 자동 작업이 없습니다.")
    ws = runner.workspace_of(m)
    if not ws.is_dir():
        return {"ok": True, "dir": str(ws), "files": []}
    out = []
    hidden = 0
    for p in sorted(ws.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(ws)
        if any(part.startswith(".") for part in rel.parts):
            hidden += 1
            continue
        out.append({"name": p.name, "rel": str(rel), "size": p.stat().st_size})
    return {"ok": True, "dir": str(ws), "files": out, "hidden": hidden}


@router.get("/{name}/files/{rel:path}")
def get_file(name: str, rel: str, download: bool = False, preview: str = ""):
    import mimetypes
    import urllib.parse
    from fastapi.responses import FileResponse
    m = au.load(name)
    if not m:
        raise HTTPException(404, "그런 자동 작업이 없습니다.")
    base = runner.workspace_of(m).resolve()
    target = (base / rel).resolve()
    if base != target and base not in target.parents:
        raise HTTPException(400, "폴더 밖 경로입니다.")
    if not target.is_file():
        raise HTTPException(404, "그런 파일이 없습니다.")
    if preview:
        from server.file_preview import sheet, document
        return sheet(target) if preview == 'sheet' else document(target)
    mt = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    fn = urllib.parse.quote(target.name)
    headers = {"Content-Disposition":
               ("attachment" if download else "inline") + f"; filename*=UTF-8''{fn}"}
    return FileResponse(target, media_type=mt, headers=headers)


@router.post("/{name}/reveal")
def reveal(name: str):
    import subprocess
    import sys as _sys
    m = au.load(name)
    if not m:
        raise HTTPException(404, "그런 자동 작업이 없습니다.")
    ws = runner.workspace_of(m)
    ws.mkdir(parents=True, exist_ok=True)
    cmd = (["open", str(ws)] if _sys.platform == "darwin"
           else (["explorer", str(ws)] if _sys.platform.startswith("win")
                 else ["xdg-open", str(ws)]))
    try:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:
        raise HTTPException(400, f"폴더를 열지 못했습니다: {type(e).__name__}")
    return {"ok": True, "dir": str(ws)}


@router.post("/{name}/revise")
def revise(name: str, payload: dict = Body(default={})):
    m = au.load(name)
    if not m:
        raise HTTPException(404, "그런 자동 작업이 없습니다.")
    note = str((payload or {}).get("note") or "").strip()
    if not note:
        raise HTTPException(400, "무엇을 고칠지 적어 주세요.")
    pipeline = m.get("pipeline") or []
    stage = str((payload or {}).get("file") or "").strip()
    if pipeline:
        stage = stage or pipeline[-1]
        if stage not in pipeline:
            raise HTTPException(404, f"그 단계 파일이 없습니다: {stage}")
        cur = au.stage_code(name, stage)
    else:
        stage = ""
        cur = au.code_of(name)
    if not cur:
        raise HTTPException(400, "고칠 코드가 없습니다.")
    try:
        prompt = promote.build_revise_prompt(cur, m.get("params") or [], note)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e

    from server.api.ask import ask_in_job, start_job, step

    def _work(job):
        step(job, "접수 · " + (f"{stage} · " if stage else "")
                  + f"인자 {len(m.get('params') or [])}개 · 코드 {cur.count(chr(10)) + 1}줄")
        raw = ask_in_job(job, prompt, what="코드 고치기 요청")
        got, code = _merge_revision(job, name, cur, prompt, raw, ask_in_job, step)
        got["code"] = code
        bad = [x for x in promote.check_code(code, got.get("params") or m.get("params") or [])
               if not x.startswith("인자 ")]
        if bad:
            raise RuntimeError("고친 코드가 규약을 어겼습니다: " + " · ".join(bad))
        step(job, f"결과 해석 · 조각 {len(got.get('edits') or [])}개 · 인자 {len(got.get('params') or [])}개 · "
                  f"코드 {code.count(chr(10)) + 1}줄")
        bak = au.backup_code(name, stage)
        from copy import deepcopy
        previous_meta = deepcopy(m)
        params = _keep_defaults(m.get("params") or [],
                                _redact_secrets(got.get("params") or m.get("params") or []))
        m["params"] = params
        m["defaults"] = {p.get("key"): p.get("default", "") for p in params if p.get("key")}
        if got.get("summary"):
            m["summary"] = got["summary"]
        if got.get("notes"):
            m["notes"] = got["notes"]
        m.setdefault("revisions", [])
        m["revisions"] = (m["revisions"] + [{"ts": _now(), "note": note,
                                             "file": stage,
                                             "summary": got.get("summary", "")}])[-20:]
        if stage:
            au.save(m)
            au.save_stage(name, stage, got["code"])
            step(job, f"저장 · {stage} 교체 · 이전 판 보관")
        else:
            au.save(m, code=got["code"])
            step(job, "저장 · run.py 교체 · 이전 판 보관")
        step(job, "시운전 실행")
        from core.automations import runner as _rn
        rec = _rn.run(name, params=_fill_secrets(m, m.get("defaults") or {}),
                      trigger="repair_trial")["run"]
        for pnote in (rec.get("prep") or []):
            step(job, pnote)
        if rec.get("runtime"):
            step(job, f"실행기 · {rec['runtime']}")
        if rec.get("ok"):
            step(job, f"시운전 통과 · {rec.get('took', 0)}초 · "
                      f"산출물 {len(rec.get('files') or [])}개")
        else:
            why = _reason_line(rec.get("stderr") or "") or "사유 없음"
            if bak is not None and au.restore(name, bak.name):
                au.save(previous_meta)
                step(job, "시운전 실패 · 이전 판으로 되돌림 · 고친 코드는 [이전 판]에 보관")
                raise RuntimeError("고친 코드가 시운전에서 실패해 이전 판으로 되돌렸습니다: " + why[:160])
            step(job, "시운전 실패")
            raise RuntimeError("고친 코드가 시운전에서 실패했습니다: " + why[:160]
                               + " — [이전 판]으로 되돌릴 수 있습니다.")
        return {"summary": got.get("summary", ""), "name": name}

    return {"ok": True, "ask": start_job("코드 고치기", name, _work)["id"]}


def _merge_revision(job, name, cur, prompt, raw, ask_in_job, step):
    got = promote.parse_edits(raw)
    if not got:
        _dump_raw(f"revise:{name}", raw)
        raise RuntimeError("수정 결과를 읽지 못했습니다 — 답이 정해진 형식(JSON + edit 조각)이 아닙니다.")
    if not got["edits"]:
        if got["code"]:
            step(job, "조각 대신 전체 코드를 받음")
            return got, got["code"]
        raise RuntimeError("고칠 조각이 없습니다 — 요청을 더 구체적으로 적어 주세요.")
    try:
        return got, promote.apply_edits(cur, got["edits"])
    except ValueError as e:
        step(job, f"조각이 안 맞음 · {e} · 다시 요청")
        raw2 = ask_in_job(job, prompt + f"\n\n[이전 답의 문제] {e}\nOLD 는 위 [지금 코드]에 글자 그대로 "
                                        "한 번만 있는 구간이어야 한다. 조각을 다시 내라(설명 JSON 포함).",
                          what="코드 고치기 재요청")
        got2 = promote.parse_edits(raw2)
        if not got2 or not (got2["edits"] or got2["code"]):
            _dump_raw(f"revise:{name}", raw2)
            raise RuntimeError("고칠 자리를 찾지 못했습니다: " + str(e))
        if not got2["edits"]:
            return got2, got2["code"]
        try:
            return got2, promote.apply_edits(cur, got2["edits"])
        except ValueError as e2:
            raise RuntimeError("고칠 자리를 찾지 못했습니다: " + str(e2))


@router.get("/{name}/versions")
def list_versions(name: str):
    if not au.load(name):
        raise HTTPException(404, "그런 자동 작업이 없습니다.")
    return {"ok": True, "versions": au.versions(name)}


@router.post("/{name}/restore")
def restore_version(name: str, payload: dict = Body(default={})):
    f = str((payload or {}).get("file") or "")
    if not au.restore(name, f):
        raise HTTPException(404, "그런 판이 없습니다.")
    return {"ok": True}


@router.post("/{name}/remove")
def remove(name: str):
    return {"ok": au.remove(name)}


@router.post("/upload")
async def upload(request: Request):
    form = await request.form()
    up = form.get("file")
    if up is None or not getattr(up, "filename", ""):
        raise HTTPException(400, "파이썬 파일(.py)을 올려 주세요.")
    fname = Path(str(up.filename)).name
    if not fname.lower().endswith(".py"):
        raise HTTPException(400, f"파이썬 파일만 받습니다 — 받은 것: {fname}")
    code = (await up.read()).decode("utf-8", errors="replace")
    if not code.strip():
        raise HTTPException(400, "파일이 비어 있습니다.")
    purpose = str(form.get("purpose") or "").strip()

    import tempfile
    with tempfile.TemporaryDirectory() as td:
        source = Path(td)
        (source / fname).write_text(code, encoding='utf-8')
        try:
            plan = promotion.bundle(source, fname)
            d = promotion.create(str(form.get('name') or Path(fname).stem), '업로드:' + fname,
                                 source, plan, _redact_secrets(plan['params']))
            d['summary'] = purpose
            promotion.save(d)
            return {'ok': True, 'draft': promotion.public(d)}
        except (ValueError, SyntaxError) as e:
            raise HTTPException(422, str(e)) from e


def _build_pipeline(src_dir, main_name: str) -> dict | None:
    return promotion.bundle(src_dir, main_name)


def _carry_data(src_dir, auto_name: str) -> list[str]:
    import shutil as _sh3

    from core.automations import runner as _rn
    out = []
    try:
        meta = au.load(auto_name) or {"name": auto_name}
        ws = _rn.workspace_of(meta)
        ws.mkdir(parents=True, exist_ok=True)
        for f in sorted(Path(src_dir).glob("*.csv")):
            try:
                if f.stat().st_size <= 50 * 1024 * 1024:
                    _sh3.copyfile(f, ws / f.name)
                    out.append(f.name)
            except OSError:
                continue
    except Exception:
        return out
    return out


@router.post("/dismiss")
def dismiss_candidate(payload: dict = Body(default={})):
    name = str((payload or {}).get("skill") or "").strip()
    s = sk.get(name)
    if not s:
        raise HTTPException(404, "그런 스킬이 없습니다.")
    s["no_candidate"] = True
    sk.save(s, pending=False)
    return {"ok": True}


@router.post("/restore-candidate")
def restore_candidate(payload: dict = Body(default={})):
    name = str(payload.get("skill") or "").strip()
    skill = sk.get(name)
    if not skill:
        raise HTTPException(404, "그런 스킬이 없습니다.")
    skill.pop("no_candidate", None)
    sk.save(skill, pending=False)
    return {"ok": True}


@router.post("/adopt-code")
def adopt_code(payload: dict = Body(default={})):
    from core.automations import argshim
    from core.skills import attach

    name = str((payload or {}).get("skill") or "").strip()
    s = sk.get(name)
    if not s:
        raise HTTPException(404, "그런 스킬이 없습니다.")
    d = attach.ref_dir(_home(), name)
    files = sorted(d.rglob("*.py")) if d.is_dir() else []
    if not files:
        raise HTTPException(400, "이 스킬에는 참고 코드가 없습니다 — [돌려 보기]로 "
                                 "한 번 수행하면 스크립트가 만들어집니다.")
    scripts, blocked = [], []
    for f in files:
        code = f.read_text(encoding="utf-8", errors="replace")
        r = _inc.inspect(code)
        try:
            spec = argshim.analyze(code) or []
        except ValueError:
            spec = []
        scripts.append({"name": f.relative_to(d).as_posix(), "lines": code.count("\n") + 1,
                        "args": len(spec),
                        "block": sorted({h["why"] for h in r["block"]}),
                        "warn": sorted({h["what"] for h in r["warn"]})})
        if r["block"]:
            blocked.append(f.relative_to(d).as_posix())
    def _rank(sc):
        n = sc["name"].lower()
        named = any(k in n for k in ("runner", "main", "cli", "run"))
        return (sc["args"] > 0, named, sc["args"])
    runner_pick = s.get("script") if s.get("script") in {x["name"] for x in scripts} else (max(scripts, key=_rank)["name"] if scripts else "")
    if not (payload or {}).get("accept"):
        return {"ok": True, "skill": name, "scripts": scripts,
                "runner": runner_pick, "blocked": blocked}
    if blocked:
        raise HTTPException(400, "코드를 확인해야 합니다: " + ", ".join(blocked))
    pick = str((payload or {}).get('script') or runner_pick)
    if pick not in {f.relative_to(d).as_posix() for f in files}:
        raise HTTPException(404, '실행 파일을 찾지 못했습니다.')
    try:
        return {'ok': True, 'draft': _prepare_draft(s, d, pick)}
    except (ValueError, SyntaxError) as e:
        raise HTTPException(422, str(e)) from e


def _prepare_draft(skill, src_dir, entry):
    with promotion._LOCK:
        prior = promotion.active(skill['name'])
        if prior:
            return prior
        plan = promotion.bundle(src_dir, entry)
        d = promotion.create(skill['name'], skill['name'], src_dir, plan, _redact_secrets(plan['params']))
        d['summary'] = skill.get('when_to_use') or skill['name']
        promotion.save(d)
        return promotion.public(d)


@router.post("/from-skill")
def from_skill(payload: dict = Body(default={})):
    name = str(payload.get('skill', '')).strip()
    skill = sk.get(name)
    if not skill:
        raise HTTPException(404, '그런 스킬이 없습니다.')
    from core.skills import attach
    refs = attach.ref_dir(_home(), name)
    if skill.get('from_catalog') and refs.is_dir() and list(refs.rglob('*.py')):
        return adopt_code({'skill': name, 'accept': True, 'script': payload.get('script')})
    prior = promotion.active(name)
    if prior:
        return {'ok': True, 'draft': prior}
    code, entry, src_dir = _find_script_at(skill)
    if not code or not src_dir:
        raise HTTPException(400, '원본 스크립트를 찾지 못했습니다.')
    try:
        draft = _prepare_draft(skill, src_dir, entry)
    except (ValueError, SyntaxError) as e:
        raise HTTPException(422, str(e)) from e
    return {'ok': True, 'draft': draft}


def _review_meaning(public_draft, skill, request=""):
    from core.automations import analysis
    from server.api.ask import ask_in_job, start_job, step
    with promotion._LOCK:
        draft = promotion.load(public_draft['id'])
        if draft['state'] == 'analyzing':
            if draft.get('analysis_job'):
                return {'ok': True, 'ask': draft['analysis_job']}
            raise HTTPException(409, '입력 설명 분석이 진행 중입니다.')
        if not analysis.missing(draft):
            return {'ok': True, 'draft': promotion.public(draft)}
        if draft['state'] in {'testing', 'registered', 'discarded'}:
            raise HTTPException(409, '진행 중인 작업을 마친 뒤 분석하세요.')
        draft['state'] = 'analyzing'
        draft['analysis_required'] = True
        draft['analysis_request'] = request
        draft.pop('analysis_error', None)
        promotion.save(draft)
    guidance = skill.get('body', '')
    def work(job):
        from core import execution
        draft['execution_id'] = execution.current_id()
        promotion.save(draft)
        try:
            step(job, '대표 코드·의존 코드와 스킬 지침의 입력 동작 분석')
            response = promote._first_json(ask_in_job(job, promote.meaning_prompt(draft, guidance), what='코드·지침 입력 설명 분석'))
            if response.get('error'):
                raise ValueError(str(response['error']))
            analysis.apply(draft, response.get('fields'), guidance)
            if not draft.get('editing') and not draft.get('form'):
                promotion.recommend(draft, response['fields'])
            draft['analysis_required'] = False
            step(job, '입력 생략 동작·처리 범위와 원문 근거 확인 완료')
        except Exception as exc:
            draft['analysis_error'] = str(exc)
            raise
        finally:
            draft['state'] = 'review'
            promotion.save(draft)
        return {'draft': promotion.public(draft)}
    job = start_job('자동 작업 입력 설명 분석', draft['name'], work)
    draft['analysis_job'] = job['id']
    promotion.save(draft)
    return {'ok': True, 'ask': job['id']}


@router.post('/drafts/{ident}/analyze')
def analyze_draft(ident: str):
    try:
        draft = promotion.load(ident)
        return _review_meaning(draft, sk.get(draft.get('source', '')) or {})
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post('/{name}/review-settings')
def review_settings(name: str):
    try:
        return {'ok': True, 'draft': promotion.edit(name)}
    except ValueError as e:
        raise HTTPException(409, str(e)) from e


@router.get('/drafts/{ident}/code')
def draft_code(ident: str):
    try:
        draft = promotion.load(ident)
        return {'files': draft['files'], 'pipeline': draft['pipeline']}
    except (ValueError, FileNotFoundError) as e:
        raise HTTPException(404, '초안을 찾을 수 없습니다.') from e


@router.get('/drafts/{ident}/files/{rel:path}')
def draft_file(ident: str, rel: str, download: bool = False, preview: str = ""):
    from fastapi.responses import FileResponse
    try:
        draft = promotion.load(ident)
        result = draft.get('result') or {}
        if rel not in {a['path'] for a in result.get('artifacts', [])}:
            raise ValueError('시험 결과 파일이 아닙니다.')
        workspace = Path(result['workspace']).resolve()
        workspace.relative_to(promotion.folder(ident).resolve())
        path = (workspace / rel).resolve()
        path.relative_to(workspace)
        if not path.is_file():
            raise FileNotFoundError(rel)
        if preview:
            from server.file_preview import sheet, document
            return sheet(path) if preview == 'sheet' else document(path)
        return FileResponse(path, filename=path.name if download else None,
                            media_type='application/octet-stream' if download else 'text/plain; charset=utf-8')
    except (ValueError, FileNotFoundError, KeyError) as exc:
        raise HTTPException(404, '시험 결과 파일을 찾을 수 없습니다.') from exc


@router.post('/drafts/{ident}/conditions')
def preview_conditions(ident: str, payload: dict = Body(default={})):
    from core.automations import conditions
    try:
        draft = promotion.load(ident)
        values = {}
        for p in draft['params']:
            field = payload.get('fields', {}).get(p['key'], {})
            values[p['key']] = p.get('default', '') if field.get('mode', p.get('mode')) == 'original' else field.get('value', p.get('default', ''))
        return {'ok': True, **conditions.preview(draft['params'], values, draft.get('contract'))}
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.put('/drafts/{ident}')
def save_draft(ident: str, payload: dict = Body(...)):
    try:
        return {'ok': True, 'draft': promotion.checkpoint(ident, payload.get('form', {}), payload.get('revision', 0))}
    except (ValueError, FileNotFoundError) as e:
        raise HTTPException(409, str(e)) from e


@router.delete('/drafts/{ident}')
def discard_draft(ident: str):
    try:
        promotion.discard(ident)
        return {'ok': True}
    except (ValueError, FileNotFoundError) as e:
        raise HTTPException(409, str(e)) from e


@router.post('/drafts/{ident}/trial')
def trial_draft(ident: str, payload: dict = Body(...)):
    from server.api.ask import start_job, step
    from core import settings_store as ss
    from core.config import Settings
    try:
        promotion.configure(promotion.load(ident), payload)
    except (ValueError, FileNotFoundError) as e:
        raise HTTPException(422, str(e)) from e
    def work(job):
        job['engine'], job['model'] = '프로그램', ''
        step(job, '선택한 설정으로 별도 작업 폴더에서 시험 실행합니다.')
        job['on_cancel'] = lambda: runner.request_cancel('preview-' + ident)
        result = promotion.trial(ident, payload, _fill_secrets, ss.agent_env(Settings.load().engine),
                                 cancelled=lambda: job['status'] == '중단')
        step(job, '시험 실행 통과' if result['state'] == 'passed' else '시험 실행 실패. 초안을 유지합니다.')
        return {'draft': result}
    return {'ok': True, 'ask': start_job('자동 작업 시험 실행', ident, work)['id']}


@router.post('/drafts/{ident}/register')
def register_draft(ident: str, payload: dict = Body(default={})):
    try:
        return {'ok': True, **promotion.register(ident, payload.get('schedule'))}
    except (ValueError, FileNotFoundError) as e:
        raise HTTPException(409, str(e)) from e


def _now() -> str:
    import time as _t
    return _t.strftime("%Y-%m-%dT%H:%M:%S")


def _dump_raw(tag: str, raw: str) -> None:
    try:
        import time as _t
        p = sk.home() / "logs" / "promote_raw.log"
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as f:
            f.write(f"\n===== {_t.strftime('%Y-%m-%dT%H:%M:%S')} {tag} =====\n")
            f.write((raw or "")[:20_000] + "\n")
    except Exception:
        pass


SECRET_HINTS = (
    (("opendart", "dart_api", "crtfc", "dart키", "dart 인증"), "opendart_api_keys"),
    (("gemini", "google_api"), "gemini_api_key"),
    (("anthropic", "claude"), "anthropic_api_key"),
    (("openai", "gpt"), "openai_api_key"),
    (("solar", "upstage"), "solar_api_key"),
)


def _secret_ref(key: str, label: str = "") -> str:
    t = f"{key} {label}".lower().replace(" ", "").replace("_", "")
    for words, ref in SECRET_HINTS:
        if any(w.replace("_", "").replace(" ", "") in t for w in words):
            return ref
    if any(w in t for w in ("apikey", "authkey", "token", "인증키", "api키")):
        return "opendart_api_keys"
    return ""


def _redact_secrets(params: list[dict]) -> list[dict]:
    from core import settings_store as ss
    sec = ss.load_secrets() or {}
    known: dict[str, str] = {}
    for k, v in sec.items():
        if isinstance(v, str) and len(v) >= 16:
            known[v] = k
        elif isinstance(v, list):
            for one in v:
                if isinstance(one, str) and len(one) >= 16:
                    known[one] = k
    out = []
    for p in params:
        p = dict(p)
        val = str(p.get("default") or "")
        ref = known.get(val) or _secret_ref(str(p.get("key") or ""),
                                            str(p.get("label") or ""))
        if ref:
            p["default"] = ""
            p["secret"] = ref
            p["help"] = "환경설정에 저장된 키를 씁니다"
        out.append(p)
    return out


def _keep_defaults(old: list, new: list) -> list:
    prev = {str(p.get("key") or ""): p for p in (old or [])}
    out = []
    for p in (new or []):
        p = dict(p)
        was = prev.get(str(p.get("key") or ""))
        if was is not None:
            kept = {k: v for k, v in was.items() if k not in ("label", "help")}
            if was.get("default") in (None, ""):
                kept.pop("default", None)
            p = {**p, **kept}
            for k in ("label", "help"):
                if not p.get(k) and was.get(k):
                    p[k] = was[k]
        out.append(p)
    return out


def _fill_secrets(meta: dict, params: dict) -> dict:
    from core import settings_store as ss
    sec = ss.load_secrets() or {}
    out = dict(params or {})
    for p in (meta.get("params") or []):
        key = p.get("key")
        ref = p.get("secret") or _secret_ref(str(key or ""), str(p.get("label") or ""))
        if not key or not ref or out.get(key):
            continue
        v = sec.get(ref)
        if isinstance(v, list):
            v = v[0] if v else ""
        if v:
            out[key] = v
    return out


def _find_script(s: dict) -> tuple[str, str]:
    code, name, _ = _find_script_at(s)
    return code, name


def _find_script_at(s: dict) -> tuple[str, str, str]:
    want = str(s.get('script') or '').replace('\\', '/')
    if not want or Path(want).is_absolute() or '..' in Path(want).parts:
        return '', want, ''
    roots = []
    from server.api.works import _load
    for tid in s.get('sources') or []:
        try:
            work = _load(tid)
            if work.get('dir'):
                roots.append(Path(work['dir']))
        except HTTPException:
            pass
        roots.extend([sk.home() / 'workspace' / 'research' / str(tid),
                      sk.home() / 'workspace' / str(tid)])
    for base in roots:
        target = (base / want).resolve()
        if target.is_relative_to(base.resolve()) and target.is_file():
            return target.read_text(encoding='utf-8'), want, str(base)
    return '', want, ''


@router.post("/tick")
def tick():
    from core import settings_store as ss
    return {"ok": True, "fired": schedule.tick(ss.agent_env())}


_ = Path

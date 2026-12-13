from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse

from core.config import home

router = APIRouter(prefix="/api/ask", tags=["ask"])

JOBS: dict[str, dict] = {}
_LOCK = threading.Lock()
_KEEP = 200


def step(job: dict, text: str) -> None:
    rec = {"ts": time.strftime("%H:%M:%S"), "text": str(text)[:200]}
    job["steps"].append(rec)
    if job.get("root"):
        _transcript(job, f"  {rec['ts']} {rec['text']}\n")


def start_job(label: str, target: str, work) -> dict:
    from core.config import Settings
    st = Settings.load()
    job = {"id": f"ask_{uuid.uuid4().hex[:12]}", "label": label, "target": target,
           "engine": st.engine, "model": st.model or "",
           "status": "진행중", "steps": [], "result": None, "error": "",
           "usage": {}, "started": time.time(), "ended": 0.0}
    with _LOCK:
        JOBS[job["id"]] = job
        if len(JOBS) > _KEEP:
            for k in sorted(JOBS, key=lambda k: JOBS[k]["started"])[:len(JOBS) - _KEEP]:
                if JOBS[k]["status"] != "진행중":
                    JOBS.pop(k, None)
    root = home()
    job["root"] = str(root)

    def _go():
        from core import execution as _ex
        try:
            out = work(job)
            if job["status"] == "중단":
                _ex.outcome("cancelled")
                return
            job["result"] = out
            job["status"] = "완료"
        except Exception as e:
            if job["status"] != "중단":
                job["error"] = f"{type(e).__name__}: {e}"[:300] if not str(e) else str(e)[:300]
                job["status"] = "실패"
                _ex.outcome("failed", job["error"])
            else:
                _ex.outcome("cancelled")
        finally:
            job["ended"] = time.time()
            _log(job, root)

    from core import execution
    execution.start(job["id"], "ask", _go, root=root,
                    cancel=lambda: ask_cancel(job["id"]))
    return job


def ask_in_job(job: dict, prompt: str, what: str = "모델 호출") -> str:
    from core import settings_store as ss
    from server.adapters.agent import api_runner as ar
    from server.adapters.agent.engines import resolve_model
    from core.config import Settings
    st = Settings.load()
    st.engine, st.model = job["engine"], job["model"]
    key = (ss.load_secrets().get(f"{st.engine}_api_key") or "")
    if ar.needs_key(st.engine) and not key:
        raise RuntimeError(f"{st.engine} API 키가 없습니다 — 환경설정에서 등록하세요.")
    model = resolve_model(st.engine, st.model)
    step(job, f"{what} · {st.engine}({model or '기본'}) · 프롬프트 {len(prompt):,}자")
    meta: dict = {}
    try:
        raw = ar.ask_once(st.engine, key, model, prompt,
                          timeout=None, tid=job["id"], meta=meta)
    except Exception as e:
        _transcript(job, f"[프롬프트 {what} · {len(prompt):,}자]\n{prompt}\n[오류] {e}\n")
        raise
    _transcript(job, f"[프롬프트 {what} · {len(prompt):,}자]\n{prompt}\n[응답 {len(raw):,}자]\n{raw}\n")
    if meta:
        job["usage"] = {"in": job.get("usage", {}).get("in", 0) + int(meta.get("in") or 0),
                        "out": job.get("usage", {}).get("out", 0) + int(meta.get("out") or 0)}
        job["model"] = meta.get("model") or job.get("model") or ""
    step(job, f"응답 수신 · {len(raw):,}자")
    return raw


def transcript_path(job: dict, root: Path | None = None) -> Path:
    base = root or Path(job.get("root") or home())
    return base / "logs" / (str(job["id"]) + ".log")


def _transcript(job: dict, text: str) -> None:
    try:
        p = transcript_path(job)
        p.parent.mkdir(parents=True, exist_ok=True)
        if not p.exists():
            from server.adapters.agent.local import _app_version
            head = (f"[실행] {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(job['started']))}"
                    f" · 엔진 {job.get('engine')} · 모델 {job.get('model') or '(기본)'} · KINDart {_app_version()}"
                    f" · 호출 {job.get('label')} · 대상 {job.get('target')}\n")
            text = head + text
        with p.open("a", encoding="utf-8") as f:
            f.write(text)
    except Exception:
        pass


def _log(job: dict, root: Path) -> None:
    try:
        _transcript(job, f"[종료] {job.get('status')} · {round(job['ended'] - job['started'], 1)}초"
                         + (f" · 오류 {job.get('error')}" if job.get("error") else "") + "\n")
        d = root / "logs" / "ask"
        d.mkdir(parents=True, exist_ok=True)
        rec = {k: job[k] for k in ("id", "label", "target", "engine", "model",
                                   "status", "steps", "error", "usage")}
        rec["took"] = round(job["ended"] - job["started"], 1)
        rec["ts"] = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(job["started"]))
        with (d / (time.strftime("%Y%m%d") + ".jsonl")).open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


@router.get("/active")
def ask_active(target: str = ""):
    out = [{"id": j["id"], "label": j["label"], "target": j["target"],
            "took": round(time.time() - j["started"], 1)}
           for j in JOBS.values() if j["status"] == "진행중"
           and (not target or j["target"] == target)]
    return {"ok": True, "items": sorted(out, key=lambda x: -x["took"])}


@router.get("/log")
def ask_log(target: str = "", limit: int = 20):
    d = home() / "logs" / "ask"
    out = []
    if d.is_dir():
        for p in sorted(d.glob("*.jsonl"), reverse=True)[:14]:
            try:
                for line in p.read_text(encoding="utf-8").splitlines():
                    r = json.loads(line)
                    if not target or r.get("target") == target:
                        out.append(r)
            except Exception:
                continue
    out.sort(key=lambda r: r.get("ts") or "", reverse=True)
    return {"ok": True, "items": out[:max(1, min(limit, 100))]}


@router.get("/{job_id}/log", response_class=PlainTextResponse)
def ask_log_text(job_id: str):
    import re as _re
    if not _re.fullmatch(r"ask_[0-9a-f]{12}", job_id):
        raise HTTPException(404, "그런 호출이 없습니다.")
    p = home() / "logs" / (job_id + ".log")
    if not p.is_file():
        raise HTTPException(404, "원문 로그가 없습니다.")
    raw = p.read_text(encoding="utf-8", errors="replace")
    return raw[-200_000:]


@router.get("/{job_id}")
def ask_status(job_id: str):
    j = JOBS.get(job_id)
    if not j:
        raise HTTPException(404, "그런 호출이 없습니다 — 서버가 재시작됐을 수 있습니다.")
    took = (j["ended"] or time.time()) - j["started"]
    return {"ok": True, "id": j["id"], "label": j["label"], "status": j["status"],
            "engine": j["engine"], "model": j["model"], "steps": j["steps"],
            "took": round(took, 1), "usage": j["usage"],
            "result": j["result"] if j["status"] == "완료" else None,
            "error": j["error"]}


@router.post("/{job_id}/cancel")
def ask_cancel(job_id: str):
    from core import execution
    if execution.cancel(job_id):
        return {"ok": True, "status": JOBS.get(job_id, {}).get("status", "중단")}
    j = JOBS.get(job_id)
    if not j:
        raise HTTPException(404, "그런 호출이 없습니다.")
    if j["status"] != "진행중":
        return {"ok": True, "status": j["status"]}
    from server.adapters.agent import api_runner as ar
    j["status"] = "중단"
    j["ended"] = time.time()
    step(j, "사용자 중단")
    ar.cancel_ask(job_id)
    if callable(j.get("on_cancel")):
        j["on_cancel"]()
    _log(j, home())
    return {"ok": True, "status": "중단"}

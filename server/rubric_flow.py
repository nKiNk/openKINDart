from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from core import rubric as rb

THRESHOLD_CALLS = 10
JOIN_SECONDS = 180
_THREADS: dict[str, threading.Thread] = {}


def quick_skip(text: str) -> bool:
    t = str(text or "").strip()
    return len(t) < 30 or (len(t) < 80 and "\n" not in t and t.endswith("?"))


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _ask(engine: str, model: str, tid: str, prompt: str, what: str) -> str:
    from server.api.ask import ask_in_job
    job = {"id": f"rubric_{tid}", "engine": engine, "model": model or "", "steps": [], "usage": {}}
    return ask_in_job(job, prompt, what=what)


def request_scope(work: dict, request: str) -> str:
    from core.agent_policy import RUBRIC_SCOPE_POLICY
    earlier = [str(a.get('text') or '') for a in work.get('activity', []) if a.get('role') == 'user']
    if earlier and earlier[-1].strip() == request.strip():
        earlier.pop()
    chosen = earlier if len(earlier) <= 5 else earlier[:1] + earlier[-4:]
    history = '\n\n'.join(f'이전 요청 {i + 1}:\n{x[:4000]}' for i, x in enumerate(chosen))
    return RUBRIC_SCOPE_POLICY + '\n\n' + history + '\n\n이번 요청:\n' + request


def start_draft(tid: str, request: str, ctx: str, engine: str, model: str = "",
                root: Path | None = None) -> str | None:
    from server.api.works import _load, _save
    if quick_skip(request):
        return None
    req = f"q{time.time_ns()}"
    w = _load(tid, root)
    scope = request_scope(w, request)
    w["rubric_req"], w["rubric"] = req, None
    w["rubric_scope"] = scope
    _save(w, root)

    def note(**kw):
        try:
            w = _load(tid, root)
            if w.get("rubric_req") == req:
                w["rubric_last"] = {"req": req, "ts": _now(), **kw}
                _save(w, root)
        except Exception:
            pass

    def run():
        t = time.time()
        try:
            raw = _ask(engine, model, tid, rb.DRAFT_PROMPT.replace("{work}", ctx).replace("{request}", scope),
                       "완료 기준 만들기")
            d = rb.parse_draft(raw)
        except Exception as e:
            return note(result="error", error=f"{type(e).__name__}: {e}"[:300], took=round(time.time() - t, 1))
        if d["skip"] or (d.get("calls") is not None and d["calls"] < THRESHOLD_CALLS):
            return note(result="skip" if d["skip"] else "small", calls=d.get("calls"),
                        reason=d.get("reason", ""), took=round(time.time() - t, 1))
        took = round(time.time() - t, 1)
        card = {"role": "rubric", "ts": _now(), "took": took, "text": "완료 기준(초안)\n" + rb.as_lines(d["items"]),
                "rubric": d["items"], "calls": d.get("calls"), "req": req, "state": "draft"}
        for _ in range(2):
            w = _load(tid, root)
            if w.get("rubric_req") != req or w.get("rubric_done") == req:
                return
            if not any(a.get("req") == req and a.get("role") == "rubric" for a in w.get("activity", [])):
                w.setdefault("activity", []).append(card)
            w["rubric"] = d["items"]
            _save(w, root)
            time.sleep(0.3)
            w2 = _load(tid, root)
            if w2.get("rubric") and any(a.get("req") == req and a.get("role") == "rubric" for a in w2.get("activity", [])):
                return

    t = threading.Thread(target=run, daemon=True, name=f"rubric-{tid}")
    _THREADS[tid] = t
    t.start()
    return req


def wait_draft(tid: str, seconds: float = JOIN_SECONDS) -> None:
    t = _THREADS.get(tid)
    if t and t.is_alive():
        t.join(seconds)


def set_card(tid: str, index: int, action: str, text: str = "", root: Path | None = None) -> dict:
    from server.api.works import _load, _save
    w = _load(tid, root)
    acts = w.get("activity", [])
    if not (0 <= index < len(acts)) or acts[index].get("role") != "rubric" or acts[index].get("state") != "draft":
        raise ValueError("이미 정해진 기준입니다")
    a = acts[index]
    if action == "skip":
        a["state"], w["rubric"] = "skipped", None
    else:
        items = rb.from_text(text) if action == "edit" else rb.normalize(a.get("rubric"))
        if not items:
            raise ValueError("기준이 비어 있습니다")
        a.update(state="used", rubric=items, text="완료 기준(확인함)\n" + rb.as_lines(items))
        if w.get("rubric_req") == a.get("req"):
            w["rubric"] = items
    _save(w, root)
    return {"ok": True, "state": a["state"], "item": a}


def drop(tid: str, root: Path | None = None, remove: bool = False) -> None:
    from server.api.works import _load, _save
    w = _load(tid, root)
    req = w.get("rubric_req")
    w["rubric_done"], w["rubric"] = req, None
    if remove:
        w["activity"] = [a for a in w.get("activity", [])
                         if not (a.get("role") == "rubric" and a.get("req") == req and a.get("state") == "draft")]
    for a in w.get("activity", []):
        if a.get("role") == "rubric" and a.get("state") == "draft":
            a["state"] = "skipped"
    _save(w, root)


def grade(tid: str, request: str, answer: str, workspace: str, t0: float,
          engine: str, model: str = "", root: Path | None = None) -> None:
    from server.api.works import _load, _save
    from core.config import home
    wait_draft(tid)
    w = _load(tid, root)
    items = w.get("rubric") or []
    req = w.get("rubric_req")
    w["rubric_done"], w["rubric"] = req, None
    for a in w.get("activity", []):
        if a.get("role") == "rubric" and a.get("state") == "draft":
            a["state"] = "auto" if a.get("req") == req and items else "skipped"
    _save(w, root)
    if not items:
        return
    scope = w.get("rubric_scope") or request_scope(w, request or "")
    prompt = (rb.GRADE_PROMPT.replace("{request}", scope)
              .replace("{items}", rb.as_lines(items))
              .replace("{answer}", str(answer or "")[:6000])
              .replace("{evidence}", rb.evidence(workspace, t0)[:12000]))
    try:
        res = rb.score(items, rb._json(_ask(engine, model, tid, prompt, "완료 기준 채점")).get("results") or [])
    except Exception as e:
        w = _load(tid, root)
        w.setdefault("activity", []).append({"role": "system", "ts": _now(), "text": f"완료 기준 채점을 하지 못했습니다: {e}"})
        _save(w, root)
        return
    line = f"채점 {res['score']}점 · " + ("통과" if res["passed"] else f"미달(필수 미충족 {res['must_failed']}개)")
    w = _load(tid, root)
    w.setdefault("activity", []).append({
        "role": "grade", "ts": _now(), "grade": res, "state": "done" if res["passed"] else "open",
        "text": line + "\n" + "\n".join(f"{'충족' if r['met'] else '미충족'} {r['text']}: {r['why']}" for r in res["rows"])})
    _save(w, root)
    try:
        d = (root or home()) / "logs"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{tid}_{time.strftime('%Y%m%d%H%M%S')}_grade.log").write_text(
            "[완료 기준 채점]\n" + json.dumps({"request": (request or "")[:2000], "grade": res},
                                              ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:
        pass

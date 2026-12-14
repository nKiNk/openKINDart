from __future__ import annotations

import json
import re
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, Body, File, Form, HTTPException, Request, UploadFile

from server.adapters.agent import AgentJob
from server.api.works import _runner, _save, _store, _load, set_progress, with_engine
from core.config import Settings
from core import execution, artifacts, planning, calculations, reuse

router = APIRouter(prefix="/api/research", tags=["research"])


def data_work(question: str) -> bool:
    q = str(question or "").strip()
    if calculations.required(q):
        return True
    if not planning.DATA.search(q):
        return False
    if re.search(r"사례|목록|추이|차트|그래프|표로|전수|수집|공시\s*검색|비교|조회|집계|\d+\s*개\s*년", q) or planning.formats(q):
        return True
    if re.search(r"작성\s*기준|기재\s*방법|정의|무엇|뜻|절차|요건|방법|어떻게", q):
        return False
    return len(q) >= 25 or bool(re.search(r"(?:19|20)\d{2}\s*년|주가|시세|신규상장|예비심사", q))


def _expert_compute(tid: str, question: str, root=None, quiet: bool = False):
    try:
        from server import expert
        from server.api.works import set_progress
        from core import research_store
        if not quiet:
            set_progress(tid, "전문가가 풀이 계획을 짜는 중", root)
        review = execution.review()
        catalog = review.catalog if review else research_store.catalog_text(question=question)
        return expert.plan(question, tid=tid, catalog=catalog)
    except Exception as e:
        try:
            execution.record(f"전문가 계획 실패: {type(e).__name__}: {e}", "expert", root)
        except Exception:
            pass
        return None


def _expert_apply(tid: str, ws_root: str, p, root=None) -> str:
    if not p:
        return ""
    try:
        from server import expert, plan_gate
        errors = expert.validate(p) + planning.scope_errors(plan_gate.question_of(tid), p)
        if errors:
            execution.record("전문가 계획 적용 거절: " + "; ".join(errors), "expert", root)
            return ""
        k = plan_gate.key_of(tid, ws_root)
        from core.dart import budget
        estimate = budget.plan_estimate(p)
        if estimate > budget.RUN_LIMIT and not budget.confirmed(str(tid)):
            p["_over_limit"] = estimate
        plan_gate.save_plan(ws_root, {"routes": p.get("판단", ""), "reuse": p.get("판단", ""), "tools": ", ".join(
            str(x.get("도구")) for x in p.get("단계") or [] if isinstance(x, dict)), "expert": p}, tid)
        if p.get("_over_limit"):
            budget.ask(str(tid), int(p["_over_limit"]), block=True)
        plan_gate.approve(k)
        execution.record(f"전문가 계획 {p.get('_seconds', 0)}초 · 단계 {len(p.get('단계') or [])} · 예상 원격 {p.get('예상_원격')}",
                         "expert", root)
        return "\n" + expert.render(p) + "\n"
    except Exception as e:
        try:
            execution.record(f"전문가 계획 적용 실패: {type(e).__name__}: {e}", "expert", root)
        except Exception:
            pass
        return ""


def _expert_plan(tid: str, ws_root: str, question: str, root=None) -> str:
    return _expert_apply(tid, ws_root, _expert_compute(tid, question, root), root)


def title_for(question: str) -> str:
    import re
    first = next((line.strip().lstrip("#*-• ") for line in question.splitlines() if line.strip()), "")
    first = re.split(r"(?<=다\.)\s|\s##", first, maxsplit=1)[0]
    return "리서치: " + first[:40]

from core.agent_policy import RESEARCH_POLICY as PAYLOAD_RULES, RESEARCH_FOLLOWUP_POLICY as FOLLOWUP_RULES


def _bg_run_research(settings, tid: str, base: Path, payload: str,
                     root=None, followup=False, question=""):
    payload += f"\n[실행 범위] tid={tid}; 산출 폴더={base}. CLI 도구 호출 요청에 이 tid를 포함하라.\n"
    before = artifacts.snapshot(base)
    t0 = time.time()
    try:
        from core.dart import budget
        budget.begin(str(tid), followup=bool(followup))
    except Exception:
        pass
    try:
        from server import plan_gate
        current = question or payload
        review_question = (('[이번 후속 질문]\n' + current + FOLLOWUP_RULES
                            + '\n[참고 맥락: 이전 대화와 현재 실행 지시]\n' + payload.replace(PAYLOAD_RULES, "").replace(FOLLOWUP_RULES, "")) if followup else current)
        plan_gate.reset(plan_gate.key_of(tid, base), question=review_question, settings=settings,
                        light=data_work(question))
    except Exception:
        pass
    from server.api.works import RUNNING
    RUNNING.add(tid)
    try:
        st0 = _store(root)
        raw0 = st0.get(f"works/{tid}.json")
        if raw0:
            w0 = _load(tid, root)
            w0["run_engine"] = f"{settings.engine}" + (f" · {settings.model}" if settings.model else "")
            w0["run_started"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            _save(w0, root)
    except Exception:
        pass
    try:
        from core.research_repo import is_repo_work, repo_root, ensure_repo
        if is_repo_work(base):
            ensure_repo()
        ws_root = str(repo_root()) if is_repo_work(base) else str(base)
        delta = "[이번 요청]\n" + question + FOLLOWUP_RULES + f"\n[실행 범위] tid={tid}; 산출 폴더={base}\n"
        if "[이번에 새로 첨부된 파일" in payload:
            delta += "[이번에 새로 첨부된 파일" + payload.split("[이번에 새로 첨부된 파일", 1)[1]
        runner = _runner(settings, tid, role="조사", root=root)
        from server.adapters.agent.local import LocalSubprocessRunner
        current_work = _load(tid, root)
        review = reuse.begin(question, research=True, context=current_work.get("question", "") if followup else "")
        from core import knowledge_history as kh
        guide=kh.begin(tid,"research",question,settings,checks=reuse.reminders(question+" "+(current_work.get("question","")[:200] if followup else "")),
                       followup=followup,attachments=kh.inputs(base/"소스"))
        payload+=guide
        delta+=guide
        if review.catalog:
            payload += "\n\n" + review.catalog
            delta += "\n\n" + review.catalog
        if review.candidates:
            current_work.setdefault("activity", []).append({
                "role": "system", "text": f"사전 검색 · 관련 표 후보 {len(review.candidates)}개를 계획에 전달했습니다.",
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
        current_work['run_transport'] = 'cli' if isinstance(runner, LocalSubprocessRunner) else 'api'
        # CLI tool paths are relative to the job folder served by the MCP bridge.
        tool_root = base if isinstance(runner, LocalSubprocessRunner) else Path(ws_root)
        path_note = f"\n[경로] 도구의 상대경로(.agent-results/ 포함)는 {tool_root} 기준이다. 직접 파일을 읽을 때는 이 경로를 붙여라.\n"
        payload += path_note
        delta += path_note
        _save(current_work, root)
        from server.research_answers import prepare, save_answer
        from server.api.works import set_progress
        try:
            from core.dart import ratewindow as _rw
            sent0 = _rw.total()
        except Exception:
            sent0 = -1
        use_expert = not followup and type(runner).__module__.startswith("server.adapters.")
        expert_thread, expert_box = None, {}
        audit = None
        if calculations.required(question) or (data_work(question) and not re.search("차트|그래프", question)) or planning.formats(question):
            res, prepared = None, ""
            requires_files = bool(planning.formats(question))
        else:
            if use_expert and data_work(question):
                import contextvars
                import threading
                expert_thread = threading.Thread(
                    target=contextvars.copy_context().run,
                    args=(lambda: expert_box.__setitem__("plan", _expert_compute(tid, question or payload, root, quiet=True)),),
                    daemon=True)
                expert_thread.start()
            res, prepared, requires_files = prepare(settings, tid, base, question or payload,
                                    context=payload.replace(PAYLOAD_RULES, ""),
                                    progress=lambda text: set_progress(tid, text, root))
        direct = res is not None
        if execution.cancelled():
            return
        if direct and expert_thread is not None:
            try:
                from server.adapters.agent import api_runner as _ar
                _ar.cancel_ask(f"expert-plan:{tid}")
            except Exception:
                pass
        if res is None:
            if use_expert:
                if expert_thread is not None:
                    set_progress(tid, "전문가 계획을 받는 중", root)
                    expert_thread.join(timeout=planning.PLAN_TIMEOUT)
                    if expert_thread.is_alive():
                        from server.adapters.agent import api_runner as _ar
                        _ar.cancel_ask(f"expert-plan:{tid}")
                        execution.record("전문가 계획 대기 180초 초과: 보조 호출을 중단하고 일반 계획 경로로 진행합니다", "expert", root)
                    plan_obj = expert_box.get("plan")
                else:
                    plan_obj = _expert_compute(tid, question or payload, root)
                if execution.cancelled():
                    return
                applied = _expert_apply(tid, str(tool_root), plan_obj, root)
                if applied and not plan_obj.get("_over_limit") and not execution.cancelled():
                    from server import expert
                    results = expert.execute_prefix(plan_obj, tool_root, tid, settings.engine)
                    if results:
                        applied = expert.render(plan_obj, executed=True) + results
                prepared += applied
            if execution.cancelled():
                return
            prepared = planning.brief(question) + prepared
            with calculations.session(tid, base, question, before) as audit:
                res = runner.fire(
                    AgentJob(tid=tid, question=question, instructions=payload.replace(PAYLOAD_RULES, "") + "\n" + prepared,
                             workspace=ws_root, policy=PAYLOAD_RULES, files_root=str(base),
                             resume_instructions=delta + "\n" + prepared))
            if res.fired and requires_files and not planning.formats(question) and not artifacts.changed(base, before):
                res.fired = False
                res.reason = "요청한 파일의 생성·수정을 확인하지 못했습니다. 답변과 실행 로그를 확인하세요."
        made_files = artifacts.changed(base, before)
        partial = False
        if res.fired:
            problems = planning.verify(question, res.summary or "", made_files, base, audit)
            if problems:
                res.fired = False
                reuse.remember(question, context=current_work.get("question", ""), problem=" ".join(problems))
                partial = True
                res.reason = "부분 완료 — " + " · ".join(problems)
        if not direct and res.fired and str(res.summary or "").strip():
            save_answer(base, res.summary)
            made_files = artifacts.changed(base, before)
        if res.fired and not (str(res.summary or "").strip() or artifacts.research_complete(made_files, base, planning.formats(question))):
            res.fired = False
            res.reason = "이번 요청의 답변이나 새 보고서를 확인하지 못했습니다. 실행 로그를 확인하세요."
        issues=kh.result(res.summary or res.reason or "",res.fired,made_files)
        if issues:
            res.fired=False
            partial=True
            res.reason="확인 필요 — "+" · ".join(issues)
        execution.outcome("finished" if res.fired else "failed", "" if res.fired else res.reason, root)
        if res.summary:
            execution.record(res.summary, "answer", root)
        for artifact in made_files:
            execution.record(artifact["path"], "artifact", root)
        st = _store(root)
        raw = st.get(f"works/{tid}.json")
        if raw:
            w = _load(tid, root)
            w["artifacts"] = made_files
            w["run_id"] = execution.current_id()
            activity = w.setdefault("activity", [])
            ts = time.strftime("%Y-%m-%dT%H:%M:%S")
            if res.summary:
                activity.append({"role": "assistant", "text": res.summary, "ts": ts})
            if usage := review.summary():
                activity.append({"role": "system", "text": usage, "ts": ts})
            note = _route_note(tid, tool_root, question or payload, res, sent0, started=t0)
            if note:
                activity.append({"role": "system", "text": note, "ts": ts})
            if not res.fired or not res.summary:
                activity.append({"role": "system",
                                 "text": "리서치 완료" if res.fired else res.reason,
                                 "ts": ts})
            w["status"] = "완료" if res.fired else ("대기" if settings.runner == "none" else "실패")
            if partial:
                w["status"] = "확인 필요"
            if res.fired:
                try:
                    from core import research_store
                    from core.research_repo import (commit_research, is_repo_work,
                                                    refresh_catalog)
                    made = research_store.register_outputs(base, tid)
                    if made:
                        refresh_catalog()
                        w["activity"].append(
                            {"role": "system",
                             "text": "자산 등재: " + ", ".join(made)
                                     + " (데이터카탈로그 갱신)",
                             "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
                    if is_repo_work(base):
                        commit_research(str(w.get("title") or tid), base)
                except Exception:
                    pass
                try:
                    from server import result_export
                    sent = result_export.export(w, root)
                    if sent:
                        w["activity"].append(
                            {"role": "system", "text": "결과물 저장: " + sent,
                             "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
                except Exception:
                    pass
            try:
                from core.notify import notify
                notify(f"리서치 {w['status']}", str(w.get("title") or tid)[:80])
            except Exception:
                pass
            w["progress"] = ""
            w["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            _save(w, root)
        try:
            from server import rubric_flow
            if res.fired and not direct:
                rubric_flow.grade(tid, question or payload, res.summary or "", str(base), t0,
                                  settings.engine, settings.model, root)
            else:
                rubric_flow.drop(tid, root, remove=direct)
        except Exception:
            pass
    except Exception as e:
        execution.outcome("failed", str(e), root)
        st = _store(root)
        raw = st.get(f"works/{tid}.json")
        if raw:
            w = _load(tid, root)
            w.setdefault("activity", []).append(
                {"role": "system", "text": f"리서치 실행 오류: {e}",
                 "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
            w["status"] = "실패"
            _save(w, root)
            try:
                from core.notify import notify
                notify("리서치 실패", str(w.get("title") or tid)[:80])
            except Exception:
                pass
        RUNNING.discard(tid)
        plan_gate.clear(plan_gate.key_of(tid, base))
        return
    try:
        if res.fired:
            from server import skills_hook
            skills_hook.review_async(tid, res.log_path, payload,
                                     res.summary or "", str(base))
    except Exception:
        pass
    RUNNING.discard(tid)
    plan_gate.clear(plan_gate.key_of(tid, base))

def _route_note(tid: str, workspace, question: str, res, sent0: int = -1, *, started=None) -> str:
    try:
        from core import research_store as _rs
        from server import plan_gate
        review = execution.review()
        by_tool = dict(review.tools) if review else _rs.count_remote(getattr(res, "log_path", "") or "")
        sent = -1
        if sent0 >= 0:
            from core.dart import ratewindow as _rw
            now = _rw.total()
            sent = now - sent0 if now >= sent0 else -1
        pf = plan_gate.plan_file(workspace, tid)
        current = pf.is_file() and (started is None or pf.stat().st_mtime >= started)
        plan = json.loads(pf.read_text(encoding="utf-8")) if current else {}
        if not by_tool and not plan and sent <= 0:
            return ""
        _rs.record_route(question, plan.get("routes", ""), by_tool, tid, opendart=sent,
                         success=getattr(res, "fired", None), seconds=time.time() - started if started else None)
        n = sum(by_tool.values())
        estimate = plan.get("estimated_calls")
        if estimate is not None:
            return (f"계획 예상 {estimate:,}회 · 조회 도구 호출 {n:,}회"
                    + (f" · 실행 중 전체 OpenDART 실제 전송 {sent:,}건" if sent >= 0 else ""))
        return (f"조회 도구 호출 {n}회" + (" (" + ", ".join(f"{k} {v}" for k, v in by_tool.items()) + ")" if by_tool else "")
                + (f" · 실행 중 전체 OpenDART 실제 전송 {sent:,}건(수집 스크립트 포함)" if sent > 0 else ""))
    except Exception:
        return ""


@router.post("")
async def create_research(request: Request, question: str = Form(...),
                          engine: str = Form(""), model: str = Form(""),
                          files: list[UploadFile] | None = File(None)):
    q = (question or "").strip()
    if not q:
        raise HTTPException(400, "question 이 필요합니다.")
    settings = with_engine(request.app.state.settings, engine, model)
    tid = f"rs_{time.strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:8]}"
    from core.research_repo import ensure_repo, next_analysis_dir
    ensure_repo()
    base = next_analysis_dir(q[:40])
    saved = []
    for f in (files or []):
        name = Path(f.filename or "").name
        if not name:
            continue
        data = await f.read()
        if not data:
            continue
        dst = base / "소스" / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
        saved.append(name)
    work = {"tid": tid, "kind": "research", "title": title_for(q),
            "question": q, "status": "진행중", "dir": str(base),
            "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "activity": [{"role": "user", "text": q, "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}]}
    if saved:
        work["activity"].append({"role": "system", "text": "첨부: " + ", ".join(saved),
                                 "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
    _save(work)
    from core.research_repo import repo_root
    from core.agent_canon import canon_note, repo_note
    payload = f"[리서치 요청]\n{q}"
    rel = base.relative_to(repo_root())
    payload += (f"\n\n[연구 저장소]\n작업 폴더는 연구 저장소({repo_root()})다. "
                f"**이번 조사 폴더는 {rel} (전체 경로 {base}, 방금 만든 빈 폴더라 있는지 확인하지 않아도 된다) "
                "— 산출물은 반드시 그 안에 쓴다. "
                "다른 폴더(직접 지은 이름 포함)에 쓰면 화면 산출물 목록에 "
                "나타나지 않는다.** "
                "업무 지침은 자동 적재된다. 아래 데이터 목록을 활용하고 tools/ 의 검증된 도구를 먼저 쓴다.")
    note = canon_note()
    if note:
        payload += "\n\n" + note
    held = repo_note()
    if held:
        payload += "\n\n" + held
    if saved:
        payload += "\n\n[첨부 파일 — 소스/ 폴더에 있음]\n" + "\n".join(f"- 소스/{n}" for n in saved)
    payload += PAYLOAD_RULES

    from server.agent_skills import plant_mcp
    plant_mcp(repo_root())
    eng = f"{settings.engine}{(' ' + settings.model) if settings.model else ''}"
    work.setdefault("activity", []).append(
        {"role": "system", "text": f"에이전트 실행: {eng}",
         "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
    from server.adapters.agent.engines import tier_warning
    tier_note = tier_warning(settings.engine, settings.model, "research")
    if tier_note:
        work["activity"].append({"role": "system", "text": "주의: " + tier_note,
                                 "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
    _save(work)
    from core.config import home as _home
    from server.api.works import cancel_work
    from server import rubric_flow
    rubric_flow.start_draft(tid, q, "리서치", settings.engine, settings.model, _home())
    run_id = execution.start(tid, "research", _bg_run_research,
                    args=(settings, tid, base, payload, _home(), False, q),
                    cancel=lambda: cancel_work(tid))
    return {"ok": True, "tid": tid, "run_id":run_id, "fired": True, "status": "진행중",
            "reason": "리서치가 백그라운드에서 진행 중입니다.", "attachments": saved,
            "warning": tier_note}


def _followup_payload(work: dict, question: str) -> str:
    acts = [a for a in (work.get("activity") or [])
            if a.get("role") in ("user", "assistant", "system")]
    lines = []
    for a in acts[-8:]:
        role = {"user": "질문", "assistant": "답변"}.get(a.get("role"), "기록")
        lines.append(f"[{role}] {str(a.get('text') or '')[:700]}")
    prev = "\n".join(lines)
    return (f"[최초 질문]\n{work.get('question', '')}\n\n"
            f"[지금까지의 대화]\n{prev}\n\n"
            f"[후속 질문]\n{question}"
            + FOLLOWUP_RULES + PAYLOAD_RULES)


@router.post("/{tid}/followup")
@execution.serialized
async def followup(request: Request, tid: str, question: str = Form(...),
                   engine: str = Form(""), model: str = Form(""), rubric: str = Form(""),
                   files: list[UploadFile] | None = File(None)):
    q = (question or "").strip()
    if not q:
        raise HTTPException(400, "question 이 필요합니다.")
    st = _store()
    raw = st.get(f"works/{tid}.json")
    if not raw:
        raise HTTPException(404, "리서치를 찾을 수 없습니다.")
    work = _load(tid)
    if work.get("status") == "진행중" or execution.active(tid):
        raise HTTPException(409, "앞선 조사가 아직 진행 중입니다 — 끝난 뒤에 이어서 물어보세요.")
    base = Path(work.get("dir") or "")
    if not base.is_dir():
        raise HTTPException(400, "리서치 폴더가 없습니다.")
    try:
        (base / "_질문.json").unlink(missing_ok=True)
    except OSError:
        pass

    saved = []
    for f in (files or []):
        name = Path(f.filename or "").name
        if not name:
            continue
        data = await f.read()
        if not data:
            continue
        dst = base / "소스" / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
        saved.append(name)

    settings = with_engine(request.app.state.settings, engine, model)
    body = _followup_payload(work, q)
    if saved:
        body += ("\n\n[이번에 새로 첨부된 파일 — 소스/ 폴더]\n"
                 + "\n".join(f"- 소스/{n}" for n in saved))
    work.setdefault("activity", []).append(
        {"role": "user",
         "text": q + (("\n\n첨부: " + ", ".join(saved)) if saved else ""),
         "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
    work["status"] = "진행중"
    work["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    from server.api.works import _take_rubric
    try:
        block = _take_rubric(work, {"rubric": json.loads(rubric)} if rubric.strip() else {})
    except ValueError:
        block = ""
    body += block
    _save(work)

    from server.api.works import cancel_work
    from core.config import home
    if not block:
        from server import rubric_flow
        rubric_flow.start_draft(tid, q, f"리서치 후속 · {work.get('title') or ''}", settings.engine, settings.model, home())
    run_id = execution.start(tid, "research", _bg_run_research,
                    args=(settings, tid, base, body, home(), True, q + block),
                    cancel=lambda: cancel_work(tid))
    return {"ok": True, "tid": tid, "run_id": run_id, "status": "진행중", "attachments": saved}


@router.get("")
def list_research(archived: bool = False):
    from core.metadata import documents
    from core.runtime import home
    items = []
    for w in documents(home()):
        if w.get("kind") == "research" and bool(w.get("archived")) == archived:
            items.append({"tid": w["tid"], "question": w.get("question", ""), "title": w.get("title", ""),
                          "created": w.get("created", ""), "status": w.get("status", ""),
                          "activity_count": len(w.get("activity") or [])})
    items.sort(key=lambda x: x["created"], reverse=True)
    from server.api.usage import brief_map
    use = brief_map([x["tid"] for x in items])
    for x in items:
        x["usage"] = use.get(x["tid"])
    return {"ok": True, "items": items}

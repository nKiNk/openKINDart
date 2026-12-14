from __future__ import annotations

import os
import re

import subprocess
import threading
import time
from pathlib import Path

from . import AgentJob, FireResult
from core.processes import group_options, kill_group

_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def _tid_lock(tid: str) -> threading.Lock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(tid, threading.Lock())


_AGY_WS_LOCKS: dict = {}


def _agy_workspace_lock(workspace) -> threading.Lock:
    with _LOCKS_GUARD:
        return _AGY_WS_LOCKS.setdefault(str(Path(workspace).resolve()), threading.Lock())


ENGINE_PROCS: dict = {}


def _tool_calls_of(engine: str, evt: dict) -> list[tuple[str, str]]:
    import json as _j
    out = []
    try:
        if engine in ("claude_code", "anthropic") and evt.get("type") == "assistant":
            for c in ((evt.get("message") or {}).get("content") or []):
                if isinstance(c, dict) and c.get("type") == "tool_use":
                    out.append((str(c.get("name") or ""), _j.dumps(c.get("input") or {}, ensure_ascii=False)[:300]))
        elif engine == "codex" and evt.get("type") == "item.started":
            it = evt.get("item") or {}
            if it.get("type") == "command_execution":
                out.append(("Bash", str(it.get("command") or "")[:300]))
        elif engine == "antigravity" and evt.get("event") == "step_update":
            st = evt.get("step_update") or {}
            if st.get("step_type") == "tool" and st.get("state") == "ACTIVE":
                info = st.get("tool_info") or {}
                out.append((str(st.get("tool_name") or info.get("name") or ""),
                            _j.dumps(info.get("parameters") or {}, ensure_ascii=False)[:300]))
    except Exception:
        pass
    return out


def kill_engine(tid: str) -> bool:
    ent = ENGINE_PROCS.get(str(tid))
    if not ent:
        return False
    ent["killed"] = True
    try:
        kill_group(ent["proc"])
    except Exception:
        pass
    return True


COMPACT_WINDOW = 300_000
CLAUDE_MIN_VERSION = (2, 1, 300)
_CLI_VERSION: dict = {}


def cli_version(binary: str) -> tuple[int, ...] | None:
    if binary in _CLI_VERSION:
        return _CLI_VERSION[binary]
    v = None
    try:
        import subprocess as _sp
        r = _sp.run([binary, "--version"], capture_output=True, text=True, timeout=15,
                    stdin=_sp.DEVNULL, encoding="utf-8", errors="replace")
        m = re.search(r"(\d+)\.(\d+)\.(\d+)", (r.stdout or "") + (r.stderr or ""))
        v = tuple(int(x) for x in m.groups()) if m else None
    except Exception:
        v = None
    _CLI_VERSION[binary] = v
    return v


COMPACT_INSTRUCTIONS = """
# Compact instructions
대화를 요약할 때 반드시 남긴다: 작업 문서 경로와 마지막 sha256, 확정한 값과 그 근거(접수번호·문서 위치·cell_id),
사용자가 준 지시와 금지사항, 만든·고친 파일 경로, 아직 남은 일. 도구 결과 원문은 다시 열 수 있는 파일 경로로만 남긴다.
"""


def _app_version() -> str:
    try:
        from server.version import version
        return version()
    except Exception:
        return "?"


_CLI_ENV = {k: v for k, v in {"MCP_TOOL_TIMEOUT": "300000"}.items() if k not in os.environ}

class LocalSubprocessRunner:
    def __init__(self, engine_cmd: list[str], timeout: int | None = None,
                 log_dir: str | Path | None = None, env: dict | None = None,
                 result_parser=None, engine: str = "", model: str = "",
                 on_progress=None):
        self.engine_cmd = list(engine_cmd)
        self.env = dict(env or {})
        self.env.setdefault("PYTHONUTF8", "1")
        self.env.setdefault("PYTHONIOENCODING", "utf-8")
        self.env.setdefault("CLAUDE_BASH_MAINTAIN_PROJECT_WORKING_DIR", "1")
        import os as _os2
        if not _os2.environ.get("CLAUDE_CODE_AUTO_COMPACT_WINDOW"):
            self.env.setdefault("CLAUDE_CODE_AUTO_COMPACT_WINDOW", str(COMPACT_WINDOW))
        try:
            from core.automations.runner import _python_exe, _usage_url
            _kp = _python_exe()
            if _kp:
                self.env.setdefault("KINDART_PYTHON", _kp)
            _uu = _usage_url()
            if _uu:
                self.env.setdefault("KINDART_USAGE_URL", _uu)
        except Exception:
            pass
        self.timeout = timeout
        self.log_dir = Path(log_dir) if log_dir else None
        self.engine = engine
        self.model = model
        self.result_parser = result_parser
        self.on_progress = on_progress

    def _preload_tools(self, question):
        import os
        if self.engine != 'claude_code' or not question:
            return []
        mode = self.env.get('ENABLE_TOOL_SEARCH', os.environ.get('ENABLE_TOOL_SEARCH', ''))
        if mode.lower() not in {'', 'true'}:
            return []
        from core.config import Settings
        from core.settings_store import load_secrets
        if not Settings.load().jev_enabled:
            return []
        from core.knowledge import jev as _jev
        key = _jev.key_of(load_secrets())
        if not key.value:
            return []
        from core import execution
        from core.tool_catalog import TOOLS_SCHEMA, OPEN_TOOLS
        from core.tool_preload import recommend
        execution.record('Jev로 먼저 사용할 도구 후보 확인', 'tool_preload')
        result = recommend(question, [t for t in TOOLS_SCHEMA if t['name'] in OPEN_TOOLS], key)
        names = result['names']
        note = ', '.join(names) if names else '사전 로딩 없이 기본 도구 검색'
        execution.record(f"도구 후보: {note} · {result['seconds']:.3f}초 · {result['status']}", 'tool_preload')
        return names

    def _run_stream(self, cmd: list[str], job: AgentJob, t0: float, log=None, stdin=None):
        import json as _js
        import os as _os
        import subprocess as _sp
        import threading as _th
        proc = _sp.Popen(cmd, cwd=job.workspace, stdout=_sp.PIPE, stderr=_sp.PIPE,
                         **group_options(),
                         text=True, encoding="utf-8", errors="replace",
                         stdin=_sp.PIPE if stdin is not None else _sp.DEVNULL,
                         env={**_os.environ, **_CLI_ENV, **(self.env or {})})
        def write_input():
            try:
                proc.stdin.write(stdin)
                proc.stdin.flush()
            except (BrokenPipeError, OSError):
                pass
            finally:
                proc.stdin.close()
        input_writer = None
        if stdin is not None:
            input_writer = _th.Thread(target=write_input, daemon=True)
            input_writer.start()
        killed = {"v": False}
        ent = {"proc": proc, "killed": False}
        if job.tid:
            ENGINE_PROCS[str(job.tid)] = ent

        def _kill():
            killed["v"] = True
            kill_group(proc)
        timer = None
        if self.timeout:
            timer = _th.Timer(self.timeout, _kill)
            timer.daemon = True
            timer.start()
        lines: list[str] = []
        errors: list[str] = []
        def drain_errors():
            for chunk in iter(lambda: proc.stderr.read(8192), ""):
                errors.append(chunk)
        error_reader = _th.Thread(target=drain_errors, daemon=True)
        error_reader.start()
        err = ""
        live_log = None
        try:
            if log is not None:
                live_log = Path(log).open("w", encoding="utf-8")
                live_log.write(f"[실행] {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(t0))} · "
                               f"엔진 {self.engine} · 모델 {self.model} · KINDart {_app_version()} · (진행 중)\n"
                               f"[시작_epoch] {t0}\n[세션] {__import__('json').dumps(getattr(self, '_resume_info', {}))}\n"
                               f"[압축창] {self._compact_window()}\n"
                               f"[프롬프트 앞부분] {getattr(self, '_prompt_preview', '')}\n")
                live_log.flush()
                self._live_log_path = str(log)
        except Exception:
            live_log = None
        try:
            times_log = None
            if live_log:
                try:
                    times_log = Path(str(log) + ".times").open("w", encoding="utf-8")
                except Exception:
                    times_log = None
            draft_buf: list[str] = []
            draft_at = [0.0]
            agy_steps: dict = {}

            def _draft(text: str) -> None:
                if not job.tid:
                    return
                try:
                    from server.api.works import set_draft
                    set_draft(job.tid, text)
                except Exception:
                    pass
            for line in proc.stdout:
                lines.append(line)
                if live_log:
                    try:
                        live_log.write(line)
                        live_log.flush()
                        if times_log and line.startswith("{"):
                            times_log.write(f"{time.time():.3f}\t{len(lines)}\n")
                            times_log.flush()
                    except Exception:
                        pass
                t = line.strip()
                from .engines import cli_event
                try:
                    evt = _js.loads(t)
                except ValueError:
                    evt = {"type": "text", "text": t} if self.engine == "gemini" else {}
                if evt.get("type") == "stream_event":
                    e = evt.get("event") or {}
                    if e.get("type") == "content_block_delta" and (e.get("delta") or {}).get("type") == "text_delta":
                        draft_buf.append(str(e["delta"].get("text") or ""))
                        if time.time() - draft_at[0] >= 0.8:
                            draft_at[0] = time.time()
                            _draft("".join(draft_buf))
                    continue
                if evt.get("type") == "assistant" and draft_buf:
                    draft_buf.clear()
                    _draft("")
                if self.engine == "antigravity" and evt.get("event") == "step_update":
                    _st = evt.get("step_update") or {}
                    if _st.get("step_type") == "agent_response":
                        if _st.get("state") == "DONE":
                            if draft_buf:
                                draft_buf.clear()
                                _draft("")
                        elif _st.get("text_delta"):
                            draft_buf.append(str(_st["text_delta"]))
                            if time.time() - draft_at[0] >= 0.8:
                                draft_at[0] = time.time()
                                _draft("".join(draft_buf))
                from core.agent_sessions import session_id, save
                ident = session_id(self.engine, evt)
                if ident and getattr(self, '_session', None) is not None:
                    self._session['session_id'] = ident
                    save(job.workspace, job.tid, self._session)
                from .activity import antigravity_events, cli_events, record_event
                for observed in (antigravity_events(evt, agy_steps) if self.engine == "antigravity"
                                 else cli_events(self.engine, evt)):
                    record_event(observed)
                sup = getattr(self, "_supervisor", None)
                if sup is not None:
                    for tool, call in _tool_calls_of(self.engine, evt):
                        try:
                            sup.feed(tool, call)
                        except Exception:
                            pass
                if sup is not None:
                    from core.agent_policy import JEV_STUCK_THRESHOLD
                    from core import execution as _ex
                    for flag in sup.poll():
                        if flag['stuck'] >= JEV_STUCK_THRESHOLD:
                            _ex.record(f"감독 신호: {flag['turn']}번째 호출까지의 최근 5회 · "
                                       f"헛돎 {flag['stuck']:.2f} · 진전 {flag['progress']:.2f} · 반복 {flag['repeat']}", "supervisor")
                message = cli_event(self.engine, evt)
                if message and self.on_progress:
                    self.on_progress(message)
            proc.wait()
            error_reader.join()
            err = "".join(errors)
        finally:
            if draft_buf or draft_at[0]:
                _draft("")
            timer and timer.cancel()
            if proc.poll() is None:
                kill_group(proc)
                proc.wait()
            error_reader.join()
            if input_writer:
                input_writer.join(timeout=5)
            proc.stdout.close()
            proc.stderr.close()
            if job.tid:
                ENGINE_PROCS.pop(str(job.tid), None)
            if live_log:
                try:
                    if err:
                        live_log.write("\n--- stderr ---\n" + err)
                    live_log.close()
                    if times_log:
                        try:
                            times_log.close()
                        except Exception:
                            pass
                except Exception:
                    pass
        if ent["killed"]:
            return FireResult(False, reason="사용자 중단 — 그때까지의 실행은 로그에 남아 있습니다",
                              log_path=getattr(self, "_live_log_path", None))
        if killed["v"]:
            return FireResult(False, reason=f"엔진 실행 {self.timeout}s 초과",
                              log_path=getattr(self, "_live_log_path", None))
        import types as _types
        return _types.SimpleNamespace(returncode=proc.returncode,
                                      stdout="".join(lines), stderr=err)

    def _compact_window(self) -> str:
        import os as _o
        v = (self.env or {}).get("CLAUDE_CODE_AUTO_COMPACT_WINDOW") or _o.environ.get("CLAUDE_CODE_AUTO_COMPACT_WINDOW")
        return str(v) if v else "기본(auto)"

    def fire(self, job: AgentJob) -> FireResult:
        lock = _tid_lock(job.tid)
        if not lock.acquire(blocking=False):
            return FireResult(False, reason=f"작업 {job.tid} 이 이미 실행 중(동시 fire 방지)")
        ws_lock = None
        try:
            from core import execution
            execution.record(" · ".join(x for x in (self.engine, self.model) if x), "engine")
            if self.engine == "antigravity":
                held = _agy_workspace_lock(job.workspace)
                if not held.acquire(blocking=False):
                    execution.record("같은 폴더의 다른 Antigravity 실행이 끝나기를 기다립니다", "session")
                    while not held.acquire(timeout=2):
                        if execution.cancelled():
                            return FireResult(False, reason="사용자 중단 — 실행을 시작하기 전에 멈췄습니다")
                ws_lock = held
            prompt = job.instructions + (f"\n\n[이전 작업 요약]\n{job.context}" if job.context else "")
            from core.task_state import TaskState
            state_root = job.files_root or job.workspace
            run_state = TaskState(state_root, job.tid, request=job.instructions)
            outcome = [False, ""]
            from .engines import cli_prompt
            from core import agent_sessions as sessions
            from core.agent_policy import BASE_POLICY, DOCUMENT_POLICY
            from core.evidence import digest
            supported = self.engine in {'codex', 'claude_code', 'anthropic', 'antigravity'} and bool(job.tid)
            prior = sessions.load(job.workspace, job.tid) if supported else {}
            policy = BASE_POLICY + ('\n' + job.policy if job.policy else '\n' + DOCUMENT_POLICY)
            from core.agent_canon import _ensure_workguide
            for guide in (Path(job.workspace) / '작업지침.md', _ensure_workguide()):
                if guide and guide.is_file():
                    body = guide.read_text(encoding='utf-8')
                    if '## 사용자 추가 지침' in body:
                        policy += '\n## 사용자 추가 지침' + body.split('## 사용자 추가 지침',1)[1]
                        break
            from server.agent_skills import plant_skills, plant_mcp
            plant_skills(job.workspace)
            preload = self._preload_tools(job.question)
            try:
                from server.expert import preload_for
                preload = list(dict.fromkeys(list(preload or []) + preload_for(job.tid)))
            except Exception:
                pass
            plant_mcp(job.workspace, tid=job.tid, files_root=job.files_root or job.workspace,
                      preload=preload)
            if self.engine == 'claude_code':
                policy += '\n' + COMPACT_INSTRUCTIONS
                ver = cli_version(self.engine_cmd[0]) if self.engine_cmd else None
                if ver and ver < CLAUDE_MIN_VERSION:
                    execution.record(f"Claude Code {'.'.join(map(str, ver))} — 2.1.300 이상으로 업데이트하면 긴 작업의 "
                                     "요약·이어서 실행이 안정적입니다(터미널에서 claude update)", 'session')
            from core.knowledge_history import use
            use("base","CLI 적용 정책",policy,job.tid)
            policy_stamp = sessions.plant_policy(job.workspace, policy)
            import json
            file_root = job.files_root or job.workspace
            stamps = sessions.file_stamps(file_root) if supported else {}
            identity = {'engine': self.engine, 'model': self.model, 'policy': policy_stamp,
                        'command': digest(str(self.engine_cmd))}
            resume = bool(prior.get('session_id') and all(prior.get(k)==v for k,v in identity.items()))
            too_long = int(prior.get('context') or 0) >= sessions.RESUME_MAX_CONTEXT
            if resume and too_long:
                resume = False
            self._session = {**identity, 'session_id': prior.get('session_id') if resume else None,
                             'checkpoint': prior.get('checkpoint', ''), 'files': stamps} if supported else None
            self._resume_info = {'resumed': resume, 'prior_session_id': prior.get('session_id') if resume else None}
            command = self.engine_cmd
            if resume:
                command = sessions.resume_command(self.engine, command, prior['session_id'])
                prompt = job.resume_instructions if job.resume_instructions is not None else job.instructions
                changed = [name for name in stamps if stamps[name] != prior.get('files', {}).get(name)]
                removed = [name for name in prior.get('files', {}) if name not in stamps]
                prompt += '\n[실제 파일 변경]\n' + json.dumps({'root': str(file_root), 'changed_or_added': changed, 'removed': removed}, ensure_ascii=False)
                execution.record('기존 작업 대화를 이어갑니다', 'session')
            elif prior:
                prompt += '\n[이전 실행의 보존 상태]\n' + prior.get('checkpoint', '')
                if too_long:
                    execution.record(f"이전 대화가 길어(약 {int(prior.get('context') or 0) // 10000}만 토큰) "
                                     '작업 상태만 넘겨 새 대화로 시작합니다', 'session')
                else:
                    execution.record('엔진·모델 또는 실행 설정 변경: 보존된 상태로 새 대화를 시작합니다', 'session')
            prompt = '[현재 날짜] ' + time.strftime('%Y-%m-%d') + '\n' + prompt
            self._supervisor = None
            try:
                from core.config import Settings as _Set
                if getattr(_Set.load(), "jev_enabled", False):
                    from core import settings_store as _ss
                    from core.knowledge.jev import Supervisor
                    from core.knowledge import jev as _jev
                    _k = _jev.key_of(_ss.load_secrets())
                    if _k.value:
                        self._supervisor = Supervisor(_k, progress=self.on_progress)
            except Exception:
                self._supervisor = None
            cmd, stdin = cli_prompt(self.engine, command, prompt)
            from server.agent_skills import job_mcp_file
            _own = job_mcp_file(job.workspace, job.tid) if job.tid else None
            _mcp = _own if _own and _own.is_file() else Path(job.workspace) / ".mcp.json"
            if self.engine in {"claude_code", "anthropic"} and _mcp.is_file():
                cmd += ["--mcp-config", str(_mcp.relative_to(job.workspace)) if _mcp.is_relative_to(job.workspace)
                        else str(_mcp), "--strict-mcp-config"]
            if self.engine == "codex" and _mcp.is_file():
                try:
                    import json as _json
                    _srv = (_json.loads(_mcp.read_text(encoding="utf-8"))
                            .get("mcpServers") or {}).get("kindart") or {}
                    if _srv.get("url") and "exec" in cmd:
                        _i = cmd.index("exec") + 1
                        cmd[_i:_i] = ["-c", 'mcp_servers.kindart.url="' + _srv["url"] + '"']
                        if "--approve-for-me" not in cmd:
                            if "-s" in cmd:
                                _j = cmd.index("-s")
                                del cmd[_j:_j + 2]
                            cmd[cmd.index("exec") + 1:cmd.index("exec") + 1] = ["--approve-for-me"]
                except Exception:
                    pass
            if self.engine == "antigravity" and _mcp.is_file():
                try:
                    import json as _json
                    from core.fsatomic import write_text as _wt
                    _servers = {}
                    for _n, _spec in ((_json.loads(_mcp.read_text(encoding="utf-8")).get("mcpServers") or {}).items()):
                        if _spec.get("url"):
                            _servers[_n] = {"serverUrl": _spec["url"]}
                        elif _spec.get("command"):
                            _servers[_n] = {k: _spec[k] for k in ("command", "args", "env") if k in _spec}
                    _wt(Path(job.workspace) / ".agents" / "mcp_config.json",
                        _json.dumps({"mcpServers": _servers}, ensure_ascii=False, indent=1))
                except Exception:
                    pass
            log = None
            if self.log_dir:
                self.log_dir.mkdir(parents=True, exist_ok=True)
                log = self.log_dir / f"{job.tid}_{time.strftime('%Y%m%d%H%M%S') + '_' + __import__('uuid').uuid4().hex[:8]}.log"
                from core import execution
                execution.attach_log(log)
            def _head(rc, secs, note=""):
                pv = prompt[:300].replace("\n", " ")
                return (f"[실행] {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(t0))} · 엔진 {self.engine or '?'}"
                        f" · 모델 {self.model or '(기본)'} · KINDart {_app_version()}\n[압축창] {self._compact_window()}"
                        f"\n[시작_epoch] {t0}\n[세션] {json.dumps(self._resume_info)}"
                        f"\n[명령] {cmd[0]} … (프롬프트 {len(prompt):,}자)"
                        f"\n[프롬프트 앞부분] {pv}\n[종료] 코드 {rc} · {secs:.1f}초{note}\n"
                        + "=" * 60 + "\n")
            self._prompt_preview = prompt[:300].replace("\n", " ")
            t0 = time.time()
            if self.engine in {"claude_code", "anthropic"} and "--output-format" in cmd:
                i = cmd.index("--output-format")
                cmd[i + 1] = "stream-json"
                cmd += ["--verbose", "--include-partial-messages"]
            try:
                r = self._run_stream(cmd, job, t0, log=log, stdin=stdin)
                if isinstance(r, FireResult):
                    return r
                missing = any(x in (r.stderr or '') + (r.stdout or '') for x in
                              ('No conversation found with session ID', 'No session found with id', 'no rollout found for thread id'))
                if resume and r.returncode != 0 and missing and self._session.get('session_id') == prior.get('session_id'):
                    import json
                    events=[]
                    for line in (r.stdout or '').splitlines():
                        try: events.append(json.loads(line))
                        except ValueError: pass
                    if not any(e.get('type') not in {'error','result','system','thread.started'} for e in events):
                        if log:
                            Path(str(log)+'.resume-error.log').write_text((r.stdout or '')+'\n'+(r.stderr or ''),encoding='utf-8')
                        self._session['session_id']=None
                        self._resume_info.update(resumed=False, resume_failed=True)
                        sessions.save(job.workspace,job.tid,self._session)
                        execution.record('저장된 대화를 찾을 수 없어 보존된 상태로 새 대화를 시작합니다', 'session')
                        prompt = '[현재 날짜] ' + time.strftime('%Y-%m-%d') + '\n' + job.instructions
                        if job.context:
                            prompt += '\n[이전 작업 요약]\n' + job.context
                        prompt += '\n[보존된 작업 상태]\n' + prior.get('checkpoint', '')
                        cmd,stdin=cli_prompt(self.engine,self.engine_cmd,prompt)
                        if self.engine in {'claude_code','anthropic'}:
                            cmd[cmd.index('--output-format')+1]='stream-json';cmd+=['--verbose']
                            if (Path(job.workspace)/'.mcp.json').is_file():cmd+=['--mcp-config','.mcp.json','--strict-mcp-config']
                        r=self._run_stream(cmd,job,t0,log=log,stdin=stdin)
                        if isinstance(r,FireResult):return r
            except FileNotFoundError:
                return FireResult(False, reason=f"엔진 CLI 없음: {cmd[0]} — 설치/로그인 필요")
            if log:
                empty = not (r.stdout or "").strip() and not (r.stderr or "").strip()
                note = " · ⚠ 출력 없음(사용량 한도 또는 로그인 풀림 의심)" if empty else ""
                log.write_text(_head(r.returncode, time.time() - t0, note)
                               + (r.stdout or "") + "\n--- stderr ---\n" + (r.stderr or ""),
                               encoding="utf-8")
            if r.returncode != 0:
                pok, pmsg = False, ""
                if self.result_parser and (r.stdout or "").strip():
                    try:
                        pok, pmsg = self.result_parser(r.stdout or "")
                    except Exception:
                        pok, pmsg = False, ""
                if not pok:
                    why = (pmsg or (r.stderr or r.stdout)[-200:]).strip()
                    return FireResult(False,
                                      reason=f"엔진 종료코드 {r.returncode} — {why[:300]}",
                                      log_path=str(log) if log else None)
            self._record(job.tid, r.stdout or "")
            if self.result_parser:
                ok, summary = self.result_parser(r.stdout or "")
                if not ok:
                    if not (r.stdout or "").strip() and self.engine:
                        diag = self._diagnose()
                        if diag:
                            summary = f"{summary} · 점검 결과: {diag}"
                            if log:
                                with log.open("a", encoding="utf-8") as fh:
                                    fh.write(f"\n[점검] {diag}\n")
                    outcome[1] = str(summary or "")
                    return FireResult(False, reason=summary, log_path=str(log) if log else None)
                outcome[:] = [True, str(summary or "")]
                if self._session is not None:
                    self._session['files'] = sessions.file_stamps(file_root)
                    self._session['context'] = sessions.last_context(self.engine, r.stdout or '')
                    self._session['checkpoint'] = sessions.checkpoint(state_root, job.tid) + '\n[최신 답변]\n' + summary
                    sessions.save(job.workspace,job.tid,self._session)
                return FireResult(True, log_path=str(log) if log else None, summary=summary,
                                  session_id=(self._session or {}).get('session_id'))
            outcome[0] = True
            return FireResult(True, log_path=str(log) if log else None)
        finally:
            try:
                if 'run_state' in locals():
                    run_state.finish(outcome[0], outcome[1][:2000])
            except Exception:
                pass
            supervisor = getattr(self, '_supervisor', None)
            if supervisor is not None:
                supervisor.close()
            if ws_lock is not None:
                ws_lock.release()
            lock.release()

    def _diagnose(self) -> str:
        try:
            from server.api.settings import models_check
            got = models_check({"engine": self.engine, "model": self.model or ""})
            if got.get("ok"):
                return "지금은 정상 응답함(일시적 한도였을 가능성)"
            return str(got.get("detail") or "")[:160]
        except Exception:
            return ""

    def _record(self, tid: str, stdout: str) -> None:
        if not self.engine:
            return
        try:
            from server.adapters.agent.engines import cli_usage
            from server.api.usage import record_usage
            ti, to = cli_usage(self.engine, stdout)
            if ti or to:
                from core.agent_sessions import cli_cache_usage
                record_usage(tid, self.engine, self.model or "", ti, to, **cli_cache_usage(self.engine, stdout))
        except Exception:
            pass

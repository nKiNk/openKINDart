from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from core.automations import dates, store
from core.processes import group_options, kill_group

TIMEOUT = 900
TIMEOUT_MAX = 7200
MAX_OUT = 20_000

_RUNNING: dict = {}


def running(name: str) -> dict | None:
    st = _RUNNING.get(str(name))
    if st is None:
        from core import execution
        if execution.active("automation:" + name):
            return {"state": "queued"}
        return None
    return {k: v for k, v in st.items() if k != "proc"}


def timeout_of(meta: dict) -> int:
    try:
        t = int(meta.get("timeout") or TIMEOUT)
    except Exception:
        t = TIMEOUT
    return max(10, min(t, TIMEOUT_MAX))


def workspace_of(meta: dict) -> Path:
    ws = (meta.get("workspace") or "").strip()
    if ws:
        return Path(ws)
    return store.home() / "workspace" / "automations" / store.slug(meta.get("name") or "")


def run(name: str, params: dict | None = None, env: dict | None = None,
        trigger: str = "manual") -> dict:
    meta = store.load(name)
    if not meta:
        return {"ok": False, "reason": "그런 자동 작업이 없습니다."}
    stages = [store.stage_path(name, st) for st in (meta.get("pipeline") or [])]
    if not stages:
        one = store.dir_of(name) / "run.py"
        if not one.is_file():
            return {"ok": False, "reason": "실행할 코드(run.py)가 없습니다."}
        stages = [one]
    missing = [st.name for st in stages if not st.is_file()]
    if missing:
        return {"ok": False, "reason": "단계 파일이 없습니다: " + ", ".join(missing)}

    from core import knowledge_history as kh
    kh.begin("automation:"+name,"automation",name,trigger=trigger,parameters=_mask(params,meta))
    ws = workspace_of(meta)
    ws.mkdir(parents=True, exist_ok=True)
    before = {p.name: p.stat().st_mtime_ns for p in ws.iterdir() if p.is_file()}

    from core import settings_store
    run_env = {**os.environ, **settings_store.agent_env(), **(env or {})}
    from core.runtime import home as runtime_home
    run_env["KINDART_HOME"] = str(runtime_home())
    run_env["PYTHONUTF8"] = "1"
    run_env["PYTHONUNBUFFERED"] = "1"
    run_env["PYTHONIOENCODING"] = "utf-8"
    run_env.setdefault("KINDART_USAGE_URL", _usage_url())
    if not getattr(sys, "frozen", False):
        repo = str(Path(__file__).resolve().parents[2])
        prev = run_env.get("PYTHONPATH", "")
        run_env["PYTHONPATH"] = (repo + os.pathsep + prev) if prev else repo
    from core.automations import conditions
    values = {**(meta.get('defaults') or {}), **(params or {})}
    try:
        resolved = conditions.resolve(meta['params'], values, meta.get('contract')) if meta.get('contract') else dates.resolve_params(values)
    except ValueError as exc:
        return {'ok': False, 'reason': str(exc)}
    for k, v in resolved.items():
        run_env[f"KINDART_PARAM_{str(k).upper()}"] = str(v)

    _RUNNING.setdefault(str(name), {"since": time.strftime("%Y-%m-%dT%H:%M:%S"),
                                    "trigger": trigger})
    t0 = time.time()
    limit = timeout_of(meta) if trigger in {"schedule", "trial", "repair_trial", "agent"} else None
    from core.automations import pyruntime
    prep: list[str] = []
    runtimes: list[str] = []

    def _exec(c, e):
        left = None if limit is None else max(10, limit - (time.time() - t0))
        try:
            pr = subprocess.Popen(c, cwd=ws, stdout=subprocess.PIPE,
                                  **group_options(),
                                  stderr=subprocess.PIPE, text=True,
                                  encoding="utf-8", errors="replace",
                                  stdin=subprocess.DEVNULL, env=e)
            st = _RUNNING.get(str(name))
            if st is not None:
                st["proc"] = pr
            from queue import Queue, Empty
            from threading import Thread
            from core import execution
            messages = Queue()
            def read_pipe(pipe, kind):
                try:
                    for line in iter(lambda: pipe.readline(2048), ''):
                        messages.put((kind, line))
                finally:
                    pipe.close()
                    messages.put((kind, None))
            for pipe, kind in ((pr.stdout, 'stdout'), (pr.stderr, 'stderr')):
                Thread(target=read_pipe, args=(pipe, kind), daemon=True).start()
            buffers = {'stdout': '', 'stderr': ''}
            ended, expired = 0, False
            while ended < 2:
                if execution.cancelled() and not st.get('cancelled'):
                    st['cancelled'] = True
                    kill_group(pr)
                if left is not None and time.time() - t0 >= limit and not expired:
                    expired = True
                    kill_group(pr)
                try:
                    kind, line = messages.get(timeout=0.1)
                except Empty:
                    continue
                if line is None:
                    ended += 1
                    continue
                buffers[kind] = (buffers[kind] + line)[-MAX_OUT:]
                if st is not None:
                    st['output'] = (st.get('output', '') + line)[-MAX_OUT:]
                    st['message'] = line.strip() or st.get('message', '')
                execution.record(line.rstrip(), kind)
            pr.wait()
            so, se = buffers['stdout'], buffers['stderr']
            if expired:
                return -1, so, f"{limit}초를 넘겨 중단했습니다. 조회 기간을 줄이거나 제한 시간을 늘리세요."
            if st and st.get("cancelled"):
                return pr.returncode or -1, so, "사용자 중단"
            if pr.returncode in (-9, -15):
                return pr.returncode, so, "사용자 중단"
            return pr.returncode, so, se
        except Exception as ex:
            return -1, "", f"{type(ex).__name__}: {ex}"

    def _run_stage(script: Path):
        from core import execution
        execution.record("단계 실행: " + script.name)
        _RUNNING[str(name)].update(state='running', message='실행 환경 준비: ' + script.name,
                                  stage=script.name, step=idx, total=total)
        code_root = store.dir_of(name) / 'scripts'
        code_files = list(code_root.rglob('*.py')) if code_root.is_dir() else [script]
        local_modules = {p.stem for p in code_files} | {p.relative_to(code_root).parts[0].removesuffix('.py') for p in code_files if p.is_relative_to(code_root)}
        pkgs = sorted({pkg for p in code_files for pkg in pyruntime.packages_for(p.read_text(encoding='utf-8')) if pkg not in local_modules})
        uvp = pyruntime.ensure_uv(log=prep.append) if pkgs else ""
        e = dict(run_env)
        if pkgs and uvp:
            c = pyruntime.uv_cmd(uvp, str(script), pkgs)
            e = pyruntime.uv_env(e)
            rt = "사설(uv) · " + ", ".join(pkgs)
        else:
            py = _python_exe()
            if py:
                c, rt = [py, str(script)], "시스템 파이썬"
            else:
                c, rt = [sys.executable], "내장 해석기"
                e["KINDART_RUN_SCRIPT"] = str(script)
        _RUNNING[str(name)]['message'] = '실행 중: ' + script.name
        rc, so, se = _exec(c, e)
        if rc != 0 and uvp and "ModuleNotFoundError" in se:
            extra = pyruntime.missing_module(se)
            if extra and extra not in pkgs:
                pkgs2 = pkgs + [extra]
                prep.append(f"모듈 보강 · {extra} 추가 후 재시도")
                rt = "사설(uv) · " + ", ".join(pkgs2)
                rc, so, se = _exec(pyruntime.uv_cmd(uvp, str(script), pkgs2),
                                   pyruntime.uv_env(dict(run_env)))
        runtimes.append(rt)
        return rc, so, se

    outs: list[str] = []
    code, err = 0, ""
    total = len(stages)
    for idx, st in enumerate(stages, 1):
        from core import execution
        if execution.cancelled():
            code, err = -1, '사용자 중단'
            break
        rc, so, se = _run_stage(st)
        head = f"[단계 {idx}/{total} · {st.name}]" if total > 1 else ""
        if so:
            outs.append((head + "\n" if head else "") + so.rstrip())
        if rc != 0:
            code = rc
            err = ((head + " ") if head else "") + (se or "")
            break
        code = 0
    out = "\n\n".join(outs)
    runtime = " → ".join(dict.fromkeys(runtimes))
    took = round(time.time() - t0, 1)
    if code != 0 and "ModuleNotFoundError" in err:
        miss = ""
        for ln in err.splitlines():
            if "No module named" in ln:
                miss = ln.split("No module named")[-1].strip(" '\"")
                break
        err += (f"\n\n[안내] 이 컴퓨터의 실행 환경에 {miss or '필요한'} 패키지가 없습니다. "
                "[코드 고치기]로 '표준 라이브러리만으로 다시 써 달라'고 요청하거나, "
                "python.org 파이썬을 설치하고 pip 로 패키지를 설치하세요.")
    elif code != 0 and 'FileNotFoundError' in err:
        err += '\n\n[안내] 입력 파일 경로와 수집 생략 설정을 확인하세요. 수집 기능이 없는 코드라면 카탈로그의 최신 스킬로 다시 설정하세요.'
    elif code != 0 and "사용자 중단" not in err:
        err = (err or "(사유 없음)") + ("\n\n[안내] 실행 조건과 실행 코드를 확인하세요." if name.startswith('preview-') else "\n\n[안내] 같은 실패가 반복되면 [코드 고치기]에 위 사유를 그대로 붙여 요청하세요.")

    made = sorted(p.name for p in ws.iterdir() if p.is_file()
                  and (p.name not in before
                       or p.stat().st_mtime_ns != before[p.name]))
    kept = []
    if made:
        import shutil
        stamp = time.strftime("%Y%m%d_%H%M%S")
        snap = ws / "지난산출"
        for n in made:
            try:
                snap.mkdir(exist_ok=True)
                shutil.copy2(ws / n, snap / f"{stamp}_{n}")
                kept.append(f"지난산출/{stamp}_{n}")
            except Exception:
                kept.append(n)
    rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "trigger": trigger,
           "params": _mask(params or {}, meta), "exit": code, "took": took,
           "resolved": _mask(resolved, meta), "runtime": runtime,
           "prep": prep[-5:],
           "ok": code == 0, "cancelled": "사용자 중단" in err, "files": kept or made,
           "stdout": out[:MAX_OUT], "stderr": err[:MAX_OUT]}
    try:
        kh.update(answer=kh.redact(rec["stdout"] if rec["ok"] else rec["stderr"]),success=rec["ok"],
                  files=[{"path":n,"sha256":kh.file_hash(ws/n)} for n in made])
        store.record_run(name, rec)
    finally:
        _RUNNING.pop(str(name), None)
    if took >= 30:
        try:
            from core.notify import notify
            notify(f"자동 작업 {'성공' if code == 0 else '실패'}",
                   f"{name} · {took:.0f}초")
        except Exception:
            pass
    from core import execution
    execution.outcome("finished" if code == 0 else "failed", "" if code == 0 else err)
    for file in kept or made:
        execution.record(file, "artifact")
    return {"ok": code == 0, "run": rec, "workspace": str(ws)}


def run_for_agent(name: str, params: dict | None = None, env: dict | None = None, parent_target: str = "") -> dict:
    import time as _t
    from core import execution
    meta = store.load(name)
    if not meta:
        return {"ok": False, "reason": "그런 자동 작업이 없습니다."}
    if running(name):
        return {"ok": False, "reason": "이미 실행 중입니다. 끝난 뒤 다시 부르세요."}
    box = {}
    started = execution.start("automation:" + name, "automation",
                              lambda *a: box.__setitem__("res", run(*a)),
                              args=(name, params, env, "agent"),
                              cancel=lambda: request_cancel(name), child=True, parent_target=parent_target)
    if not started:
        return {"ok": False, "reason": "이미 실행 중입니다."}
    try:
        execution.record(f"자동 작업 실행: {name}", "progress")
    except Exception:
        pass
    deadline = _t.time() + timeout_of(meta) + 30
    while execution.active("automation:" + name):
        if _t.time() > deadline:
            execution.cancel("automation:" + name)
        _t.sleep(0.2)
    return box.get("res") or {"ok": False, "reason": "실행 결과를 받지 못했습니다."}


def request_cancel(name: str) -> bool:
    from core import execution
    if str(name) in _RUNNING:
        _RUNNING[str(name)]["cancelled"] = True
    if execution.cancel("automation:" + name):
        return True
    st = _RUNNING.get(str(name)) or {}
    pr = st.get("proc")
    if pr is None:
        return False
    try:
        kill_group(pr)
    except Exception:
        pass
    return True


def run_async(name: str, params: dict | None = None, env: dict | None = None,
              trigger: str = "manual") -> dict:
    if running(name):
        return {"ok": False, "reason": "이미 실행 중입니다."}
    meta = store.load(name)
    if not meta:
        return {"ok": False, "reason": "그런 자동 작업이 없습니다."}
    from core import execution
    started = execution.start("automation:" + name, "automation", run,
                              args=(name, params, env, trigger),
                              cancel=lambda: request_cancel(name))
    if not started:
        return {"ok": False, "reason": "이미 실행 중입니다."}
    return {"ok": True, "started": True, "timeout": timeout_of(meta)}


def _mask(values: dict, meta: dict) -> dict:
    secret_keys = {str(p.get("key") or "") for p in (meta.get("params") or [])
                   if p.get("secret")}
    out = {}
    for k, v in (values or {}).items():
        sv = str(v)
        out[k] = ("****" if (k in secret_keys and sv) else sv)
    return out


_PY_CACHE: dict = {}


def _usage_url() -> str:
    try:
        from core.runtime import home
        port = (home() / "runtime_port.txt").read_text(encoding="utf-8").strip()
        return f"http://127.0.0.1:{port}/api/usage/dart/note" if port else ""
    except Exception:
        return ""


def _python_exe() -> str:
    import shutil
    if "p" in _PY_CACHE:
        return _PY_CACHE["p"]
    if not getattr(sys, "frozen", False):
        _PY_CACHE["p"] = sys.executable
        return sys.executable
    for cand in ("python3", "python", "py"):
        p = shutil.which(cand)
        if not p:
            continue
        try:
            r = subprocess.run([p, "--version"], capture_output=True, text=True,
                               encoding="utf-8", errors="replace",
                               timeout=10, stdin=subprocess.DEVNULL)
            if r.returncode == 0 and "Python" in (r.stdout + r.stderr):
                _PY_CACHE["p"] = p
                return p
        except Exception:
            continue
    _PY_CACHE["p"] = ""
    return ""

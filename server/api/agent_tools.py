from __future__ import annotations

import json
import os
import re
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException

router = APIRouter(prefix="/api/agent/tools", tags=["agent-tools"])

from core.tool_catalog import TOOLS_SCHEMA, OPEN_TOOLS


_PATHISH = re.compile(r"^\.agent-results[\\/]|\.[A-Za-z0-9]{1,6}$")
_IN_TEXT = re.compile(r"(?<![\w/\\.:~-])\.agent-results[\\/][^\s\"'`<>|,;()\[\]]+")


def _abs_in_text(base: Path, text: str) -> str:
    if ".agent-results" not in text:
        return text

    def rep(m):
        token = m.group(0)
        for cut in range(0, 3):
            name = token[:len(token) - cut] if cut else token
            if not name or (cut and token[len(token) - cut:].strip(".:")):
                break
            try:
                if (base / name).is_file():
                    return str(base / name) + token[len(name):]
            except (OSError, ValueError):
                break
        return token
    return _IN_TEXT.sub(rep, text)


def _abs_paths(workspace: Path, content: str) -> str:
    base = Path(workspace).resolve()
    try:
        data = json.loads(content)
    except (TypeError, ValueError):
        return _abs_in_text(base, content) if isinstance(content, str) else content
    if not isinstance(data, (dict, list)):
        return content
    changed = False

    def fix(v):
        nonlocal changed
        if isinstance(v, dict):
            return {k: fix(x) for k, x in v.items()}
        if isinstance(v, list):
            return [fix(x) for x in v]
        if (isinstance(v, str) and 2 < len(v) <= 400 and "\n" not in v and "://" not in v
                and _PATHISH.search(v) and not os.path.isabs(v)):
            try:
                p = base / v
                if p.is_file():
                    changed = True
                    return str(p)
            except (OSError, ValueError):
                pass
        if isinstance(v, str) and ".agent-results" in v:
            w = _abs_in_text(base, v)
            if w != v:
                changed = True
                return w
        return v

    fixed = fix(data)
    return json.dumps(fixed, ensure_ascii=False) if changed else content


@router.get("")
def tool_list():
    from core.tool_catalog import TOOLS_SCHEMA
    from core.tool_catalog import parameters
    return {"ok": True, "tools": [
        {"name": t["name"], "description": t["description"],
         "params": t.get("params") or {}, "required": t.get("required") or [],
         "parameters": parameters(t)}
        for t in TOOLS_SCHEMA if t["name"] in OPEN_TOOLS]}


@router.post("/{name}")
def tool_call(name: str, payload: dict = Body(default={})):
    if name not in OPEN_TOOLS:
        raise HTTPException(404, f"그런 도구가 없습니다: {name}")
    if name == "submit_plan" and not str((payload or {}).get("tid") or "").strip():
        raise HTTPException(400, "계획 제출에는 실행 지시의 tid가 필요합니다.")
    from core import settings_store as _ss
    from server.adapters.agent.api_runner import _run_tool, _bounded_result
    from core.config import Settings
    args = dict((payload or {}).get("args") or {})
    ws = str((payload or {}).get("workspace") or "").strip()
    if not ws:
        ws = str(getattr(Settings.load(), "workspace", "") or "")
    wsp = Path(ws) if ws else Path.cwd()
    try:
        import time
        started = time.perf_counter()
        from core import execution
        tid = str((payload or {}).get("tid") or "")
        with execution.for_target(tid):
            out = _run_tool(wsp, name, args, {**_ss.agent_env(""), "KINDART_VIA_BRIDGE": "1"}, tid=tid)
        from core.task_state import TaskState
        state = TaskState(wsp, str((payload or {}).get("tid") or ""))
        state.record(name, args, out, time.perf_counter() - started)
        state.event({"kind": "tool", "tool": name, "seconds": time.perf_counter() - started, "output_chars": len(out.content)})
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"도구 실행 실패: {e}")
    content = _abs_paths(wsp, out.content)
    result = _bounded_result(wsp, content)
    if result != content:
        result = _abs_paths(wsp, result)
    return {"ok": not out.is_error, "result": result}

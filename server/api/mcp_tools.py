from __future__ import annotations

import json
from pathlib import Path
from core.tool_results import ToolResult

from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse, Response

router = APIRouter(prefix="/api/mcp/tools", tags=["mcp"])

PROTOCOL = "2025-06-18"
SERVER_NAME = "kindart"


def _tools(preload=()) -> list[dict]:
    from core.tool_catalog import TOOLS_SCHEMA
    from core.tool_catalog import parameters
    from core.tool_catalog import OPEN_TOOLS
    return [{"name": t["name"], "description": t["description"], "inputSchema": parameters(t),
             **({"_meta": {"anthropic/alwaysLoad": True}} if t["name"] in preload else {})}
            for t in TOOLS_SCHEMA if t["name"] in OPEN_TOOLS]


def _call(name: str, arguments: dict, tid: str, ws: str) -> ToolResult:
    from fastapi import HTTPException
    from server.api.agent_tools import tool_call
    try:
        out = tool_call(name, {"args": arguments or {}, "workspace": ws, "tid": tid})
    except HTTPException as e:
        raise ValueError(str(e.detail))
    return ToolResult(out["result"], is_error=not out["ok"])


def _rpc(req: dict, tid: str, ws: str, preload=()):
    rid = req.get("id")
    method = str(req.get("method") or "")
    params = req.get("params") or {}
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": rid, "result": {
            "protocolVersion": params.get("protocolVersion") or PROTOCOL,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": "1"},
            "instructions": "KINDart 프로그램의 조회·변환·문서 도구. 직접 스크립트를 짜기 전에 이 도구부터 쓴다. "
                            "실행 지시의 작업 폴더·tid 는 서버가 알고 있어 인자로 넘기지 않는다."}}
    if method in ("notifications/initialized", "notifications/cancelled"):
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": rid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": rid, "result": {"tools": _tools(preload)}}
    if method == "tools/call":
        name = str(params.get("name") or "")
        try:
            output = _call(name, dict(params.get("arguments") or {}), tid, ws)
            return {"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": output.content}], "isError": output.is_error}}
        except Exception as e:
            return {"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": f"도구 오류: {e}"}], "isError": True}}
    if method.startswith("notifications/"):
        return None
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"지원하지 않는 메서드: {method}"}}


@router.post("")
async def mcp_post(request: Request, tid: str = "", ws: str = "", preload: str = ""):
    try:
        body = json.loads((await request.body()).decode("utf-8") or "{}")
    except ValueError:
        return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "JSON 파싱 실패"}}, status_code=400)
    reqs = body if isinstance(body, list) else [body]
    from starlette.concurrency import run_in_threadpool
    pre = preload.split(",")
    out = [r for r in await run_in_threadpool(lambda: [_rpc(x, tid, ws, pre) for x in reqs if isinstance(x, dict)])
           if r is not None]
    if not out:
        return Response(status_code=202)
    return JSONResponse(out if isinstance(body, list) else out[0], headers={"Mcp-Session-Id": tid or "kindart"})


@router.get("")
def mcp_get():
    return Response(status_code=405)


@router.delete("")
def mcp_delete():
    return Response(status_code=204)


def server_url(tid: str, ws: str, preload=()) -> str:
    from urllib.parse import urlencode
    from server.agent_skills import _server_port
    return f"http://127.0.0.1:{_server_port()}/api/mcp/tools?" + urlencode({"tid": tid, "ws": ws, **({"preload": ",".join(preload)} if preload else {})})

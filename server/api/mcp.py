from __future__ import annotations

import re

from fastapi import APIRouter, Body, HTTPException

from server.agent_skills import list_mcp, remove_mcp, save_mcp

router = APIRouter(prefix="/api/mcp", tags=["mcp"])


@router.get("/list")
def mcp_list():
    d = list_mcp()
    return {"ok": True,
            "servers": [{"name": k, **v} for k, v in sorted(d.items())]}


@router.post("/add")
def mcp_add(payload: dict = Body(default={})):
    name = str((payload or {}).get("name") or "").strip()
    spec = str((payload or {}).get("spec") or "").strip()
    if not name or not re.fullmatch(r"[\w.-]{1,40}", name):
        raise HTTPException(400, "서버 이름은 영문·숫자·점·밑줄 40자 이내입니다.")
    if not spec:
        raise HTTPException(400, "실행 명령 또는 URL 을 적어 주세요.")
    if re.match(r"^https?://", spec, re.I):
        save_mcp(name, {"url": spec})
    else:
        save_mcp(name, {"command": spec})
    return {"ok": True, "name": name}


@router.post("/{name}/remove")
def mcp_remove(name: str):
    if not remove_mcp(name):
        raise HTTPException(404, "그 서버가 없습니다.")
    return {"ok": True}

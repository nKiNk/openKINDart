from __future__ import annotations

import re
import shutil
import threading
from pathlib import Path

from core.config import home


def _bundled_dir() -> Path:
    import sys
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    return base / "data" / "agent_skills"


def _native_body(body: str, name: str, description: str = "") -> str:
    import yaml
    match = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", body, re.S)
    meta = yaml.safe_load(match.group(1)) if match else {}
    if not isinstance(meta, dict):
        raise ValueError("스킬 머리말은 YAML 객체여야 합니다")
    meta = dict(meta or {})
    meta['name'] = name
    meta['description'] = str(meta.get('description') or meta.get('when_to_use') or description or name)
    return '---\n' + yaml.safe_dump(meta, allow_unicode=True, sort_keys=False).strip() + '\n---\n\n' + (match.group(2) if match else body)


_PLANT_LOCKS: dict[str, threading.Lock] = {}
_PLANT_GUARD = threading.Lock()
_SKIP_TMP = shutil.ignore_patterns(".*.tmp")


def plant_skills(workspace: str | Path) -> int:
    key = str(Path(workspace).resolve())
    with _PLANT_GUARD:
        lock = _PLANT_LOCKS.setdefault(key, threading.Lock())
    with lock:
        return _plant_skills(workspace)


def _plant_skills(workspace: str | Path) -> int:
    from core.fsatomic import write_text
    from core import execution
    from core.skills.attach import ref_dir
    import hashlib
    ws = Path(workspace)
    ws.mkdir(parents=True, exist_ok=True)
    dst = ws / '.claude' / 'skills'
    entries = {}
    for root in (_bundled_dir(), home() / 'agent_skills'):
        if root.is_dir():
            for d in sorted(root.iterdir()):
                if d.is_dir() and (d / 'SKILL.md').is_file():
                    entries[d.name] = (d / 'SKILL.md', d)
    us = home() / 'skills'
    for f in sorted(us.glob('*.md')):
        name = 'catalog-' + hashlib.sha256(f.stem.encode()).hexdigest()[:16]
        entries[name] = (f, ref_dir(home(), f.stem))
    count = _plant_tools_skill(dst)
    for name, (source, refs) in entries.items():
        try:
            if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,63}', name):
                raise ValueError('스킬 폴더 이름은 영문 소문자·숫자·하이픈이어야 합니다')
            target = dst / name
            if refs.is_dir():
                shutil.copytree(refs, target, dirs_exist_ok=True, ignore=_SKIP_TMP)
            if name == "k-dart":
                from core.dart.bundle import export_client
                export_client(target / "_kindart_dart")
            if name == "disclosure-checklist":
                from core import checklists
                checklists.overlay(target / "forms")
            body = source.read_text(encoding='utf-8')
            if name.startswith('catalog-'):
                import yaml
                from core.skills.store import _parse
                original = _parse(body)
                body = '---\n' + yaml.safe_dump({'name': name, 'description': str(original.get('when_to_use') or original.get('name') or source.stem)}, allow_unicode=True) + '---\n' + original['body']
            write_text(target / 'SKILL.md', _native_body(body, name, source.stem))
            count += 1
        except Exception as error:
            execution.record(f'스킬 준비 실패: {name} · {type(error).__name__}: {error}', 'skill')
    codex = ws / '.agents' / 'skills'
    for name in ['kindart-tools', *entries]:
        source = dst / name
        if (source / 'SKILL.md').is_file():
            shutil.copytree(source, codex / name, dirs_exist_ok=True, ignore=_SKIP_TMP)
    execution.record(f'스킬 {count}개 준비 완료', 'skill')
    return count


def list_agent_skills() -> list[dict]:
    import re
    out, seen = [], set()
    for kind, root in (("기본", _bundled_dir()), ("외부", home() / "agent_skills")):
        if not root.is_dir():
            continue
        for d in sorted(root.iterdir()):
            f = d / "SKILL.md"
            if not (d.is_dir() and f.is_file()) or d.name in seen:
                continue
            seen.add(d.name)
            head = f.read_text(encoding="utf-8", errors="replace")[:2000]
            m = re.search(r"^description:\s*(.+)$", head, re.M)
            out.append({"name": d.name, "kind": kind, "dir": d,
                        "desc": (m.group(1).strip() if m else "")[:160]})
    return out


def get_agent_skill(name: str) -> dict | None:
    for s in list_agent_skills():
        if s["name"] == name:
            d = s["dir"]
            body = (d / "SKILL.md").read_text(encoding="utf-8", errors="replace")
            extras = sorted(str(f.relative_to(d)) for f in d.rglob("*")
                            if f.is_file() and f.name != "SKILL.md")
            return {"name": name, "body": body, "extras": extras}
    return None


def agent_skill_index(question: str = "") -> str:
    from core.planning import routes
    rows = list_agent_skills()
    selected = {skill for skill, _ in routes(question, document=True) if skill}
    if selected:
        rows = [r for r in rows if r.get("kind") == "외부" or r["name"] in selected
                or r["name"] in question]
    if not rows:
        return ""
    lines = [f"- {r['name']} — {r['desc']}" for r in rows]
    return ("[에이전트 스킬] 아래 스킬도 use_skill 로 본문을 꺼내 쓸 수 있다. "
            "딸린 스크립트는 워크스페이스 .claude/skills/<이름>/ 에 있다.\n"
            + "\n".join(lines))


def _mcp_file():
    return home() / "mcp_servers.json"


def list_mcp() -> dict:
    import json
    f = _mcp_file()
    if not f.is_file():
        return {}
    try:
        return json.loads(f.read_text(encoding="utf-8")) or {}
    except Exception:
        return {}


def save_mcp(name: str, spec: dict) -> None:
    import json
    d = list_mcp()
    d[name] = spec
    _mcp_file().write_text(json.dumps(d, ensure_ascii=False, indent=1),
                           encoding="utf-8")


def remove_mcp(name: str) -> bool:
    import json
    d = list_mcp()
    if name not in d:
        return False
    del d[name]
    _mcp_file().write_text(json.dumps(d, ensure_ascii=False, indent=1),
                           encoding="utf-8")
    return True


def job_mcp_file(workspace: str | Path, tid: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", str(tid))[:80] or "job"
    return Path(workspace) / ".agent-state" / "mcp" / f"{safe}.json"


def plant_mcp(workspace: str | Path, tid: str = "", files_root: str = "", preload=()) -> int:
    import json
    import shlex
    try:
        d = dict(list_mcp() or {})
        ws = Path(workspace)
        if not ws.is_dir():
            return 0
        servers = {}
        if tid:
            from server.api.mcp_tools import server_url
            servers["kindart"] = {"type": "http", "url": server_url(tid, files_root or str(ws), preload=preload)}
        for name, spec in d.items():
            if spec.get("url"):
                servers[name] = {"type": "http", "url": spec["url"]}
            elif spec.get("command"):
                parts = shlex.split(spec["command"])
                if not parts:
                    continue
                servers[name] = {"command": parts[0], "args": parts[1:]}
        if not servers:
            return 0
        body = json.dumps({"mcpServers": servers}, ensure_ascii=False, indent=1)
        (ws / ".mcp.json").write_text(body, encoding="utf-8")
        if tid:
            from core.fsatomic import write_text
            write_text(job_mcp_file(ws, tid), body)
        return len(servers)
    except Exception:
        return 0


def _server_port() -> int:
    import os
    try:
        t = (home() / "runtime_port.txt").read_text(encoding="utf-8").strip()
        if t.isdigit():
            return int(t)
    except Exception:
        pass
    try:
        return int(os.environ.get("KINDART_PORT") or 8899)
    except ValueError:
        return 8899


def _tools_skill_body() -> str:
    import json
    from core.tool_catalog import TOOLS_SCHEMA
    from core.tool_catalog import OPEN_TOOLS
    base = f"http://127.0.0.1:{_server_port()}/api/agent/tools"
    import sys, shlex
    command = shlex.quote(sys.executable.replace('\\','/'))
    if getattr(sys,'frozen',False):
        command += ' --agent-tool'
    else:
        command += ' .claude/skills/kindart-tools/call.py'
    rows = [f"- [{t['name']}](references/{t['name']}.md) — {t['description'].split('。')[0][:110]}"
            for t in TOOLS_SCHEMA if t['name'] in OPEN_TOOLS]
    return f"""---
name: kindart-tools
description: KINDart 프로그램이 자체 구현한 조회·변환 도구를 로컬 HTTP 로 쓴다. DART 공시 검색, KIND 전수 검색, 재무제표 추출, 네이버 증권 시세, 서식 검색·기한 계산, DSD/KSD 엑셀 변환이 여기 있다. 직접 스크립트를 짜기 전에 이 도구부터 확인하라.
---

# kindart-tools — 프로그램 기본 도구

같은 도구가 **MCP 도구 `mcp__kindart__<도구명>`** 으로 이미 붙어 있으면 그것을 바로 부른다.
작업 폴더·tid 는 서버가 알고 있어 넘기지 않고, 이 문서와 참조 파일을 읽을 필요도 없다.
아래 HTTP 호출법은 MCP 도구가 보이지 않거나, 호출이 승인 오류(approval)로 실패할 때의 예비 경로다.
**MCP 호출이 "requires approval" 로 실패하면 웹 검색으로 가지 말고 같은 도구를 아래 명령으로 부른다.**

KINDart 서버가 이 컴퓨터의 `{base}` 에 도구를 열어 두었다.
직접 OpenDART 를 호출하는 스크립트를 짜기 전에, 같은 일을 하는 도구가
여기 있는지 먼저 보라 — 키 관리·페이지네이션·인코딩이 이미 처리돼 있다.

## 호출법(예비)

제공된 호출 명령은 JSON 직렬화와 HTTP 전송을 처리한다. 실행파일 배포판에서는 별도 Python 설치가 필요 없다. Windows에서도 셸의 curl·임시 경로로
JSON을 조립하지 않는다. 실행 지시의 정확한 workspace와 tid를 전달한다.

```bash
{command} guide_bundle --workspace "작업 폴더" --tid "작업 ID" --query "타법인 취득" --query "타법인 예외" --query "종속회사 취득"
```

다른 도구의 인자는 작업 폴더의 JSON 파일에 쓰고 같은 파일을 넘긴다.

```bash
{command} 도구명 --workspace "작업 폴더" --tid "작업 ID" --args-file "인자.json"
```

인자 파일은 도구 인자 객체만 담는다. 배열·불리언·0을 원래 타입으로 유지한다.
공유 연구 저장소를 실제 조사 폴더로 대신하지 않는다.
응답의 stored 경로에는 전체 결과가 보존된다. omitted_chunks와 missing을 확인하고
필요한 근거만 더 읽는다. 도구 스키마는 아래 참조 파일에서 확인한다.

PowerShell에서 따옴표로 감싼 실행 파일 경로 앞에는 `&`를 붙인다.

## 도구 목록

""" + "\n\n".join(rows) + "\n"


def _plant_tools_skill(dst: Path) -> int:
    import json
    from core.fsatomic import write_text
    from core.tool_catalog import TOOLS_SCHEMA
    from core.tool_catalog import OPEN_TOOLS
    from core.tool_catalog import parameters
    d = dst / 'kindart-tools'
    write_text(d / 'SKILL.md', _tools_skill_body())
    import sys
    base = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[1]))
    write_text(d / 'call.py', (base / 'server' / 'tool_client.py').read_text(encoding='utf-8'))
    write_text(d / 'connection.json', json.dumps({'base': f'http://127.0.0.1:{_server_port()}/api/agent/tools'}))
    for tool in TOOLS_SCHEMA:
        if tool['name'] in OPEN_TOOLS:
            body = '# ' + tool['name'] + '\n' + tool['description'] + '\n\n```json\n' + json.dumps(parameters(tool), ensure_ascii=False, indent=2) + '\n```\n'
            write_text(d / 'references' / (tool['name'] + '.md'), body)
    return 1

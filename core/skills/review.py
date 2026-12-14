from __future__ import annotations

import json
import re
from pathlib import Path

from core.skills import store

MIN_TURNS_DEFAULT = 10
MAX_TOOLLINE = 120

_TURN = re.compile(r"^--- turn (\d+) ", re.M)
_TOOL = re.compile(r"^(?:tool|text-toolcall) (\w+)\((.*?)\) ->", re.M)


def run_shape(log_path: str | Path) -> dict:
    try:
        text = Path(log_path).read_text(encoding="utf-8", errors="replace")
    except Exception:
        return {"turns": 0, "tools": [], "sequence": []}
    if any(line.startswith('{"type"') or line.startswith('{"') for line in text.splitlines()[:200]):
        return _shape_from_jsonl(text)
    turns = max((int(t) for t in _TURN.findall(text)), default=-1) + 1
    seq = []
    for name, args in _TOOL.findall(text):
        seq.append(f"{name}({args[:110]})")
    return {"turns": turns, "tools": sorted({s.split('(')[0] for s in seq}),
            "sequence": seq[:MAX_TOOLLINE]}


def _shape_from_jsonl(text: str) -> dict:
    seq, turns = [], 0
    api_turns = set()
    for line in text.splitlines():
        try:
            d = json.loads(line)
        except Exception:
            continue
        if d.get('type') == 'tool_result' and 'turn' in d:
            api_turns.add(d['turn'])
            seq.append(f"{d['tool']}({json.dumps(d.get('args') or {}, ensure_ascii=False)[:110]})")
        elif d.get("type") == "assistant":
            calls = [c for c in ((d.get("message") or {}).get("content") or [])
                     if isinstance(c, dict) and c.get("type") == "tool_use"]
            if calls:
                turns += 1
            for c in calls:
                name = str(c.get("name") or "").replace("mcp__kindart__", "")
                seq.append(f"{name}({json.dumps(c.get('input') or {}, ensure_ascii=False)[:110]})")
        elif d.get("type") == "item.completed":
            item = d.get("item") or {}
            if item.get("type") in ("command_execution", "mcp_tool_call", "function_call"):
                turns += 1
                seq.append(f"{item.get('name') or item.get('type')}({str(item.get('command') or item.get('arguments') or '')[:110]})")
    return {"turns": turns + len(api_turns), "tools": sorted({x.split('(')[0] for x in seq}), "sequence": seq[:MAX_TOOLLINE]}


def worth_review(shape: dict, min_turns: int = MIN_TURNS_DEFAULT) -> bool:
    return int(shape.get("turns") or 0) >= int(min_turns)


PROMPT = """너는 공시 실무 에이전트의 작업 기록을 보고 **재사용할 절차(스킬)**를 뽑는다.

[판정 기준 — 이 둘로만 판단한다]
1) 아래 '보유 스킬' 만으로 이 작업을 처리할 수 있었는가?
   - 할 수 있었다면 decision="none". 비슷하지만 한 단계가 빠졌을 뿐이면 "improve".
2) 새 절차를 적어 두면 **다음에 같은 종류의 일을 할 때 재작업 시간이 현저히 줄어드는가?**
   - 한 번뿐인 조사, 이미 도구 설명에 적힌 당연한 사용법이면 decision="none".

[보유 스킬]
{index}

[내장 도구 — 절차서의 단계는 이 도구 이름으로 쓴다. 원문을 스크립트로 긁거나 표를 파싱하는 절차는 쓰지 않는다(도구가 한다)]
{tools_available}

[이번 작업]
지시: {instructions}
도구 호출 {turns}턴, 사용 도구: {tools}
호출 순서:
{sequence}
산출물: {deliverables}
결과 요약: {summary}

[자동화 판단]
이 작업의 핵심이 **정해진 절차로 데이터를 모아 표를 만드는 일**이고 판단·해석이
필요 없다면 automatable=true 로 두고, 그 일을 한 스크립트 파일명을 적어라.
규정 해석·문맥 판단·자연어 요약이 결과의 핵심이면 false 다.

[출력 — JSON 하나만, 다른 말 없이. name·when_to_use·why·body 는 모두 한국어로.]
{{"decision": "none" | "new" | "improve",
  "name": "스킬 이름 — **한국어 명사형** 짧게 (예: 서식 항목 기재방법 조사). 개선이면 기존 이름 그대로",
  "when_to_use": "어떤 요청일 때 이 스킬을 꺼내는지 한 줄",
  "tools": ["실제로 쓴 도구 이름"],
  "why": "왜 이 판정인지 한 줄 — 기준 1,2 에 비추어",
  "automatable": true | false,
  "script": "LLM 없이 돌릴 수 있다면 그 일을 한 스크립트 파일명(없으면 \"\")",
  "missing": "그 스크립트를 자동 작업으로 만들려면 보완할 점(하드코딩된 값·빠진 인자·오류 처리). 없으면 \"\"",
  "body": "마크다운 절차서. ## 언제 / ## 순서(번호 매긴 단계, 각 단계에 쓸 도구와 인자 요령) / ## 함정(이번에 막혔던 지점과 우회) 세 절로."}}

decision 이 "none" 이면 name/body 는 빈 문자열로 둔다."""


def build_prompt(instructions: str, shape: dict, deliverables: list[str],
                 summary: str) -> str:
    try:
        from core.tool_catalog import OPEN_TOOLS
        tools_available = ", ".join(OPEN_TOOLS)
    except Exception:
        tools_available = "(목록 없음)"
    return PROMPT.format(
        index="\n".join(store.index_lines()) or "(아직 없음)",
        tools_available=tools_available,
        instructions=(instructions or "")[:1500],
        turns=shape.get("turns") or 0,
        tools=", ".join(shape.get("tools") or []) or "(없음)",
        sequence="\n".join(shape.get("sequence") or []) or "(없음)",
        deliverables=", ".join(deliverables[:20]) or "(없음)",
        summary=(summary or "")[:1500])


def parse_verdict(text: str) -> dict | None:
    s = (text or "").strip()
    if s.startswith("```"):
        s = re.sub(r"^```[a-z]*\n?|\n?```$", "", s, flags=re.S).strip()
    i, j = s.find("{"), s.rfind("}")
    if i < 0 or j <= i:
        return None
    try:
        d = json.loads(s[i:j + 1])
    except Exception:
        return None
    if not isinstance(d, dict):
        return None
    dec = str(d.get("decision") or "").lower()
    if dec not in ("none", "new", "improve"):
        return None
    d["decision"] = dec
    if dec != "none" and not (d.get("name") and d.get("body")):
        return None
    return d


def apply_verdict(v: dict, tid: str, auto: bool) -> dict:
    if v.get("decision") == "none":
        return {"ok": True, "decision": "none", "why": v.get("why", "")}
    meta = {"name": v["name"], "when_to_use": v.get("when_to_use", ""),
            "tools": v.get("tools") or [], "why": v.get("why", ""),
            "body": v.get("body", ""), "sources": [tid],
            "automatable": "yes" if v.get("automatable") else "",
            "script": v.get("script") or "", "missing": v.get("missing") or ""}
    if v["decision"] == "improve":
        old = store.get(v["name"])
        if old:
            meta["created"] = old.get("created")
            meta["uses"] = old.get("uses") or 0
            src = old.get("sources") or []
            meta["sources"] = (src if isinstance(src, list) else [src]) + [tid]
            try:
                meta["version"] = int(old.get("version") or 1) + (1 if auto else 0)
            except Exception:
                meta["version"] = 2
    from core.knowledge_history import propose_skill
    proposal=propose_skill(meta,tid,auto)
    if proposal:
        return {"ok":True,"decision":v["decision"],"name":meta["name"],"adopted":False,
                "proposal":proposal,"why":"업무 지식 및 변경 이력에서 검토 · "+meta["why"]}
    p = store.save(meta, pending=False)
    return {"ok": True, "decision": v["decision"], "name": meta["name"],
            "adopted": auto, "path": str(p), "why": v.get("why", "")}

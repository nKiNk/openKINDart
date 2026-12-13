from __future__ import annotations

import json
import re
from pathlib import Path

PASS_SCORE = 80
MAX_ITEMS = 10

DRAFT_PROMPT = """너는 공시 실무 작업의 완료 기준표를 쓴다. 조사·작성은 하지 마라. JSON 만 낸다.

[규칙]
- 기준 하나 = 확인할 명제 하나. 끝났을 때 결과물을 보고 충족/미충족을 가를 수 있어야 한다.
- 이 요청에 필요한 것만 3~6개. 기준 하나는 40자 안팎 한 줄. 괄호 설명·예시 나열은 쓰지 않는다.
- 대상 회사·문서·기간·수치·서식 항목처럼 구체적으로 쓴다.
- 필수(must=true): 빠지면 결과를 쓸 수 없는 것. 가점(must=false): 있으면 더 좋은 것. weight 1~3.
- 수치·판단에 근거가 필요하면 '값마다 출처를 밝힘'으로 쓴다. 어느 문서·어느 원천에서 가져와야 하는지는 정하지 않는다. 조사 전에는 무엇이 그 값의 정본인지 모른다(거래소 목록, DART 정형 자료·기업개황, 공시 원문, 법령이 모두 정본일 수 있다). 요청이 원천을 지정했을 때만 그 원천을 적는다.
- 정답 하나를 베낀 기준(특정 숫자를 미리 단정)과 막연한 기준('정확히 작성')은 쓰지 않는다.
- 요청에 없는 요구(사례 추가·추가 분석·다른 산출물)를 기준으로 만들지 않는다. 기준은 요청을 쪼갠 것이다.
- 자료가 없을 수 있는 항목(예: 비상장사의 옛 연도 재무, 공시가 없는 기간)은 '있으면 채우고 없으면 없다고 근거와 함께 밝힘'으로 쓴다. 자료 유무를 미리 단정해 필수로 요구하지 않는다.
- calls: 이 요청을 끝내는 데 예상되는 도구 호출 수(파일 읽기·검색·조회·편집 한 번이 1회). 어림수라도 숫자로.
- 짧은 질문·단순 조회·설명 요청처럼 기준표가 필요 없으면 {"skip": true, "reason": "…"} 만 낸다.

[작업] {work}
[요청] {request}

출력: {"skip": false, "calls": 20, "items": [{"text": "…", "must": true, "weight": 2}]}"""

GRADE_PROMPT = """너는 공시 실무 결과물 채점자다. 작업 대화는 모른다. 아래 기준표·요청·결과만 보고 매긴다.
기준마다 충족(met=true) 또는 미충족(met=false)과 이유(why, 한 문장, 근거가 되는 결과 위치나 빠진 것)를 쓴다.
결과에서 확인할 수 없으면 미충족이다. 추측해서 충족으로 주지 마라. JSON 만 낸다.
출처·근거 기준은 결과가 값의 출처를 밝혔고 그것이 공식 원천(거래소 목록, DART 자료·기업개황, 공시 원문, 법령)이면 충족이다. 기준이 예로 든 문서와 다른 원천이어도 된다. 요청이 원천을 지정한 경우에만 그 원천이어야 한다.

[요청] {request}
[기준표]
{items}
[에이전트 최종 답변]
{answer}
[이번 실행에서 바뀐 파일과 내용 일부]
{evidence}

출력: {"results": [{"id": "r1", "met": true, "why": "…"}]}"""


def _json(raw: str) -> dict:
    s = str(raw or "")
    i, j = s.find("{"), s.rfind("}")
    if i < 0 or j <= i:
        raise ValueError("JSON 이 아닌 응답")
    return json.loads(s[i:j + 1])


def normalize(items) -> list[dict]:
    out = []
    for k, it in enumerate(items or []):
        if isinstance(it, str):
            it = {"text": it}
        text = re.sub(r"\s+", " ", str((it or {}).get("text") or "")).strip()
        if not text:
            continue
        w = (it or {}).get("weight")
        try:
            w = max(1, min(3, int(w)))
        except (TypeError, ValueError):
            w = 2 if (it or {}).get("must", True) else 1
        out.append({"id": f"r{len(out) + 1}", "text": text[:300], "must": bool((it or {}).get("must", True)), "weight": w})
        if len(out) >= MAX_ITEMS:
            break
    return out


def parse_draft(raw: str) -> dict:
    d = _json(raw)
    if d.get("skip"):
        return {"skip": True, "reason": str(d.get("reason") or "")[:200], "items": []}
    items = normalize(d.get("items"))
    if not items:
        return {"skip": True, "reason": "기준을 만들지 못했습니다", "items": []}
    try:
        calls = max(0, int(d.get("calls")))
    except (TypeError, ValueError):
        calls = None
    return {"skip": False, "items": items, "calls": calls}


def from_text(text: str) -> list[dict]:
    items = []
    for ln in str(text or "").splitlines():
        ln = re.sub(r"^[\s\-*•\d.)]+", "", ln).strip()
        if not ln:
            continue
        must = True
        m = re.match(r"^(필수|가점|선택)\s*[:：]\s*(.+)$", ln)
        if m:
            must, ln = m.group(1) == "필수", m.group(2).strip()
        items.append({"text": ln, "must": must})
    return normalize(items)


def as_lines(items: list[dict]) -> str:
    return "\n".join(f"{it['id']} ({'필수' if it['must'] else '가점'}, 가중 {it['weight']}) {it['text']}" for it in items)


def prompt_block(items: list[dict]) -> str:
    return ("\n[완료 기준 — 사용자가 확인함. 끝나면 이 기준으로 따로 채점한다]\n" + as_lines(items)
            + "\n최종 답변 끝에 기준마다 어떻게 맞췄는지(결과 파일·위치·근거)를 한 줄씩 적어라. 못 맞춘 것은 못 맞췄다고 적어라.\n")


def score(items: list[dict], results: list[dict]) -> dict:
    by = {str(r.get("id")): r for r in results or [] if isinstance(r, dict)}
    rows, got, tot, must_fail = [], 0, 0, 0
    for it in items:
        r = by.get(it["id"]) or {}
        met = bool(r.get("met"))
        rows.append({**it, "met": met, "why": str(r.get("why") or ("채점 결과 없음" if not r else ""))[:300]})
        tot += it["weight"]
        got += it["weight"] if met else 0
        if it["must"] and not met:
            must_fail += 1
    pct = round(got / tot * 100) if tot else 0
    return {"rows": rows, "score": pct, "must_failed": must_fail,
            "passed": must_fail == 0 and pct >= PASS_SCORE, "pass_score": PASS_SCORE}


TEXT_EXT = {".md", ".txt", ".csv", ".json", ".html", ".tsv"}


def evidence(workspace: str | Path, t0: float, limit_files: int = 6, per_file: int = 2500) -> str:
    base = Path(workspace)
    rows, texts = [], []
    try:
        changed = sorted((f for f in base.rglob("*") if f.is_file() and f.stat().st_mtime > t0
                          and not any(p.startswith(".") for p in f.relative_to(base).parts)
                          and f.name not in ("AGENTS.md", "CLAUDE.md", "GEMINI.md", "_질문.json")),
                         key=lambda f: -f.stat().st_mtime)
    except Exception:
        changed = []
    for f in changed[:20]:
        rows.append(f"- {f.relative_to(base).as_posix()} ({f.stat().st_size:,}B)")
    for f in [f for f in changed if f.suffix.lower() in TEXT_EXT][:limit_files]:
        try:
            body = f.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        texts.append(f"### {f.relative_to(base).as_posix()}\n{body[:per_file]}")
    return ("\n".join(rows) or "(바뀐 파일 없음)") + ("\n\n" + "\n\n".join(texts) if texts else "")

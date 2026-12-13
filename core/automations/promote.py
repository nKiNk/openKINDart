from __future__ import annotations

import json
import re

PROMPT = """아래는 공시 실무 조사에서 한 번 쓰려고 만든 파이썬 스크립트다.
이걸 **사람이 버튼만 눌러 반복 실행할 수 있는 프로그램**으로 다듬어라.

[반드시 지킬 것]
1. 박혀 있는 값(회사명·기간·코드 등)은 **환경변수 인자**로 뺀다.
   `os.environ.get("KINDART_PARAM_<대문자이름>", "<기본값>")` 형태로 읽는다.
2. {auth}
3. 실패하면 조용히 끝내지 말고 사유를 stderr 로 남기고 0 이 아닌 코드로 종료한다.
4. 결과 파일은 **현재 폴더(cwd)** 에 쓴다. 절대경로를 쓰지 않는다.
5. 진행 상황을 stdout 으로 한국어 한 줄씩 남긴다.
6. 표준 라이브러리만으로 되면 그렇게 하라. 가상환경을 만들거나 pip 설치를 하는
   코드를 넣지 마라 — 이 프로그램은 있는 환경에서 그대로 돈다.
7. LLM 호출을 넣지 마라 — 이 프로그램은 모델 없이 돈다.
8. **날짜 인자는 코드에서 계산하지 마라.** 이 프로그램은 주기로 돌기 때문에
   기준일이 매번 달라진다. 기간 인자의 기본값에는 상대 토큰을 적어라 —
   실행하는 순간 실제 YYYYMMDD 로 바뀌어 들어온다. 코드는 받은 값을 그대로 쓴다.
   쓸 수 있는 토큰: {tokens}
   예) 최근 1주 조회 → 시작일 기본값 "-7d", 종료일 기본값 "today"

[원본 스크립트: {script_name}]
```python
{code}
```

[이 작업이 하던 일]
{purpose}

[사용자가 요청한 조건]
{note}

[보완이 필요하다고 본 점]
{missing}

[출력 형식 — 정확히 이 두 덩이만, 다른 말 없이]
먼저 JSON 한 덩이(코드는 넣지 마라):
```json
{{"name": "자동 작업 이름 — 한국어 명사형 짧게",
  "summary": "무엇을 하는 프로그램인지 한 줄",
  "params": [{{"key": "대문자_이름", "label": "화면에 보일 이름", "default": "기본값",
               "help": "무엇을 넣는지 한 줄"}}],
  "notes": "사용자가 알아야 할 제약 한 줄(없으면 빈 문자열)"}}
```
이어서 완성된 코드 한 덩이:
```python
# 여기에 전체 코드
```"""


def build_prompt(script_name: str, code: str, purpose: str, missing: str,
                 note: str = "") -> str:
    from core.automations.dates import TOKEN_HELP
    from core.agent_policy import AUTOMATION_AUTH_POLICY
    return PROMPT.format(script_name=script_name or "(이름 없음)",
                         code=(code or "")[:20_000],
                         purpose=(purpose or "")[:1000],
                         missing=(missing or "(딱히 없음 — 인자만 빼면 됨)")[:800],
                         note=(note or "(특별한 요청 없음 — 알아서 판단하라)")[:2000],
                         tokens=TOKEN_HELP, auth=AUTOMATION_AUTH_POLICY)


_PY_FENCE = re.compile(r"```(?:python|py)\s*\n(.*?)```", re.S | re.I)
_JSON_FENCE = re.compile(r"```json\s*\n(.*?)```", re.S | re.I)


def _first_json(text: str) -> dict:
    m = _JSON_FENCE.search(text)
    cands = [m.group(1)] if m else []
    i, j = text.find("{"), text.find("}\n")
    if i >= 0:
        cands.append(text[i:text.rfind("}") + 1])
    for c in cands:
        try:
            d = json.loads(c)
            if isinstance(d, dict):
                return d
        except Exception:
            continue
    return {}


def parse(text: str) -> dict | None:
    s = text or ""
    codes = _PY_FENCE.findall(s)
    code = ""
    if codes:
        code = codes[-1].strip()
    meta = _first_json(s)
    if not code:
        code = str(meta.get("code") or "").strip()
    if not code:
        return None
    d = {"name": str(meta.get("name") or "").strip(),
         "summary": str(meta.get("summary") or "").strip(),
         "notes": str(meta.get("notes") or "").strip(),
         "params": meta.get("params") if isinstance(meta.get("params"), list) else [],
         "code": code}
    if not d["name"]:
        d["name"] = "이름 없는 자동 작업"
    d["problems"] = check_code(code, d["params"])
    return d


REVISE_PROMPT = """아래는 지금 돌고 있는 자동 작업의 코드다. 요청대로 고쳐라.

[요청]
{note}

[반드시 유지할 것 — 처음 만들 때와 같은 규약]
1. 인자는 `os.environ.get("KINDART_PARAM_<대문자이름>", "<기본값>")` 로 읽는다.
   기존 인자 이름을 이유 없이 바꾸지 마라(바꾸면 저장된 기본값이 무용지물이 된다).
2. {auth}
3. 실패하면 사유를 stderr 로 남기고 0 이 아닌 코드로 종료한다.
4. **최종 결과 파일**은 현재 폴더(cwd)에 쓴다. 중간 캐시·원문처럼 결과가 아닌
   파일은 `.cache/` 처럼 점으로 시작하는 폴더에 넣어라 — 그래야 산출물 목록이
   깨끗하다.
5. 진행 상황을 stdout 으로 한국어 한 줄씩.
6. pip 설치·가상환경 생성·LLM 호출을 넣지 마라.
7. 날짜는 코드에서 계산하지 말고 인자로 받는다(값은 실행 시점에 채워진다).
   쓸 수 있는 토큰: {tokens}

[지금 인자]
{params}

[지금 코드]
```python
{code}
```

[출력 형식 — 설명 JSON 한 덩이 + 고칠 조각(edit 블록)만. 코드 전체를 다시 쓰지 마라]
```json
{{"summary": "무엇을 바꿨는지 한 줄",
  "params": [{{"key": "대문자_이름", "label": "화면 이름", "default": "기본값",
               "help": "설명"}}],
  "notes": "알아야 할 점(없으면 빈 문자열)"}}
```
```edit
<<<<<<< OLD
지금 코드에 글자 그대로(들여쓰기·줄바꿈 포함) 딱 한 번 있는 구간
=======
그 구간을 대신할 새 코드
>>>>>>> NEW
```
- 조각은 필요한 만큼 여러 개. OLD 는 짧게, 그러나 코드 안에서 유일하게.
- 새 코드를 끼우려면 그 자리 바로 앞 구간을 OLD 로 잡고 NEW 에 "그 구간 + 새 코드"를 적는다.
- 지우려면 NEW 를 비운다.
- 바꿀 게 없으면 edit 블록 없이 JSON 만 낸다."""

_EDIT_RE = re.compile(r"```edit[^\n]*\n<{7} OLD\n(?P<old>.*?)\n={7}\n(?P<new>.*?)\n?>{7} NEW[ \t]*\n```", re.S)


def check_code(code: str, params: list | None = None) -> list[str]:
    problems = []
    low = (code or "").lower()
    if "openai" in low or "anthropic" in low:
        problems.append("LLM 호출이 들어 있습니다")
    if "pip install" in low or "venv" in low:
        problems.append("환경을 새로 만드는 코드가 있습니다")
    for p in params or []:
        key = str((p or {}).get("key") or "")
        if key and f"KINDART_PARAM_{key.upper()}" not in (code or ""):
            problems.append(f"인자 {key} 를 코드가 읽지 않습니다")
    return problems


def parse_edits(text: str) -> dict | None:
    s = (text or "").replace("\r\n", "\n")
    edits = [{"old": m.group("old"), "new": m.group("new")} for m in _EDIT_RE.finditer(s)]
    meta = _first_json(s)
    code = ""
    if not edits:
        codes = _PY_FENCE.findall(s)
        code = codes[-1].strip() if codes else str(meta.get("code") or "").strip()
    if not edits and not code and not meta:
        return None
    return {"summary": str(meta.get("summary") or "").strip(),
            "notes": str(meta.get("notes") or "").strip(),
            "params": meta.get("params") if isinstance(meta.get("params"), list) else [],
            "edits": edits, "code": code}


def apply_edits(code: str, edits: list[dict]) -> str:
    cur = (code or "").replace("\r\n", "\n")
    for i, e in enumerate(edits, 1):
        old, new = str(e.get("old") or ""), str(e.get("new") or "")
        if not old.strip():
            raise ValueError(f"{i}번째 조각의 OLD 가 비어 있습니다")
        n = cur.count(old)
        if n == 0:
            loose = _loose_find(cur, old)
            if loose is None:
                raise ValueError(f"{i}번째 조각의 OLD 가 지금 코드에 없습니다: {old.strip()[:80]!r}")
            a, b = loose
            cur = cur[:a] + new + cur[b:]
            continue
        if n > 1:
            raise ValueError(f"{i}번째 조각의 OLD 가 코드에 {n}번 있어 자리를 정할 수 없습니다: {old.strip()[:80]!r}")
        cur = cur.replace(old, new, 1)
    return cur


def _loose_find(code: str, old: str):
    want = [ln.rstrip() for ln in old.split("\n")]
    lines = code.split("\n")
    hits = [i for i in range(len(lines) - len(want) + 1)
            if [ln.rstrip() for ln in lines[i:i + len(want)]] == want]
    if len(hits) != 1:
        return None
    i = hits[0]
    start = sum(len(ln) + 1 for ln in lines[:i])
    end = start + sum(len(ln) + 1 for ln in lines[i:i + len(want)]) - 1
    return start, end


REVISE_CODE_CAP = 80_000


def build_revise_prompt(code: str, params: list, note: str) -> str:
    import json as _j
    from core.automations.dates import TOKEN_HELP
    from core.agent_policy import AUTOMATION_AUTH_POLICY
    code = code or ""
    if len(code) > REVISE_CODE_CAP:
        raise ValueError(f"코드가 {len(code):,}자라 한 번에 고칠 수 없습니다(상한 {REVISE_CODE_CAP:,}자). "
                         "단계 파일을 나누거나 고칠 파일을 지정하세요.")
    return REVISE_PROMPT.format(
        note=(note or "").strip()[:2000] or "(요청이 비었다 — 아무것도 바꾸지 마라)",
        params=_j.dumps(params or [], ensure_ascii=False),
        code=code, tokens=TOKEN_HELP, auth=AUTOMATION_AUTH_POLICY)


def meaning_prompt(draft, guidance):
    from core.agent_policy import AUTOMATION_MEANING_POLICY
    from core.automations.analysis import missing
    return AUTOMATION_MEANING_POLICY + json.dumps({
        'purpose': draft.get('summary', ''), 'guidance': guidance, 'editing': bool(draft.get('editing')), 'request': draft.get('analysis_request', ''),
        'params': missing(draft), 'pipeline': draft['pipeline'], 'files': draft['files'],
    }, ensure_ascii=False)

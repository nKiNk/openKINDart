from __future__ import annotations

from core import planning

import json
import re
import sys
import threading
import time
from pathlib import Path

_PLANS: dict[str, dict] = {}
_LOCK = threading.Lock()


def knowledge_for(question: str) -> str:
    from core import ontology
    return ontology.render(question)


def automations_text() -> str:
    try:
        from core.automations import store as au
        items = au.list_all()
    except Exception:
        return ""
    if not items:
        return ""
    lines = ["[등록된 자동 작업 — 맞는 것이 있으면 run_automation(name, params)으로 먼저 돌린다(LLM 없이 프로그램이 수집한다)]"]
    for m in items[:20]:
        ps = [f"{p.get('key')}={(m.get('defaults') or {}).get(p.get('key'), '')}" for p in (m.get("params") or [])
              if not p.get("secret") and p.get("mode", "exposed") == "exposed"]
        lines.append(f"- {m.get('name')}: {str(m.get('summary') or '')[:90]} (인자 {', '.join(ps) or '없음'})")
    return "\n".join(lines)


def _shape(schema: dict) -> str:
    kind = schema.get('type', 'any')
    if kind == 'object' and schema.get('properties'):
        required = schema.get('required', [])
        body = ','.join(k + ('*' if k in required else '') + ':' + _shape(v)
                        for k, v in schema['properties'].items())
        return '{' + body + '}'
    if kind == 'array':
        return '[' + _shape(schema.get('items', {})) + ']' + (
            f"({schema.get('minItems', 0)}..{schema['maxItems']})" if 'maxItems' in schema else '')
    if schema.get('enum'):
        return '|'.join(json.dumps(v, ensure_ascii=False) for v in schema['enum'])
    bounds = [f'{k}={schema[k]}' for k in ('pattern', 'minimum', 'maximum', 'minLength', 'maxLength') if k in schema]
    return str(kind) + ('(' + ','.join(bounds) + ')' if bounds else '')


def _tool_lines() -> str:
    from core.tool_catalog import TOOLS_SCHEMA, OPEN_TOOLS, parameters
    out = []
    for t in TOOLS_SCHEMA:
        if t["name"] not in OPEN_TOOLS or t["name"] in ("consult_expert", "submit_plan", "run_steps"):
            continue
        schema = parameters(t)
        out.append(f"- {t['name']}{_shape(schema)} [* 필수, 나열된 인자만]: {t['description'][:140]}")
    return "\n".join(out)


PLAN_PROMPT = """너는 한국 공시·재무 자료 조사의 전문가다. 아래 지도(자료 구조·조회 방식·재무 전문성)를 바탕으로, 실행 담당 LLM 이
**탐색 없이 바로** 따라 할 계획을 짠다. 조사는 직접 하지 않는다.

[지도]
{maps}

[이 PC 의 데이터 카탈로그]
{catalog}

[쓸 수 있는 도구]
{tools}

[질문]
{question}

기존 CSV 경로가 주어지고 요청과 같은 기간·항목이면 첫 단계는 로컬에서 해당 CSV의 범위와 누락을 확인한다. 이후 필요한 건만 조건부로 수집한다. anchors_csv에는 실제 CSV 경로 문자열 하나만 쓰며 여러 행이나 객체를 넘기지 않는다.
원칙: 원격 조회는 가장 적게, 이미 있는 자료는 다시 받지 않는다, 질문이 요구한 범위만, 자료가 없는 부분은 없다고 쓴다.
대상 범위·완전성·공식 근거·기준일과 검증 가능성을 먼저 비교하고 같은 품질이면 원격 요청 수로 고른다. 요청 수는 도구 호출 수가 아니라 대상 수 × 대상 하나의 요청 수다(지도의 도구별 요청 수를 쓴다).
같은 답을 내는 경로가 여럿이면 요청이 가장 적은 것을 고르고 '예상_원격'에 그 경로의 요청 수를 적는다.
한 실행의 작업 한계는 원격 요청 {limit}건이다. 고른 경로가 이를 넘으면 같은 범위를 더 적은 요청으로 받는 경로를 먼저 찾는다
(대상마다 기준일이 있으면 그 주변만, 유형으로 좁히기, 사건 목록부터 받기). 질문이 요구한 범위를 스스로 줄이지 않는다: 표본·기간 축소는
경로가 아니라 사용자가 고를 대안이다. 더 적은 경로가 없으면 전체 범위의 요청 수를 '예상_원격'에 그대로 적고, '한계_확인'에 사용자에게
물을 말(예상 요청 수, 대안: 그대로 진행·표본·나눠 받기)을 적는다. 한계 안이면 '한계_확인'은 빈 문자열이다.
도구 인자는 실제 값으로(회사명·기간·보고서명은 지도의 실제 표기로). 모르는 값(접수번호 등)은 앞 단계 결과에서 얻는다고 적는다.
각 단계의 유형은 '도구' 또는 '로컬'이다. 도구 단계는 필수 인자를 모두 적고 형식을 지킨다.
로컬 단계는 목적만 적고 도구·인자는 넣지 않는다. 아직 모르는 인자는 '참조'에 인자명과 앞 단계 결과 설명을 적는다.
앞 단계 결과에서 기계적으로 꺼낼 수 있는 값이면 설명 대신 "$<단계번호>.<경로>"(JSON 결과, 목록은 [*], 예 "$1.results[*].rcpno") 또는 "$<단계번호> ~ <정규식>"(글 결과에서 일치 전부) 꼴로 적는다 — 이렇게 이어진 단계는 모델 차례 없이 한 번에 돈다. 여러 후보 중 고르는 판단이 필요하면 설명으로 적는다.
같은 인자명을 '인자'와 '참조' 양쪽에 적지 않는다. 참조에 넣은 인자는 인자 객체에서 생략한다(빈 배열·빈 문자열도 넣지 않는다).

**짧게 쓴다**(계획이 길면 그만큼 기다린다): 판단 2줄, 단계마다 목적·확인 각 30자 안팎, 함정 3개 이내, 답변 구성 5개 이내.
JSON 하나만 출력(다른 말 없이):
{{"유형": "질문 유형 한 줄",
  "판단": "자료가 어디에 있고 왜 이 경로인지 2~3줄",
  "단계": [{{"유형": "도구", "도구": "도구 이름", "인자": {{}}, "참조": {{}}, "목적": "한 줄", "확인": "결과에서 확인할 것"}}],
  "로컬": "받은 뒤 로컬에서 할 처리(SQL·계산). 없으면 \\"\\"",
  "함정": ["이 질문에서 틀리기 쉬운 점"],
  "답변": ["답변 구성 순서"],
  "예상_원격": 0,
  "한계_확인": ""}}"""

CONSULT_PROMPT = """너는 한국 공시·재무 자료 조사의 전문가다. 실행 담당 LLM 이 작업 중 막혀 묻는다. 아래 지도를 바탕으로
**다음에 할 일 하나**를 구체적으로(도구 이름과 실제 인자, 또는 판단) 짧게 답한다. 지도에 없는 사실은 지어내지 말고
'확인 필요'라고 한다.

[지도]
{maps}

[원래 질문]
{question}

[현재 계획]
{plan}

[물음]
{ask}"""


def _engine():
    from core.config import Settings
    from core import settings_store as ss
    from server.adapters.agent import api_runner as ar
    from server.adapters.agent.engines import resolve_model
    st = Settings.load()
    key = ss.load_secrets().get(f"{st.engine}_api_key") or ""
    if ar.needs_key(st.engine) and not key:
        return None
    return st.engine, key, resolve_model(st.engine, st.model)


def _parse(raw: str) -> dict | None:
    s = (raw or "").strip()
    i, j = s.find("{"), s.rfind("}")
    if i < 0 or j <= i:
        return None
    try:
        d = json.loads(s[i:j + 1])
    except Exception:
        return None
    return d if isinstance(d, dict) and isinstance(d.get("단계"), list) else None


OVER_LIMIT_NOTE = ('\n[경로 교정 — 한 번만]\n이 계획의 예상 원격 요청은 약 {est}건으로 한 실행의 작업 한계 {limit}건을 넘는다. '
                   '같은 범위를 더 적은 요청으로 받는 경로로 다시 짜라(대상마다 기준일이 있으면 그 주변만 받는 묶음, 유형으로 좁히기, '
                   '사건 목록부터 받기). 범위를 줄이지는 마라. 더 적은 경로가 정말 없을 때만 계획을 유지하고 "한계_확인"에 사용자에게 '
                   '물을 말(예상 요청 수, 대안: 그대로 진행·표본·나눠 받기)을 적어라. '
                   '수정된 전체 계획 JSON만 반환한다.\n')


def plan(question: str, tid: str = "", catalog: str = "", ask=None) -> dict | None:
    from server.adapters.agent import api_runner as ar
    from core import execution
    t0 = time.monotonic()
    gate_started = time.perf_counter()
    def record(status, attempt=0, errors=()):
        nonlocal gate_started
        verdict = {'accepted': 'passed', 'rejected': 'rejected', 'standard_plan': 'skipped',
                   'unavailable': 'skipped'}.get(status, 'error')
        if status == 'accepted' and attempt > 1:
            verdict = 'corrected'
        execution.record_gate('expert_plan', verdict, gate_started, corrected=int(verdict == 'corrected'), attempt=attempt)
        gate_started = time.perf_counter()
        execution.record(json.dumps({'stage': 'expert_plan', 'status': status, 'attempt': attempt,
                         'seconds': round(time.monotonic() - t0, 3), 'errors': list(errors)},
                         ensure_ascii=False), 'expert')
    standard = planning.standard_plan(question)
    with _LOCK:
        _PLANS.pop(tid, None)
        if standard:
            _PLANS[tid] = standard
    if standard:
        if execution.review() and execution.review().candidates:
            standard["판단"] += " 기존 표의 등록일만으로 정정 여부를 알 수 없어 거래소 목록과 대조한다."
        record("standard_plan")
        return standard
    eng = _engine()
    if not eng:
        record('unavailable')
        return None
    ask = ask or ar.ask_once
    from core.dart import budget
    prompt = PLAN_PROMPT.format(maps=knowledge_for(question), limit=f"{budget.RUN_LIMIT:,}",
        catalog=((catalog or "(없음)") + "\n" + automations_text()).strip(), tools=_tool_lines(), question=question + planning.brief(question))
    for attempt in (1, 2):
        if execution.cancelled():
            record('cancelled', attempt)
            return None
        remaining = planning.PLAN_TIMEOUT - (time.monotonic() - t0)
        if remaining <= 0:
            record('deadline', attempt)
            return None
        try:
            raw = ask(eng[0], eng[1], eng[2], prompt, timeout=remaining, tid=f"expert-plan:{tid}")
        except Exception as exc:
            record('call_failed', attempt, [type(exc).__name__])
            return None
        if execution.cancelled():
            record('cancelled', attempt)
            return None
        if time.monotonic() - t0 >= planning.PLAN_TIMEOUT:
            record('deadline', attempt)
            return None
        p = _parse(raw)
        errors = validate(p) + planning.scope_errors(question, p) if p else ['JSON 객체와 단계 배열이 필요합니다']
        review = execution.review()
        if not errors and review:
            from core.tool_catalog import COLLECTION_TOOLS
            collecting = budget.plan_estimate(p) or any(
                str(step.get("도구", "")).removeprefix("mcp__kindart__") in COLLECTION_TOOLS
                for step in p["단계"] if isinstance(step, dict))
            error = review.error(str(p.get("판단", "")), collecting)
            if error:
                errors.append(error.replace("reuse에", "판단에"))
        if not errors:
            est = budget.plan_estimate(p)
            if est > budget.RUN_LIMIT and not budget.confirmed(str(tid)):
                if attempt == 1:
                    record('rejected', attempt, ['over_limit'])
                    prompt += OVER_LIMIT_NOTE.format(est=f"{est:,}", limit=f"{budget.RUN_LIMIT:,}") + json.dumps(p, ensure_ascii=False)
                    continue
                p['_over_limit'] = est
            p['_seconds'] = round(time.monotonic() - t0, 1)
            p['_question'] = question
            p['_attempts'] = attempt
            with _LOCK:
                _PLANS[tid] = p
            record('accepted', attempt)
            return p
        record('rejected', attempt, errors)
        if attempt == 1 and p:
            prompt += ('\n[형식 교정 — 한 번만]\n조회 범위·목적·확정값을 보존하고 실제 명세에 맞춰 고쳐라. '
                       '인자와 참조가 중복되면 앞 단계에서 얻을 값은 참조에만 남긴다. '
                       '조사는 실행하지 않는다. 수정된 전체 계획 JSON만 반환한다.\n'
                       + json.dumps(p, ensure_ascii=False) + '\n오류:\n' + '\n'.join(errors))
        else:
            break
    record('standard_plan')
    return None


def validate(p: dict) -> list[str]:
    from jsonschema import Draft202012Validator
    from core.tool_catalog import OPEN_TOOLS, TOOLS_SCHEMA, parameters
    tools = {t['name']: t for t in TOOLS_SCHEMA if t['name'] in OPEN_TOOLS}
    bad = []
    steps = p.get('단계')
    if not isinstance(steps, list) or not steps:
        bad.append("단계가 없다")
        steps = []
    for k, s in enumerate(steps, 1):
        if not isinstance(s, dict):
            bad.append(f'{k}단계 형식 오류')
            continue
        if s.get('유형') == '로컬':
            if not str(s.get('목적') or '').strip() or s.get('도구') or s.get('인자') or s.get('참조'):
                bad.append(f'{k}단계 로컬 처리에는 목적만 명시하세요')
            continue
        if s.get('유형') != '도구':
            bad.append(f'{k}단계 유형은 도구 또는 로컬이어야 합니다')
            continue
        tool = str(s.get("도구") or "").replace("mcp__kindart__", "").strip()
        if tool in {"submit_plan", "run_steps"}:
            bad.append(f"{k}단계에는 실행할 개별 업무 도구를 지정하세요.")
            continue
        if tool not in tools:
            bad.append(f"{k}단계 없는 도구 {tool}")
            continue
        args, refs = s.get('인자', {}), s.get('참조', {})
        if not isinstance(args, dict) or not isinstance(refs, dict):
            bad.append(f"{k}단계 인자가 객체가 아님")
            continue
        for key in ("bgn", "end"):
            if key in args and tool in {"krx_listings", "dart_list_disclosures"}:
                from datetime import datetime
                try:
                    value = str(args[key])
                    if len(value) != 8:
                        raise ValueError
                    datetime.strptime(value, "%Y%m%d")
                except ValueError:
                    bad.append(f"{k}단계 {key} 날짜는 YYYYMMDD 형식으로 지정하세요.")
        if args.get("bgn") and args.get("end") and str(args["bgn"]) > str(args["end"]):
            bad.append(f"{k}단계 시작일이 종료일보다 늦습니다.")
        schema = parameters(tools[tool])
        props = schema.get('properties', {})
        if refs and k == 1:
            bad.append(f'{k}단계에는 앞 단계가 없어 참조를 사용할 수 없습니다')
        for key, value in refs.items():
            if key not in props:
                bad.append(f'{k}단계 참조의 허용 인자명: {", ".join(props)}')
            elif key in args:
                bad.append(f'{k}단계 {key}: 인자와 참조가 중복됩니다. 앞 단계 결과라면 참조에만 남기고 인자 객체의 빈 값·예시는 제거하세요')
            elif not isinstance(value, str) or not value.strip():
                bad.append(f'{k}단계 {key}: 참조에는 앞 단계 결과를 설명하는 문자열이 필요합니다')
            elif value.strip().startswith('$'):
                from server.adapters.agent.api_runner import _ref_of
                ref = _ref_of(value)
                if not ref or not ref[0].isdigit() or not 1 <= int(ref[0]) < k:
                    bad.append(f'{k}단계 {key}: 기계 참조는 "$<앞 단계 번호>.<경로>" 또는 "$<번호> ~ <정규식>" 꼴이어야 합니다')
        schema = {**schema, 'required': [key for key in schema.get('required', []) if key not in refs]}
        schema.setdefault('additionalProperties', False)
        groups = tools[tool].get('required_any') or []
        if groups and not any(all(key in args or key in refs for key in g) for g in groups):
            bad.append(f"{k}단계 필수: " + " 또는 ".join("+".join(g) for g in groups))
        for e in Draft202012Validator(schema).iter_errors(args):
            path = '.'.join(map(str, e.absolute_path)) or '인자'
            if e.validator == 'required':
                detail = '필수: ' + ', '.join(x for x in e.validator_value if x not in e.instance)
            elif e.validator == 'additionalProperties':
                detail = '허용 인자: ' + ', '.join(e.schema.get('properties', {}))
            else:
                detail = f'{e.validator} 조건 불일치'
            bad.append(f'{k}단계 {tool}.{path}: {detail}')
    if not str(p.get("판단") or "").strip():
        bad.append("판단이 없다")
    if steps and not any(isinstance(s, dict) and s.get("유형") == "도구" for s in steps):
        bad.append("로컬 처리 전 사용할 자료를 조회할 도구가 필요합니다.")
    return bad


def plan_of(tid: str) -> dict | None:
    with _LOCK:
        return _PLANS.get(tid)


def preload_for(tid: str) -> list[str]:
    from core.tool_catalog import OPEN_TOOLS
    p = plan_of(tid)
    if not p:
        return []
    names = [str(s.get("도구") or "").replace("mcp__kindart__", "") for s in p.get("단계") or [] if isinstance(s, dict)]
    return [n for n in dict.fromkeys(names + ["consult_expert", "evidence_export"]) if n in OPEN_TOOLS]


def graph_prefix(p: dict) -> list[dict]:
    from server.adapters.agent.api_runner import _ref_of
    from core.tool_catalog import GRAPH_ALLOW, GRAPH_CAP
    out = []
    for k, s in enumerate(p.get("단계") or [], 1):
        if not isinstance(s, dict) or s.get("유형") != "도구":
            break
        tool = str(s.get("도구") or "").removeprefix("mcp__kindart__")
        if tool not in GRAPH_ALLOW or len(out) >= GRAPH_CAP:
            break
        refs = s.get("참조") or {}
        if not isinstance(refs, dict) or any(not _ref_of(v) for v in refs.values()):
            break
        args = {**(s.get("인자") or {}), **refs}
        out.append({"id": str(k), "tool": str(s.get("도구") or "").replace("mcp__kindart__", ""), "args": args})
    return out


def execute_prefix(plan, workspace, tid, engine, env=None):
    """Run only bounded lookups with concrete arguments, never arbitrary local actions."""
    from core import execution, settings_store
    from server.adapters.agent.api_runner import _run_steps
    from core.fsatomic import write_text
    from server.plan_gate import plan_file
    steps = []
    for step in graph_prefix(plan):
        if step["tool"] not in {"krx_listings", "dart_search_corp", "dart_list_disclosures"}:
            break
        args = step["args"]
        if any(c in json.dumps(args, ensure_ascii=False) for c in ("$", "<", ">", "…")):
            break
        if step["tool"] != "dart_search_corp":
            from datetime import datetime
            try:
                dates = [datetime.strptime(args[k], "%Y%m%d") for k in ("bgn", "end")]
            except (KeyError, TypeError, ValueError):
                break
            if not 0 <= (dates[1] - dates[0]).days <= 366:
                break
        if step["tool"] == "dart_list_disclosures" and (
            not re.fullmatch(r"[0-9]{8}", str(args.get("corp_code", "")))
            or any(key in args for key in ("anchors", "corp_codes", "anchors_csv"))
        ):
            break
        steps.append(step)
    if not steps or execution.cancelled() or plan.get("_over_limit"):
        return ""
    try:
        if env is None:
            env = settings_store.agent_env(engine)
        result = _run_steps(workspace, {"steps": steps}, env, tid)
        checkpoint = plan_file(workspace, tid).with_suffix(".steps.json")
        write_text(checkpoint, result.content)
        execution.record(f"계획 선실행 {len(steps)}단계 · {checkpoint.name}", "expert")
        return (f"\n[1~{len(steps)}단계 실행 결과 — 성공 단계는 재조회하지 말고 실패 단계만 보완한다. "
                f"전체 결과 .agent-results/{checkpoint.name}]\n" + result.content[:6000] + "\n")
    except Exception as error:
        execution.record(f"계획 선실행 중단 {type(error).__name__}", "expert")
        return ""


def render(p: dict, executed=False) -> str:
    lines = ["[전문가 계획 — 이미 승인됨. submit_plan 없이 바로 이 순서로 시작한다]",
             f"유형: {p.get('유형', '')}", f"판단: {p.get('판단', '')}", "단계:"]
    if p.get("_over_limit"):
        lines[0] = ("[전문가 계획 — 사용자 확인 필요] 이 계획의 예상 원격 요청은 약 "
                    f"{int(p['_over_limit']):,}건으로 한 실행의 작업 한계를 넘는다. OpenDART 조회는 사용자가 확인하기 전까지 막혀 있다. "
                    "원격 조회 없이 할 수 있는 준비(대상 목록·로컬 자료)만 하고, 사용자에게 예상 요청 수·걸리는 시간·대안을 알려 "
                    "확인을 구하며 답을 끝낸다. 기다리려고 sleep 하지 않는다."
                    + (f" 물을 말: {p.get('한계_확인')}" if str(p.get("한계_확인") or "").strip() else ""))
    for k, s in enumerate(p.get("단계") or [], 1):
        if isinstance(s, dict):
            if s.get('유형') == '로컬':
                lines.append(f"  {k}. 로컬 처리: {s.get('목적')}")
                continue
            lines.append(f"  {k}. {s.get('도구')}({json.dumps(s.get('인자') or {}, ensure_ascii=False)}) — "
                         f"{s.get('목적', '')} / 확인: {s.get('확인', '')}")
            if s.get('참조'):
                lines.append('     앞 단계 결과로 채울 인자: ' + json.dumps(s['참조'], ensure_ascii=False))
    g = graph_prefix(p)
    if not executed and len(g) >= 2:
        lines.append(f"그래프 실행: 1~{len(g)}단계는 run_steps 한 번으로 돈다(독립 단계는 병렬, 참조는 하네스가 채운다): "
                     + json.dumps({"steps": g}, ensure_ascii=False))
    if p.get("로컬"):
        lines.append(f"로컬 처리: {p['로컬']}")
    if p.get("함정"):
        lines.append("함정: " + " / ".join(map(str, p["함정"])))
    if p.get("답변"):
        lines.append("답변 구성: " + " → ".join(map(str, p["답변"])))
    try:
        from core import ontology
        musts = ontology.answer_musts(p.get("_question", ""))
        if musts:
            lines.append(musts)
    except Exception:
        pass
    lines.append("상의 규칙: 결과가 예상과 다르면(빈 결과·오류·형식 불일치·계획에 없는 조회가 필요) 혼자 탐색하지 말고 "
                 "consult_expert 에 상황(도구·인자·결과 요지)을 물어 다음 수를 받는다. 작업지침·카탈로그·도구 명세·스킬 파일을 "
                 "다시 읽지 않는다. 독립인 단계는 한 차례에 같이 부른다.")
    return "\n".join(lines)


def consult(ask_text: str, tid: str = "", ask=None) -> str:
    from server.adapters.agent import api_runner as ar
    eng = _engine()
    if not eng:
        return "전문가를 부를 수 없다(엔진 키 없음). 계획과 지도 없이 진행한다."
    ask = ask or ar.ask_once
    p = plan_of(tid) or {}
    return ask(eng[0], eng[1], eng[2], CONSULT_PROMPT.format(
        maps=knowledge_for(p.get("_question", "") + " " + str(ask_text)), question=p.get("_question", ""),
        plan=render(p) if p else "(없음)",
        ask=str(ask_text)[:4000]), timeout=120, tid=f"expert-consult:{tid}") or "답을 받지 못했다. 계획대로 진행한다."

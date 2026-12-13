from __future__ import annotations

from core import tool_catalog
import json

import re
from pathlib import Path
import threading
import time

_LOCK = threading.Lock()
_APPROVED: set[str] = set()
_ATTEMPTS: dict[str, int] = {}
_QUESTION: dict[str, str] = {}
_SETTINGS: dict[str, object] = {}
_LIGHT: set[str] = set()
LIGHT_MAX_REMOTE = 20

MAX_ROUNDS = 3

FIELDS = ("reuse", "tools", "collect", "routes", "outputs")
FIELD_KO = {"reuse": "재사용할 카탈로그 자산", "tools": "쓸 tools/ 도구",
            "collect": "신규 수집 범위와 규모", "routes": "조회 경로 비교(예상 원격 조회 수)",
            "outputs": "예상 산출물"}
_CALLS_RE = re.compile(r"\d[\d,]*(?:\s*[~∼-]\s*\d[\d,]*)?\s*(?:회|번|calls?)")

_NONE_RE = re.compile(r"^(없음|없다|불필요|해당 ?없음|none|n/a)(?:$|[. :：—–(\-])|^-$", re.I)


def key_of(tid: str, workspace) -> str:
    return str(tid or "").strip() or str(workspace)


def reset(key: str, question: str = "", settings=None, light: bool = False) -> None:
    with _LOCK:
        _APPROVED.discard(key)
        (_LIGHT.add if light else _LIGHT.discard)(key)
        _ATTEMPTS.pop(key, None)
        _QUESTION[key] = str(question)
        if settings is not None:
            _SETTINGS[key] = settings
        else:
            _SETTINGS.pop(key, None)


_FILE_ASK = re.compile(r"파일|엑셀|xlsx|csv|저장|다운로드|첨부|\.md\b|문서로|보고서(?:로|를)\s*(?:작성|만들|정리)", re.I)
_REPORT_OUT = re.compile(r"[\w가-힣·_-]+\.(?:md|docx|pdf|hwpx?)\b", re.I)


def unrequested_files(plan: dict, question: str) -> list[str]:
    if _FILE_ASK.search(question or ""):
        return []
    return sorted(set(_REPORT_OUT.findall(str(plan.get("outputs") or ""))))


_ROUTE_LABEL = re.compile(r"(?:^|(?<=[\s/;.]))\(?([ㄱ-ㅎA-Z])\)?\s")
_ROUTE_PICK = re.compile(r"→\s*\(?([ㄱ-ㅎA-Z])\)?(?=\s|$|선택|채택|[.,)])")


def remote_estimate(routes: str) -> int | None:
    text = str(routes or "")
    marks = list(_ROUTE_LABEL.finditer(text))
    segs = {}
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        segs.setdefault(m.group(1), text[m.end():end])
    picks = _ROUTE_PICK.findall(text) + re.findall(r"\(?([ㄱ-ㅎA-Z])\)?\s*(?:을|를)?\s*(?:선택|채택)\s*[.)]?\s*$", text.strip())
    seg = segs.get(picks[-1]) if picks and picks[-1] in segs else None
    if seg is None:
        chosen = [v for v in segs.values() if re.search(r"채택|선택", v) and not re.search(r"기각", v)]
        seg = chosen[0] if len(chosen) == 1 else None
    if seg is None:
        return None
    seg = re.split(r"→\s*\(?[ㄱ-ㅎA-Z]\)?(?=\s|$|선택|채택|[.,)])", seg)[0]
    def upper(match):
        return int(match.group("upper").replace(",", ""))

    # 합계 표기가 있으면 구성 항목과 중복 합산하지 않는다.
    if re.search(r"[×*]|곱하기|회씩", seg):
        return None
    parts = re.split(r"=|:\s*약", seg.replace("번", "회"))
    estimates = []
    for part in parts:
        matches = list(re.finditer(r"(?:\d[\d,]*\s*[~∼-]\s*)?(?P<upper>\d[\d,]*)\s*(?:회|calls?)", part, re.I))
        if matches:
            estimates.append(sum(upper(m) for m in matches))
    return max(estimates, default=None)


def light(key: str, plan: dict) -> bool:
    with _LOCK:
        if key not in _LIGHT:
            return False
    n = remote_estimate(plan.get("routes", ""))
    if n is None:
        return False
    from core.dart import budget
    from core.planning import CENSUS
    if CENSUS.search(question_of(key)) or re.search(r"전수|전체 시장", str(plan.get("collect", ""))):
        return False
    if plan.get("steps"):
        n = max(n, budget.steps_estimate(plan["steps"]))
    return n <= LIGHT_MAX_REMOTE


def question_of(key: str) -> str:
    with _LOCK:
        return _QUESTION.get(key, "")


def clear(key: str) -> None:
    with _LOCK:
        _APPROVED.discard(key)
        _ATTEMPTS.pop(key, None)
        _LIGHT.discard(key)
        _QUESTION.pop(key, None)
        _SETTINGS.pop(key, None)


def approved(key: str) -> bool:
    with _LOCK:
        return key in _APPROVED


def approve(key: str) -> None:
    with _LOCK:
        _APPROVED.add(key)


def pending(key: str) -> bool:
    with _LOCK:
        return key in _QUESTION and key not in _APPROVED


def attempted(key: str) -> bool:
    with _LOCK:
        return bool(_ATTEMPTS.get(key))


def bump(key: str) -> int:
    with _LOCK:
        _ATTEMPTS[key] = _ATTEMPTS.get(key, 0) + 1
        return _ATTEMPTS[key]


def unbump(key: str) -> None:
    with _LOCK:
        if _ATTEMPTS.get(key, 0) > 0:
            _ATTEMPTS[key] -= 1


_LEAK = re.compile(r'</?(?:reuse|tools|collect|routes|outputs)>|<parameter\s+name="(reuse|tools|collect|routes|outputs)">', re.I)


def repair_args(args: dict) -> dict:
    import json as _j
    out = dict(args or {})
    if isinstance(out.get("plan"), str) and not any(out.get(f) for f in FIELDS):
        raw = out["plan"].strip()
        try:
            d = _j.loads(raw)
            if isinstance(d, dict):
                out.update({f: d.get(f, "") for f in FIELDS})
        except ValueError:
            for f, ko in FIELD_KO.items():
                m = re.search(rf"(?:{f}|{re.escape(ko)})\s*[:：]\s*(.+?)(?=\n\s*(?:{'|'.join(list(FIELDS) + [re.escape(x) for x in FIELD_KO.values()])})\s*[:：]|\Z)", raw, re.S | re.I)
                if m:
                    out[f] = m.group(1).strip()
    blob = "\n".join(str(out.get(f) or "") for f in FIELDS)
    if _LEAK.search(blob):
        pieces = re.split(r'<parameter\s+name="([a-z]+)">', blob, flags=re.I)
        fixed = {}
        first = re.sub(r"</?[a-z]+>", "", pieces[0]).strip()
        if first:
            fixed["reuse"] = first
        for name, body in zip(pieces[1::2], pieces[2::2]):
            if name.lower() in FIELDS:
                fixed[name.lower()] = re.sub(r"</?[a-z]+>", "", body).strip()
        for f in FIELDS:
            if fixed.get(f):
                out[f] = fixed[f]
            elif _LEAK.search(str(out.get(f) or "")):
                out[f] = ""
    return out


def machine_check(plan: dict, question: str = "") -> list[str]:
    from core import execution
    started = time.perf_counter()
    from core.planning import scope_errors
    bad = _machine_check(plan) + scope_errors(question, plan)
    review = execution.review()
    if review:
        collect = str(plan.get("collect") or "").strip()
        steps = plan.get("steps")
        remote_steps = isinstance(steps, list) and any(
            isinstance(s, dict) and str(s.get("tool", "")) in tool_catalog.COLLECTION_TOOLS for s in steps)
        error = review.error(str(plan.get("reuse") or ""), remote_steps or (collect and not _NONE_RE.match(collect)))
        if error:
            bad.append(error)
    execution.record_gate('plan_machine', 'rejected' if bad else 'passed', started)
    return bad


def _machine_check(plan: dict) -> list[str]:
    bad: list[str] = []
    vals = {f: str(plan.get(f) or "").strip() for f in FIELDS}
    collect0 = vals["collect"] and not _NONE_RE.match(vals["collect"])
    if not vals["routes"] and not collect0:
        vals["routes"] = "없음"
    for f in FIELDS:
        if not vals[f]:
            bad.append(f"'{FIELD_KO[f]}' 항목이 비었다. 확인한 내용을 적어라"
                       "(없으면 '없음'과 그 근거).")
    whole = " ".join(vals.values())
    if "dart.fss.or.kr" in whole.replace("opendart.fss.or.kr", ""):
        bad.append("dart.fss.or.kr 웹 직접 조회는 금지다(작업지침). "
                   "OpenDART API와 내장 도구로 계획을 다시 짜라.")
    collecting = vals["collect"] and not _NONE_RE.match(vals["collect"])
    tool_text = vals["tools"] + " " + vals["collect"]
    if _NONE_RE.fullmatch(vals["outputs"]):
        bad.append("최종 답변 또는 산출물을 지정하세요.")
    script = re.search(r"tools/[\w./-]+\.py\b|dart_전수열거|dart_원문수집|dart_지분보고", tool_text)
    if collecting and not (mentioned_tools(tool_text) or script):
        bad.append("수집에 쓸 검증 도구의 실제 내장 도구명 또는 tools/ 스크립트를 지정하세요.")
    if collecting:
        labels = list(_ROUTE_LABEL.finditer(vals["routes"]))
        candidates = set()
        for i, label in enumerate(labels):
            end = labels[i + 1].start() if i + 1 < len(labels) else None
            if _CALLS_RE.search(vals["routes"][label.end():end]):
                candidates.add(label[1])
        if len(candidates) < 2 or remote_estimate(vals["routes"]) is None:
            bad.append("두 경로의 예상 조회 수와 선택을 명시하세요. 예: ㄱ 목록 3회 / ㄴ 원문 8회 → ㄱ")
    if "steps" in plan:
        from core.tool_catalog import step_errors
        step_issues = step_errors(plan["steps"])
        bad.extend(step_issues)
        if not step_issues:
            declared = mentioned_tools(tool_text)
            if any(step["tool"] not in declared for step in plan["steps"]):
                bad.append("실행 단계와 tools에 적은 도구를 일치시키세요.")
    bad.extend(tool_checks(whole))
    return bad


_TOOL_PREFIX = ("dart_", "dsd_", "law_", "research_", "evidence_", "form_", "kind_", "stock_", "news_", "guide_",
                "search_", "document_", "financial_", "naver_", "render_", "extract_", "convert_", "register_", "run_")
_NAMED_RE = re.compile(r"mcp__kindart__([A-Za-z0-9_]+)|`([a-z][a-z0-9_]{3,})`")


def mentioned_tools(text: str) -> list[str]:
    names = [t["name"] for t in tool_catalog.TOOLS_SCHEMA if t["name"] in tool_catalog.OPEN_TOOLS]
    return [n for n in names if re.search(r"(?<![A-Za-z0-9_])" + re.escape(n) + r"(?![A-Za-z0-9_])", text)]


def _required_of(name: str) -> list[str]:
    tool = next(t for t in tool_catalog.TOOLS_SCHEMA if t["name"] == name)
    return list(tool_catalog.parameters(tool).get("required") or [])


def tool_checks(text: str) -> list[str]:
    bad: list[str] = []
    known = set(tool_catalog.OPEN_TOOLS)
    for m in _NAMED_RE.finditer(text):
        name = m.group(1) or m.group(2)
        if name in known or (m.group(2) and not name.startswith(_TOOL_PREFIX)):
            continue
        near = [k for k in known if k.split("_")[0] == name.split("_")[0]]
        bad.append(f"없는 도구 {name}. " + (f"비슷한 실제 도구: {', '.join(sorted(near)[:6])}" if near else "실제 도구 이름으로 고쳐라"))
    for name in mentioned_tools(text):
        for r in _required_of(name):
            if re.search(r"(?<![A-Za-z0-9_])" + re.escape(r) + r"\s*(없이|을 빼고|를 빼고|생략)", text):
                bad.append(f"{name} 의 {r} 는 필수 인자다 — 값을 정하거나 다른 조회 수단으로 바꿔라")
    return bad


def required_hint(text: str) -> str:
    parts = [f"{n}({', '.join(_required_of(n))})" for n in mentioned_tools(text) if _required_of(n)]
    return "도구 필수 인자: " + " · ".join(parts) if parts else ""


def plan_file(workspace, tid: str = "") -> Path:
    return Path(workspace) / ".agent-results" / f"plan-{re.sub(r'[^0-9A-Za-z_-]', '_', tid or 'x')}.json"


def save_plan(workspace, args: dict, tid: str = "") -> None:
    from core.fsatomic import write_text
    payload = {f: str(args.get(f) or "") for f in FIELDS}
    if "steps" in args:
        from core.dart import budget
        payload["steps"] = args["steps"]
        payload["estimated_calls"] = max(budget.steps_estimate(args["steps"]),
                                         remote_estimate(payload["routes"]) or 0)
    if "expert" in args:
        from core.dart import budget
        payload["expert"] = args["expert"]
        payload["estimated_calls"] = budget.plan_estimate(args["expert"])
    payload["ts"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    write_text(plan_file(workspace, tid), json.dumps(payload, ensure_ascii=False, indent=1))


from core.agent_policy import RESEARCH_POLICY, PLAN_REVIEW_POLICY

JUDGE_PROMPT = ("너는 연구 계획 감리자다. 조사는 하지 말고 현재 요청과 공통 조사 정책에 맞는지만 판정하라. 후속 질문에 신규 조사나 보고서 생성을 일률적으로 요구하지 마라.\n"
                + PLAN_REVIEW_POLICY + "\n{policy}\n[현재 요청과 적용 조건]\n{question}\n[계획에 언급된 실제 내장 도구 명세 — 여기 있는 도구는 모두 실재한다. 도구의 존재·필수 인자는 이 명세로만 판단한다]\n{tools}\n[제출된 계획]\n{plan}\n"
                + "첫 줄은 승인 또는 반려. 반려면 고칠 점을 3개 이내로 적어라.")


def judge(plan_text: str, tid: str = "", question: str = "", key: str = "") -> tuple[bool, str]:
    from core import execution
    started = time.perf_counter()
    result = _judge(plan_text, tid, question, key)
    status = 'passed' if result[0] else ('error' if result[1].startswith('보류') else 'rejected')
    execution.record_gate('plan_review', status, started)
    return result


def _judge(plan_text: str, tid: str = "", question: str = "", key: str = "") -> tuple[bool, str]:
    try:
        from core import settings_store as ss
        from server.adapters.agent import api_runner as ar
        from server.adapters.agent.engines import resolve_model, upgrade_model
        from core.tool_catalog import parameters
        from core.config import Settings
        st = _SETTINGS.get(key or tid) or Settings.load()
        key = (ss.load_secrets().get(f"{st.engine}_api_key") or "")
        if ar.needs_key(st.engine) and not key:
            return False, "보류 — 감리를 돌릴 엔진 키가 없습니다(환경설정에서 확인)"
        jmodel = upgrade_model(st.engine, resolve_model(st.engine, st.model))
        tool_specs = [{"name": tool["name"], "description": tool["description"],
                       "parameters": parameters(tool)} for tool in tool_catalog.TOOLS_SCHEMA
                      if re.search(r"\b" + re.escape(tool["name"]) + r"\b", plan_text)]
        out = ar.ask_once(st.engine, key, jmodel,
                          JUDGE_PROMPT.format(policy=RESEARCH_POLICY, plan=plan_text,
                                              tools=json.dumps(tool_specs, ensure_ascii=False),
                                              question=question or "(질문 원문 없음)"),
                          timeout=300, tid=tid) or ""
    except Exception as e:
        return False, f"보류 — 감리를 수행하지 못했습니다({type(e).__name__}). 잠시 후 다시 제출하세요"
    head = out.strip().splitlines()[0] if out.strip() else ""
    if "승인" in head and "반려" not in head:
        rest = "\n".join(out.strip().splitlines()[1:]).strip()
        tag = f"감리 승인(모델 {jmodel})" if jmodel else "감리 승인"
        return True, (tag + (f" — {rest}" if rest else ""))
    return False, out.strip() or "감리 응답이 비었다"

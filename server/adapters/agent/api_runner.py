from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx

from . import AgentJob, FireResult
from core.tool_catalog import MAX_EVIDENCE_CHARS, tools_for
from core.agent_policy import (DEFAULT_ROLE, READ_ONLY_TOOLS, role_prompt, WRAPUP_NOTE,
                               CONTEXT_CHECKPOINT_POLICY, CONTEXT_RESUME_NOTE, WRITE_PHASE_NOTE)
from core.tool_results import ToolResult

TOOL_KO = {
    "read_file": "파일 읽는 중", "write_file": "파일 저장 중",
    "list_dir": "폴더 살펴보는 중", "run_command": "스크립트 실행 중",
    "dart_search_corp": "DART 기업 검색 중", "dart_list_disclosures": "DART 공시 조회 중",
    "dart_get_financials": "재무제표 수집 중", "dart_get_bond_issues": "전환사채 발행조건 수집 중", "dart_get_document": "공시 원문 받는 중",
    "dart_get_section": "다른 원문의 같은 절 받는 중", "naver_stock_info": "종목 정보 조회 중",
    "krx_listings": "거래소 상장 목록 받는 중",
    "law_search": "법령 찾는 중", "law_article": "법령 조문 읽는 중", "law_cases": "해석례·판례 찾는 중",
    "kind_search_disclosures": "거래소 전체시장 검색 중",
    "hwpx_inspect": "한글 양식 살펴보는 중", "hwpx_fill": "한글 양식 채우는 중",
}


def _tool_label(name: str, args: dict) -> str:
    base = TOOL_KO.get(name, name)
    hint = (args or {}).get("path") or (args or {}).get("query") \
        or (args or {}).get("report_nm") or (args or {}).get("keyword") \
        or (args or {}).get("corp_code") or ""
    hint = str(hint)[:40]
    return f"{base}{(' — ' + hint) if hint else ''}"


def _dart_web_forbidden(text: str) -> bool:
    t = (text or "").replace("opendart.fss.or.kr", "")
    if "dart.fss.or.kr" not in t:
        return False
    fetchers = ("urlopen", "requests.", "httpx", "curl ", "wget ", "Invoke-WebRequest",
                "aiohttp", "urllib.request", "fetch(")
    return any(f in t for f in fetchers)


DART_WEB_MSG = ("금지: dart.fss.or.kr 웹 화면을 직접 조회하지 마라 — 차단·깨짐이 "
                "반복된다. 공시 목록·원문은 OpenDART API(opendart.fss.or.kr)와 "
                "내장 도구(dart_list_disclosures 등)를 써라. 열람 링크 인용은 "
                "요청 코드 없이 문서에만 적어라.")


MAX_TURNS = 300


def windows_cmd(cmdline: str) -> str:
    return f'cmd /d /s /c "{cmdline}"'

OUTPUT_TOOLS = {"write_file", "run_command", "render_chart", "evidence_export", "extract_evidence",
                "dsd_edit", "dsd_add_image", "dsd_rollover", "convert_doc", "set_work_document", "hwpx_fill"}
EMPTY_CYCLES_TO_WRITE = 2
WRITE_PHASE_READ_LIMIT = 4000

_CANCEL: set[str] = set()


def request_cancel(tid: str) -> bool:
    if not tid:
        return False
    _CANCEL.add(str(tid))
    return True


def is_cancelled(tid: str) -> bool:
    return bool(tid) and str(tid) in _CANCEL


def clear_cancel(tid: str) -> None:
    _CANCEL.discard(str(tid))


CANCEL_MSG = "사용자가 중단했습니다 — 여기까지 한 일은 작업 폴더에 남아 있습니다."
CMD_TIMEOUT = 120
MAX_OUTPUT = 8_000
DOC_INLINE = 5_500
STEPS_INLINE = 24_000


def _bounded_result(workspace: Path, value: str, name: str = "") -> str:
    value = str(value)
    if len(value) <= (STEPS_INLINE + 2_000 if name == "run_steps" else MAX_OUTPUT):
        return value
    import uuid
    from core.fsatomic import write_text
    relative = Path(".agent-results") / (uuid.uuid4().hex + ".txt")
    stored = value
    try:
        stored = json.dumps(json.loads(value), ensure_ascii=False, indent=1)
    except Exception:
        pass
    write_text(workspace / relative, stored)
    return json.dumps({"stored": relative.as_posix(), "characters": len(value),
                       "preview": value[:3000] if name in {"run_command", "submit_plan"} else value[:1000],
                       "tail": value[-3000:] if name == "run_command" else "",
                       "read_with": "전체를 순서대로 읽지 말고 필요한 부분만 read_file offset/limit로 확인"}, ensure_ascii=False)

class _LiveLog(list):

    def attach(self, path) -> None:
        try:
            self._fh = open(path, "a", encoding="utf-8")
        except Exception:
            self._fh = None

    def append(self, line) -> None:
        super().append(line)
        fh = getattr(self, "_fh", None)
        if fh:
            try:
                fh.write(str(line) + "\n")
                fh.flush()
            except Exception:
                pass


_THINK_RE = re.compile(r"<think>.*?</think>", re.S)
_FAKE_CALL_RE = re.compile(
    r"\b(?:run_command|write_file|read_file|list_dir|use_skill|submit_plan|"
    r"guide_bundle|search_guide|form_deadline|convert_doc|search_forms|register_form|"
    r"kind_search_disclosures|krx_listings|naver_stock_info|law_search|law_article|law_cases|form_map|form_note|dart_\w+)\s*\(\s*\{")


def _strip_think(text: str) -> str:
    t = _THINK_RE.sub("", text or "")
    if "</think>" in t:
        t = t.split("</think>")[-1]
    return t.strip()


def _safe_path(workspace: Path, rel: str) -> Path:
    base = workspace.resolve()
    p = (base / (rel or ".")).resolve()
    if base != p and base not in p.parents:
        raise ValueError(f"워크스페이스 밖 경로 접근 금지: {rel}")
    return p


def _doc_path(workspace: Path, rel: str) -> tuple[Path | None, str]:
    p = _safe_path(workspace, rel or "")
    if p.is_file():
        return p, ""
    name = Path(str(rel or "")).name
    if name and name == str(rel or "").strip():
        base = workspace.resolve()
        hits = [q for q in base.rglob(name)
                if q.is_file() and not any(part.startswith(".") for part in q.relative_to(base).parts)][:6]
        if len(hits) == 1:
            return hits[0], ""
        if hits:
            return None, ("오류: 같은 이름 파일이 여럿 — 경로로 지정하라: "
                          + ", ".join(str(h.relative_to(base)) for h in hits))
    return None, f"오류: 파일 없음 — {rel}"


def _plan_gate_msg(workspace: Path, tid: str) -> str:
    try:
        from server import plan_gate
        from core.research_repo import is_repo_work
        if not is_repo_work(Path(workspace)):
            return ""
        if plan_gate.approved(plan_gate.key_of(tid, workspace)):
            return ""
        return ("먼저 submit_plan 으로 계획을 제출해 승인받아라(작업지침 1 — "
                "계획 선공지). 카탈로그와 tools/ 를 확인한 뒤 재사용 자산·사용 "
                "도구·수집 범위·산출물을 적어 내면 된다.")
    except Exception:
        return ""


def _ksd_xfm(doc: Path) -> str | None:
    try:
        from server.api.works import _ksd_main_xfm
        xfm, _code, _v = _ksd_main_xfm(doc)
        return xfm.read_text(encoding="utf-8", errors="replace") if xfm else None
    except Exception:
        return None


_BATCH = {"extract_evidence": ("items", None, 50),
          "dart_get_document": ("rcpnos", "rcpno", 20),
          "dart_list_disclosures": ("corp_codes", "corp_code", 30)}
_CHARGED = object()
_BATCH_PARALLEL = {"dart_get_document", "dart_list_disclosures"}
_LIST_GATE = threading.Lock()


def _budget_gate(name: str, args: dict, tid: str, units: int | None = None) -> ToolResult | None:
    from core.dart import budget
    n = budget.estimate(name, args, units)
    msg = budget.charge(str(tid or ""), n)
    if not msg:
        return None
    return ToolResult.from_data({"ok": False, "over_limit": True, "estimated_requests": n,
                                 "used_so_far": budget.used(str(tid or "")), "limit": budget.RUN_LIMIT, "error": msg})


def _list_around(workspace: Path, args: dict, env: dict, tid: str) -> ToolResult:
    import csv
    from core.dart.tools import around_units, dart_list_around
    rows = None
    rel = str(args.get("anchors_csv") or "").strip()
    if rel:
        fp = _safe_path(workspace, rel)
        if not fp.is_file():
            return ToolResult(f"오류: 파일 없음 — {rel}", is_error=True)
        with fp.open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
    anchors = args.get("anchors")
    if isinstance(anchors, str):
        anchors = json.loads(anchors)
    try:
        units, _bad = around_units(anchors, rows, str(args.get("date_column") or ""))
    except ValueError as e:
        return ToolResult(str(e), is_error=True)
    stop = _budget_gate("dart_list_disclosures", args, tid, units=len(units))
    if stop:
        return stop
    with _LIST_GATE:
        return dart_list_around(keyword=args.get("keyword", ""), anchors=anchors, rows=rows,
                                date_column=str(args.get("date_column") or ""),
                                before=args.get("before", 120), after=args.get("after", 30),
                                detail_ty=args.get("detail_ty", ""), limit=args.get("limit", 20),
                                env=env, workspace=str(workspace))


def _batch_units(name: str, args: dict):
    spec = _BATCH.get(name)
    if not spec or not isinstance(args, dict):
        return None
    list_key, single_key, cap = spec
    seq = args.get(list_key)
    if seq is None:
        return None
    if isinstance(seq, str):
        seq = [x.strip() for x in re.split(r"[,\s]+", seq) if x.strip()]
    if not isinstance(seq, list):
        raise ValueError(f"{list_key} 는 배열이어야 합니다")
    base = {k: v for k, v in args.items() if k != list_key}
    units = []
    for item in seq:
        if single_key is None:
            if not isinstance(item, dict):
                raise ValueError(f"{list_key} 의 항목은 객체여야 합니다")
            units.append({**base, **item})
        else:
            units.append({**base, single_key: str(item)})
    return list_key, single_key, cap, units


def _unit_label(single_key, u: dict) -> str:
    if single_key:
        return str(u.get(single_key, ""))
    fields = u.get("fields") or []
    return f"{u.get('path', '')}#{','.join(str(f) for f in fields)}" if fields else str(u.get("path", ""))


def _parallel_tools(pool, fn, items):
    from contextvars import copy_context
    tasks = [pool.submit(copy_context().run, fn, item) for item in items]
    return [task.result() for task in tasks]


def _run_batch(workspace: Path, name: str, spec, env: dict, tid: str) -> ToolResult:
    list_key, single_key, cap, units = spec
    batch, pending = units[:cap], units[cap:]
    if name == "dart_get_document":
        from core.dart import kind_ids
        stop = kind_ids.all_kind(workspace, [u.get("rcpno") for u in units])
        if stop:
            return ToolResult.from_data(stop)
        per = max(600, (MAX_OUTPUT - 600) // max(1, len(batch)))
        for u in batch:
            try:
                u["limit"] = min(int(u.get("limit") or per), per)
            except (TypeError, ValueError):
                u["limit"] = per

    stop = _budget_gate(name, {**batch[0], list_key: [u.get(single_key) for u in batch]} if single_key else {}, tid)
    if stop:
        return stop

    def one(u):
        try:
            return _run_tool(workspace, name, {**u, "_charged": _CHARGED}, env, tid)
        except Exception as e:
            return ToolResult(f"오류: {type(e).__name__}: {e}", is_error=True)

    def run():
        if name in _BATCH_PARALLEL and len(batch) > 1:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(min(4, len(batch))) as ex:
                return _parallel_tools(ex, one, batch)
        return [one(u) for u in batch]

    if name == "dart_list_disclosures":
        with _LIST_GATE:
            outs = run()
    else:
        outs = run()
    results, failed = [], []
    for u, r in zip(batch, outs):
        label = _unit_label(single_key, u)
        try:
            data = json.loads(r.content)
        except ValueError:
            data = {"text": r.content}
        if not isinstance(data, dict):
            data = {"data": data}
        results.append({"unit": label, **data})
        if r.is_error:
            reason = data.get("mismatch") or data.get("error") or data.get("reason") or r.content
            if not isinstance(reason, str):
                reason = json.dumps(reason, ensure_ascii=False)
            failed.append({"unit": label, "reason": reason[:600]})
    out = {"ok": not failed, "complete": not pending, "requested": len(units), "processed": len(batch),
           "succeeded": len(batch) - len(failed), "failed": failed,
           "pending": [_unit_label(single_key, u) for u in pending], "results": results}
    if pending:
        out["reason"] = f"한 번에 {cap}건 처리. pending 을 다음 요청의 {list_key} 로 보내세요."
    if failed:
        out["next"] = "실패한 단위만 다시 보내라(사유는 failed[].reason). 성공한 단위는 이미 처리됐다."
    return ToolResult.from_data(out)


from core.tool_catalog import (
    GRAPH_ALLOW as _GRAPH_ALLOW, GRAPH_PARALLEL as _GRAPH_PARALLEL, GRAPH_CAP as _GRAPH_CAP,
)
_REF = re.compile(r"^\$([A-Za-z0-9_-]+)(?:\.(\S+)|\s*~\s*(.+))?$", re.S)


def _ref_of(value):
    if not isinstance(value, str):
        return None
    m = _REF.match(value.strip())
    return (m.group(1), m.group(2), m.group(3)) if m else None


def _walk(data, path: str):
    if not path:
        return data
    head, _, rest = path.partition(".")
    star = head.endswith("[*]")
    key = head[:-3] if star else head
    if key:
        if isinstance(data, dict):
            if key not in data:
                raise KeyError(f"'{key}' 없음. 가능한 키: {', '.join(list(data)[:20])}")
            data = data[key]
        elif isinstance(data, list) and key.isdigit():
            data = data[int(key)]
        else:
            raise KeyError(f"'{key}' 에 내려갈 수 없다(객체가 아님)")
    if star:
        if not isinstance(data, list):
            raise KeyError(f"'{key}' 는 목록이 아니다")
        out = []
        for item in data:
            v = _walk(item, rest)
            out.extend(v if isinstance(v, list) else [v])
        return out
    return _walk(data, rest)


def _resolve(value, done: dict):
    ref = _ref_of(value)
    if ref:
        sid, path, regex = ref
        if sid not in done:
            raise KeyError(f"단계 '{sid}' 결과가 없다")
        data, text = done[sid]
        if regex is not None:
            found = re.findall(regex, text)
            return list(dict.fromkeys(m if isinstance(m, str) else m[0] for m in found))
        return _walk(data, path or "")
    if isinstance(value, list):
        return [_resolve(v, done) for v in value]
    if isinstance(value, dict):
        return {k: _resolve(v, done) for k, v in value.items()}
    return value


def _refs_in(value) -> set:
    ref = _ref_of(value)
    if ref:
        return {ref[0]}
    if isinstance(value, list):
        return set().union(*(_refs_in(v) for v in value)) if value else set()
    if isinstance(value, dict):
        return set().union(*(_refs_in(v) for v in value.values())) if value else set()
    return set()


def _run_steps(workspace: Path, args: dict, env: dict, tid: str) -> ToolResult:
    steps = args.get("steps")
    if not isinstance(steps, list) or not steps:
        return ToolResult.from_data({"ok": False, "error": "steps 배열이 필요하다"})
    if len(steps) > _GRAPH_CAP:
        return ToolResult.from_data({"ok": False, "error": f"한 번에 {_GRAPH_CAP}단계까지. 나눠서 보내라"})
    spec = []
    ids = set()
    for k, s in enumerate(steps, 1):
        if not isinstance(s, dict) or not s.get("tool"):
            return ToolResult.from_data({"ok": False, "error": f"{k}번째 단계: tool 이 필요하다"})
        sid = str(s.get("id") or k)
        tool = str(s["tool"]).replace("mcp__kindart__", "")
        if tool not in _GRAPH_ALLOW:
            return ToolResult.from_data({"ok": False, "error": f"{sid}: {tool} 은 run_steps 안에서 부를 수 없다(읽기·조회 도구만). "
                                        f"가능: {', '.join(sorted(_GRAPH_ALLOW))}"})
        if sid in ids:
            return ToolResult.from_data({"ok": False, "error": f"단계 id 중복: {sid}"})
        ids.add(sid)
        a = s.get("args") if isinstance(s.get("args"), dict) else {}
        spec.append((sid, tool, a, _refs_in(a)))
    for sid, tool, a, deps in spec:
        missing = deps - ids
        if missing:
            return ToolResult.from_data({"ok": False, "error": f"{sid}: 없는 단계 참조 {', '.join(sorted(missing))}"})
    from concurrent.futures import ThreadPoolExecutor
    done: dict = {}
    report: dict = {}
    failed, waves = [], []
    remaining = list(spec)
    while remaining:
        ready = [x for x in remaining if x[3] <= set(done) | set(report)]
        if not ready:
            cyc = ", ".join(x[0] for x in remaining)
            return ToolResult.from_data({"ok": False, "error": f"참조가 순환한다: {cyc}"})
        remaining = [x for x in remaining if x not in ready]
        runnable = []
        for sid, tool, a, deps in ready:
            bad = [d for d in deps if d in report and not report[d]["ok"]]
            if bad:
                report[sid] = {"id": sid, "tool": tool, "ok": False, "skipped": True,
                               "reason": "선행 단계 실패: " + ", ".join(bad)}
                failed.append({"id": sid, "reason": report[sid]["reason"]})
                continue
            try:
                resolved = _resolve(a, done)
            except (KeyError, re.error) as e:
                report[sid] = {"id": sid, "tool": tool, "ok": False, "reason": f"참조 오류: {e}"}
                failed.append({"id": sid, "reason": report[sid]["reason"]})
                continue
            runnable.append((sid, tool, resolved))
        waves.append([x[0] for x in runnable])

        def one(item):
            sid, tool, resolved = item
            t0 = time.time()
            try:
                r = _run_tool(workspace, tool, resolved, env, tid)
            except Exception as e:
                r = ToolResult(f"오류: {type(e).__name__}: {e}", is_error=True)
            return sid, tool, r, round(time.time() - t0, 1)

        par = [x for x in runnable if x[1] in _GRAPH_PARALLEL]
        ser = [x for x in runnable if x[1] not in _GRAPH_PARALLEL]
        outs = []
        if len(par) > 1:
            with ThreadPoolExecutor(min(4, len(par))) as ex:
                outs.extend(_parallel_tools(ex, one, par))
        else:
            outs.extend(one(x) for x in par)
        outs.extend(one(x) for x in ser)
        for sid, tool, r, el in outs:
            try:
                data = json.loads(r.content)
            except ValueError:
                data = {"text": r.content}
            if not isinstance(data, dict):
                data = {"data": data}
            done[sid] = (data, r.content)
            report[sid] = {"id": sid, "tool": tool, "ok": not r.is_error, "elapsed_s": el, **data}
            if r.is_error:
                reason = data.get("mismatch") or data.get("error") or data.get("reason") or r.content
                failed.append({"id": sid, "reason": (reason if isinstance(reason, str)
                                                     else json.dumps(reason, ensure_ascii=False))[:600]})
    order = [x[0] for x in spec]
    out = {"ok": not failed, "steps": [report[i] for i in order], "failed": failed, "waves": waves}
    if failed:
        out["next"] = "실패한 단계만 고쳐 다시 보내라(사유는 failed[].reason). 성공한 단계는 다시 돌리지 않는다."
    text = json.dumps(out, ensure_ascii=False)
    if (env or {}).get("KINDART_VIA_BRIDGE") and len(text) > MAX_OUTPUT:
        import uuid
        from core.fsatomic import write_text
        for i in order:
            body = json.dumps(report[i], ensure_ascii=False)
            if len(body) > MAX_OUTPUT // max(1, len(order)):
                rel = Path(".agent-results") / (uuid.uuid4().hex + ".txt")
                write_text(workspace / rel, body)
                report[i] = {"id": i, "tool": report[i]["tool"], "ok": report[i]["ok"], "stored": rel.as_posix(),
                             "characters": len(body), "preview": body[:700]}
        out["steps"] = [report[i] for i in order]
    elif len(text) > STEPS_INLINE:
        import uuid
        from core.fsatomic import write_text
        sizes = {i: len(json.dumps(report[i], ensure_ascii=False)) for i in order}
        total = len(text)
        for i in sorted(order, key=lambda k: -sizes[k]):
            if total <= STEPS_INLINE:
                break
            body = json.dumps(report[i], ensure_ascii=False)
            if len(body) <= 1_200:
                break
            rel = Path(".agent-results") / (uuid.uuid4().hex + ".txt")
            write_text(workspace / rel, body)
            report[i] = {"id": i, "tool": report[i]["tool"], "ok": report[i]["ok"], "stored": rel.as_posix(),
                         "characters": len(body), "preview": body[:700]}
            total -= len(body) - len(json.dumps(report[i], ensure_ascii=False))
        out["steps"] = [report[i] for i in order]
    return ToolResult.from_data(out)


def _read_window(path: Path, offset: int, limit: int | None, *, preview=False):
    """읽기와 인용 검증에서 문자 위치를 동일하게 계산한다."""
    def read(encoding, errors="strict"):
        with path.open(encoding=encoding, errors=errors) as stream:
            remaining = offset
            while remaining:
                chunk = stream.read(min(remaining, MAX_OUTPUT))
                if not chunk:
                    break
                remaining -= len(chunk)
            text = stream.read(limit)
            return text, bool(stream.read(1)), encoding

    try:
        return read("utf-8")
    except UnicodeDecodeError:
        if path.suffix.lower() in {".xml", ".txt", ".html", ".htm"}:
            try:
                return read("cp949")
            except UnicodeDecodeError:
                pass
        if preview:
            return read("utf-8", "replace")
        raise ValueError("원문 문자 인코딩을 확인하세요. 손실 없이 읽을 수 없어 인용을 검증하지 않았습니다.") from None


def _run_tool(workspace: Path, name: str, args: dict, env: dict, tid: str = "") -> ToolResult:
    try:
        from core.tool_catalog import COLLECTION_TOOLS
        from server import plan_gate
        if name in COLLECTION_TOOLS and plan_gate.pending(plan_gate.key_of(tid, workspace)):
            return ToolResult("수집 전에 submit_plan으로 계획 승인을 받으세요.", is_error=True)
        if name == "calculate":
            from core import calculations
            return ToolResult.from_data(calculations.calculate(tid, args))
        if name == "run_steps":
            return _run_steps(workspace, args, env, tid)
        charged = isinstance(args, dict) and args.pop("_charged", None) is _CHARGED
        if name == "dart_list_disclosures" and isinstance(args, dict) and (args.get("anchors") or args.get("anchors_csv")):
            return _list_around(workspace, args, env, tid)
        spec = _batch_units(name, args)
        if spec:
            return _run_batch(workspace, name, spec, env, tid)
        if not charged:
            stop = _budget_gate(name, args, tid)
            if stop:
                return stop
        from core import execution, reuse, research_store
        review = execution.review()
        if review and name in research_store.REMOTE_TOOLS:
            with review.lock:
                review.tools[name] += 1
        if name == "render_chart":
            g = _plan_gate_msg(workspace, tid)
            if g:
                return ToolResult.from_data({'ok': False, 'error': g})
            from core.charts import render
            from core.chart_spec import to_code, problem_with
            code, spec = args.get('code'), args.get('spec')
            if spec:
                try:
                    spec = spec if isinstance(spec, dict) else json.loads(str(spec))
                    code = to_code(spec)
                except (ValueError, TypeError) as e:
                    return ToolResult.from_data({'ok': False, 'error': f'spec 오류: {e}'})
            elif code:
                reason = str(args.get('code_reason') or '').strip()
                if len(reason) < 15:
                    tables = sorted(p.name for p in Path(workspace).glob('*.csv'))[:12]
                    return ToolResult.from_data({'ok': False, 'error': (
                        'spec 으로 먼저 그린다. spec={csv, kind(bar|line|barh|gantt), x, series[…], group, divide, '
                        'title, ylabel, out} 에 필요하면 hlines[{y,label}]·vlines[{x,label}]·band{low,high}·'
                        'annotate_last·secondary{column}·panels[…]·x_is_date 를 더한다. '
                        'spec 으로 안 되는 모양이면 code 와 함께 code_reason 에 무엇이 안 되는지 15자 이상 적어라.'),
                        'csv_in_workspace': tables})
                try:
                    from core import execution as _ex
                    _ex.record(f'차트 code 사용 사유: {reason[:160]}', 'chart')
                except Exception:
                    pass
            return ToolResult.from_data(render(workspace, code))
        if name == "research_document_fields":
            g = _plan_gate_msg(workspace, tid)
            if g:
                return ToolResult(g, is_error=True)
            from core.dart.field_batch import run
            return ToolResult.from_data(run(workspace, args, env, cancelled=lambda: is_cancelled(tid)))
        if name == "research_ipo":
            g = _plan_gate_msg(workspace, tid)
            if g:
                return ToolResult(g, is_error=True)
            from core.research_pipeline import run
            result = run(workspace, args.get("spec"), refresh=args.get("refresh") is True,
                         cancelled=lambda: is_cancelled(tid))
            reuse.measure("OpenDART", result["cache_hits"], result["calls"], result["extraction_hits"])
            return ToolResult.from_data(result)
        if name == "evidence_query":
            from core import evidence
            if args.get("source_id"):
                return ToolResult.from_data(evidence.source(args["source_id"]))
            return ToolResult.from_data(evidence.query(**args))
        if name == "task_state":
            from core.task_state import TaskState
            state = TaskState(workspace, tid)
            state.update(**state.fit(args))
            return ToolResult(state.context())
        if name == "extract_evidence":
            g = _plan_gate_msg(workspace, tid)
            if g:
                return ToolResult(g, is_error=True)
            if not args.get("path") or not args.get("fields"):
                return ToolResult("오류: path·fields(단건) 또는 items(여러 원문을 한 번에) 가 필요합니다", is_error=True)
            from .extraction import extract
            from core.config import Settings
            from core.settings_store import load_secrets
            settings = Settings.load()
            engine = env.get("KINDART_ENGINE") or settings.engine
            p = _safe_path(workspace, args.get("path", ""))
            whole = "offset" not in args and "limit" not in args and "values" in args
            offset, limit = int(args.get("offset", 0)), int(args.get("limit", MAX_OUTPUT))
            if offset < 0 or not 1 <= limit <= MAX_EVIDENCE_CHARS:
                raise ValueError("offset/limit 범위를 확인하세요")
            original_stat = p.stat()
            text, _, encoding = _read_window(p, offset, None if whole else limit)
            import hashlib
            with p.open('rb') as raw:
                file_sha256 = hashlib.file_digest(raw, 'sha256').hexdigest()
            current_stat = p.stat()
            if (original_stat.st_ino, original_stat.st_size, original_stat.st_mtime_ns) != (current_stat.st_ino, current_stat.st_size, current_stat.st_mtime_ns):
                raise ValueError('원문이 검증 도중 변경되었습니다. 다시 읽고 검증하세요')
            context = args.get('context') or {}
            if not isinstance(context, dict) or any(k not in {'issuer','receipt','period','unit','table'} or not isinstance(v,str) for k,v in context.items()):
                raise ValueError('context는 issuer·receipt·period·unit·table 문자열 객체여야 합니다')
            if not context.get('receipt'):
                m_rc = re.search(r'(?<!\d)(\d{14})(?!\d)',
                                 Path(str(p.relative_to(workspace.resolve()).as_posix())).stem)
                if m_rc:
                    context = {**context, 'receipt': m_rc.group(1)}
            provenance = {'path': p.relative_to(workspace.resolve()).as_posix(), 'file_sha256': file_sha256,
                          'offset': offset, 'chars': len(text), 'context': context,
                          'character_basis': 'unicode_universal_newlines', 'encoding': encoding, 'task_id': tid}
            supplied = args.get("values")
            if isinstance(supplied, str) and supplied.strip():
                try:
                    supplied = json.loads(supplied)
                except Exception:
                    return ToolResult("오류: values 는 JSON 객체({필드: {value, quote, start}})여야 합니다", is_error=True)
            if "values" in args:
                from .extraction import verify_supplied
                located, corrected0 = {}, {}
                if whole:
                    from .extraction import locate_quotes
                    if not isinstance(supplied, dict):
                        return ToolResult("오류: values 는 JSON 객체({필드: {value, quote}})여야 합니다", is_error=True)
                    resolved, errors, candidates, corrected0 = locate_quotes(text, supplied, args.get("near"))
                    if errors:
                        return ToolResult.from_data({"ok": False, "mode": "supplied", "search": "whole_file", "values": {}, "unresolved": [],
                                                     "mismatch": errors, "candidates": candidates, "calls": 0,
                                                     "path": p.relative_to(workspace.resolve()).as_posix()})
                    if resolved:
                        lo = max(0, min(r["start"] for r in resolved.values()) - 200)
                        hi = min(len(text), max(r["start"] + len(r["quote"]) for r in resolved.values()) + 200)
                        if hi - lo > MAX_EVIDENCE_CHARS:
                            groups, cur = [], []
                            for f, r in sorted(resolved.items(), key=lambda kv: kv[1]["start"]):
                                if cur and r["start"] + len(r["quote"]) - cur[0][1]["start"] + 400 > MAX_EVIDENCE_CHARS:
                                    groups.append(cur); cur = []
                                cur.append((f, r))
                            groups.append(cur)
                            merged = {"ok": True, "mode": "supplied", "search": "whole_file", "values": {}, "unresolved": [],
                                      "mismatch": {}, "groups": len(groups), "path": p.relative_to(workspace.resolve()).as_posix()}
                            for g in groups:
                                g_lo = max(0, g[0][1]["start"] - 200)
                                g_hi = min(len(text), max(r["start"] + len(r["quote"]) for _, r in g) + 200)
                                sub = {f: {**supplied.get(f, {}), **r, "start": r["start"] - g_lo} for f, r in g}
                                prov = {**provenance, "offset": g_lo, "chars": g_hi - g_lo}
                                part = verify_supplied(text[g_lo:g_hi], [f for f, _ in g], sub, engine=engine, tid=tid, provenance=prov)
                                merged["values"].update(part.get("values") or {})
                                merged["mismatch"].update(part.get("mismatch") or {})
                                merged["unresolved"] += list(part.get("unresolved") or [])
                                merged["ok"] = merged["ok"] and bool(part.get("ok"))
                            if corrected0:
                                merged["corrected"] = corrected0
                            return ToolResult.from_data(merged)
                        offset, text = lo, text[lo:hi]
                        provenance.update(offset=offset, chars=len(text))
                        supplied = {**supplied, **{f: {**r, "start": r["start"] - lo} for f, r in resolved.items()}}
                        located = {f: r["start"] for f, r in resolved.items()}
                result = verify_supplied(text, args.get("fields"), supplied, engine=engine, tid=tid, provenance=provenance)
                result.update(path=p.relative_to(workspace.resolve()).as_posix(), offset=offset)
                if whole:
                    result.update(search="whole_file", located=located)
                    if corrected0:
                        result["corrected"] = {**corrected0, **(result.get("corrected") or {})}
                return ToolResult.from_data(result)
            from .engines import CLI_ONLY
            if engine in CLI_ONLY:
                return ToolResult.from_data({"ok": False, "mode": "needs_values",
                                   "reason": "구독 CLI 에서는 작은 모델을 부르지 않는다. 네가 원문에서 값을 뽑아 values 로 넘겨라",
                                   "values_format": {"<필드>": {"value": "원문 그대로의 값", "quote": "그 값이 든 원문 문장 그대로", "start": "quote 시작 인덱스(선택)"}},
                                   "path": p.relative_to(workspace.resolve()).as_posix(), "offset": offset, "chars": len(text)})
            if engine != settings.engine:
                raise ValueError("작업 모델과 추출 모델의 LLM공급자가 다릅니다. 환경설정에서 같은 LLM공급자를 선택하세요")
            model = env.get("KINDART_MODEL") or settings.model
            from .engines import resolve_model
            model = resolve_model(engine, model)
            from core.task_state import TaskState
            task = TaskState(workspace, tid)
            def ask_measured(engine, key, model, prompt, **kw):
                started = time.perf_counter()
                result = ask_once(engine, key, model, prompt, **kw)
                meta = kw.get("meta") or {}
                task.event({"kind": "model", "stage": "extraction", "engine": engine, "model": model,
                            "seconds": time.perf_counter() - started, "input": meta.get("in", 0),
                            "output": meta.get("out", 0), "cache_read": meta.get("cache_read", 0),
                            "cache_write": meta.get("cache_write", 0)})
                return result
            result = extract(text, args.get("fields"), engine=engine, model=model,
                small_model=settings.extraction_model, api_key=load_secrets().get(engine + "_api_key", ""), tid=tid, ask=ask_measured, provenance=provenance)
            result.update(path=p.relative_to(workspace.resolve()).as_posix(), offset=offset)
            return ToolResult.from_data(result)
        if name == "read_file":
            p, _miss = _doc_path(workspace, args.get("path", ""))
            if p is None:
                return ToolResult(_miss, is_error=True)
            offset = max(0, int(args.get("offset") or 0))
            limit = max(1, min(MAX_OUTPUT - 200, int(args.get("limit") or MAX_OUTPUT - 200)))
            text, more, _ = _read_window(p, offset, limit, preview=True)
            return ToolResult(text + (f"\n[잘림: read_file offset={offset + len(text)} 로 계속 읽으세요]" if more else ""))
        if name == "write_file":
            g = _plan_gate_msg(workspace, tid)
            if g:
                return ToolResult(g, is_error=True)
            if _dart_web_forbidden(str(args.get("content") or "")):
                return ToolResult(DART_WEB_MSG, is_error=True)
            p = _safe_path(workspace, args.get("path", ""))
            from core.fsatomic import write_text
            write_text(p, args.get("content", ""))
            return ToolResult(f"저장됨: {args.get('path')} ({len(args.get('content', ''))}자)")
        if name == "list_dir":
            p = _safe_path(workspace, args.get("path", "."))
            if not p.is_dir():
                return ToolResult(f"오류: 폴더 없음 — {args.get('path')}", is_error=True)
            entries = sorted(f"{'d' if c.is_dir() else 'f'} {c.name}" for c in p.iterdir())
            offset = max(0, int(args.get("offset") or 0))
            limit = max(1, min(500, int(args.get("limit") or 100)))
            text = "\n".join(entries[offset:offset + limit]) or "(빈 폴더)"
            return ToolResult(text + (f"\n[잘림: list_dir offset={offset + limit}]" if offset + limit < len(entries) else ""))
        if name == "run_command":
            g = _plan_gate_msg(workspace, tid)
            if g:
                return ToolResult(g, is_error=True)
            import os as _os
            cmdline = args.get("command", "")
            if _dart_web_forbidden(cmdline):
                return ToolResult(DART_WEB_MSG, is_error=True)
            shell_cmd = windows_cmd(cmdline) if _os.name == "nt" else ["/bin/sh", "-c", cmdline]
            run_env = {**_os.environ, **(env or {})}
            run_env["PYTHONUTF8"] = "1"
            run_env["PYTHONIOENCODING"] = "utf-8"
            try:
                from core.automations.runner import _usage_url
                u = _usage_url()
                if u:
                    run_env.setdefault("KINDART_USAGE_URL", u)
            except Exception:
                pass
            try:
                from core.automations.runner import _python_exe
                _kp = _python_exe()
                if _kp:
                    run_env["KINDART_PYTHON"] = _kp
            except Exception:
                pass
            repo_root = str(Path(__file__).resolve().parents[3])
            if not getattr(sys, "frozen", False):
                prev = run_env.get("PYTHONPATH", "")
                run_env["PYTHONPATH"] = (repo_root + _os.pathsep + prev) if prev else repo_root
            import threading as _th
            from core.processes import group_options, kill_group
            pr = subprocess.Popen(shell_cmd, cwd=workspace,
                                  **group_options(),
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  text=True, encoding="utf-8", errors="replace",
                                  stdin=subprocess.DEVNULL, env=run_env)
            buf = {"out": [], "err": [], "last": time.time()}

            def _pump(stream, key):
                for ln in stream:
                    buf[key].append(ln)
                    buf["last"] = time.time()
            ths = [_th.Thread(target=_pump, args=(pr.stdout, "out"), daemon=True),
                   _th.Thread(target=_pump, args=(pr.stderr, "err"), daemon=True)]
            for t in ths:
                t.start()
            how = ""
            while pr.poll() is None:
                if tid and is_cancelled(tid):
                    how = "사용자 중단"
                    kill_group(pr)
                    break
                if time.time() - buf["last"] > CMD_TIMEOUT:
                    how = f"출력 정지 {CMD_TIMEOUT}s 초과(진행 출력이 있는 동안은 제한 없음)"
                    kill_group(pr)
                    break
                time.sleep(0.3)
            pr.wait()
            kill_group(pr)
            for t in ths:
                t.join(5)
            pr.stdout.close()
            pr.stderr.close()
            out = "".join(buf["out"]) + (("\n--- stderr ---\n" + "".join(buf["err"])) if buf["err"] else "")
            if how:
                return ToolResult(f"오류: {how}\n(그때까지의 출력)\n{out}", is_error=True)
            return ToolResult(f"[exit {pr.returncode}]\n{out}", is_error=pr.returncode != 0)
        if name == "dart_search_corp":
            from core.dart.tools import dart_search_corp
            return dart_search_corp(args.get("query", ""), env=env)
        if name == "dart_list_disclosures":
            from core.dart.tools import dart_list_disclosures
            try:
                days = int(args.get("days", 365))
            except Exception:
                days = 365
            return dart_list_disclosures(corp_code=args.get("corp_code", ""),
                                         keyword=args.get("keyword", ""),
                                         detail_ty=args.get("detail_ty", ""),
                                         bgn=args.get("bgn", ""), end=args.get("end", ""),
                                         limit=args.get("limit", 50),
                                         days=days, env=env)
        if name == "kind_search_disclosures":
            from core.dart.tools import kind_search_disclosures
            return kind_search_disclosures(report_nm=args.get("report_nm", ""),
                                           bgn=args.get("bgn", ""), end=args.get("end", ""),
                                           limit=args.get("limit", 100), env=env, workspace=str(workspace))
        if name == "dart_get_document":
            from core.dart import document as _doc
            from core.dart import kind_ids
            _kind = kind_ids.lookup(workspace, [str(args.get("rcpno") or "")])
            _kind = kind_ids.warn(next(iter(_kind.values()))) if _kind else ""
            try:
                res = _doc.get_document(str(args.get("rcpno") or ""), Path(workspace), env=env,
                                        section=str(args.get("section") or ""),
                                        code=str(args.get("code") or ""),
                                        offset=int(args.get("offset") or 0),
                                        limit=min(int(args.get("limit") or DOC_INLINE), DOC_INLINE),
                                        refresh=str(args.get("refresh") or "") in ("1", "true"),
                                        find=args.get("find"))
            except Exception as e:
                if _kind:
                    return ToolResult.from_data({"ok": False, "code": "kind_number",
                                                 "error": _kind + f" (DART 응답: {str(e)[:200]})"})
                return ToolResult(f"오류: {type(e).__name__}: {e}", is_error=True)
            if _kind and isinstance(res, dict):
                res = {"warning": _kind + " 받은 문서가 찾던 회사 것인지 확인하라.", **res}
            return ToolResult.from_data(res)
        if name == "dart_get_section":
            from core.dart import document as _doc
            rc = args.get("rcpnos") or []
            if isinstance(rc, str):
                rc = [x.strip() for x in re.split(r"[,\s]+", rc) if x.strip()]
            if not rc:
                return ToolResult("오류: rcpnos(접수번호 배열)가 필요합니다", is_error=True)
            if not (args.get("code") or args.get("section")):
                return ToolResult("오류: code(절 코드) 또는 section(절 제목)이 필요합니다", is_error=True)
            from core.dart import kind_ids
            stop = kind_ids.all_kind(workspace, [str(x) for x in rc])
            if stop:
                return ToolResult.from_data(stop)
            try:
                requested = [str(x) for x in rc]
                batch = requested[:12]
                res = _doc.get_section_across(batch, Path(workspace), env=env,
                                              code=str(args.get("code") or ""),
                                              section=str(args.get("section") or ""),
                                              limit=min(int(args.get("limit") or 6000), max(800, DOC_INLINE // max(1, len(batch)))))
                failed = [{'rcpno': d['rcpno'], 'reason': d.get('error') or '해당 절을 찾지 못했습니다'}
                          for d in res['documents'] if not d.get('found')]
                res = dict(processed=batch, pending=requested[12:],
                           complete=not requested[12:] and not failed, failed=failed,
                           reason='한 번에 12건 처리. pending을 다음 요청의 rcpnos로 보내세요.' if requested[12:] else '', **res)
            except Exception as e:
                return ToolResult(f"오류: {type(e).__name__}: {e}", is_error=True)
            return ToolResult.from_data(res)
        if name == "dart_get_financials":
            from core.dart.financials import collect
            result = collect(workspace, args.get("corp_code", ""), args.get("years"),
                             report_code=args.get("report_code", "11011"),
                             fs_divs=args.get("fs_divs", ["CFS", "OFS"]), env=env, task_id=tid,
                             refresh=args.get("refresh", False),
                             cancelled=lambda: is_cancelled(tid) if tid else False)
            reuse.measure("OpenDART", result["cache_hits"], result["calls"])
            return ToolResult.from_data(result)
        if name == "dart_get_bond_issues":
            from core.dart.bonds import collect
            result = collect(workspace, args.get("corp_code", ""), args.get("bgn", ""),
                             args.get("end", ""), env=env, task_id=tid, refresh=args.get("refresh", False))
            hit = int(result["cache_hit"])
            reuse.measure("OpenDART", hit, 1-hit)
            return ToolResult.from_data(result)
        if name in ("law_search", "law_article", "law_cases"):
            from core.law import client as _law
            try:
                if name == "law_search":
                    return ToolResult.from_data(_law.search(str(args.get("query") or ""), args.get("limit") or 10,
                                                            str(args.get("kind") or "법령")))
                if name == "law_cases":
                    return ToolResult.from_data(_law.cases(str(args.get("kind") or ""), str(args.get("query") or ""),
                                                           str(args.get("id") or ""), args.get("limit") or 10,
                                                           str(args.get("where") or ""), args.get("offset") or 0))
                if args.get("find"):
                    return ToolResult.from_data(_law.find_articles(str(args.get("law") or ""), args.get("find")))
                return ToolResult.from_data(_law.article(str(args.get("law") or ""), args.get("articles") or ""))
            except _law.LawError as e:
                return ToolResult.from_data({"ok": False, "code": e.code, "error": str(e)})
            except Exception as e:
                return ToolResult(f"오류: {type(e).__name__}: {e}", is_error=True)
        if name == "naver_stock_info":
            from core.dart.tools import naver_stock_info
            return naver_stock_info(args.get("query", ""))
        if name == "krx_listings":
            from core.dart.tools import krx_listings
            return krx_listings(str(args.get("kind") or "신규상장"), str(args.get("bgn") or ""),
                                str(args.get("end") or ""), workspace=str(workspace), env=env)
        if name == "stock_price_series":
            from core.dart.tools import stock_price_series
            return stock_price_series(str(args.get("code", "")), str(args.get("start", "")), str(args.get("end", "")),
                                      workspace=str(workspace), out=str(args.get("out") or ""))
        if name == "evidence_export":
            from core import evidence as _ev
            receipts = args.get("receipts") or []
            if not isinstance(receipts, list):
                receipts = re.findall(r"\d{14}", str(receipts))
            issuer = str(args.get("issuer") or "")
            rows = []
            if receipts:
                for rc in receipts:
                    rows += _ev.query(receipt=str(rc), limit=200)
            elif issuer:
                rows = _ev.query(issuer=issuer, limit=200)
            else:
                return ToolResult.from_data({"ok": False, "reason": "receipts 또는 issuer 중 하나를 주세요"})
            seen = set()
            out_rows = []
            for r in rows:
                if r["id"] in seen:
                    continue
                seen.add(r["id"])
                out_rows.append({"receipt": r.get("receipt", ""), "issuer": r.get("issuer", ""), "field": r["field"],
                                 "value": r["value"], "unit": r.get("unit", ""), "period": r.get("period", ""),
                                 "locator": r.get("locator", ""), "status": r.get("status", ""),
                                 "source_id": r.get("source_id", ""), "observed": r.get("observed", "")})
            from core.fsatomic import write_text
            fname = Path(str(args.get("out") or "근거.json")).name
            write_text(Path(workspace) / fname, json.dumps({"facts": out_rows, "note": "extract_evidence·정형 수집이 저장한 값과 인용 위치 그대로. 의미 검증은 별도."}, ensure_ascii=False, indent=1))
            return ToolResult.from_data({"ok": True, "file": fname, "facts": len(out_rows), "receipts": sorted({r["receipt"] for r in out_rows})[:20]})
        if name in ("hwpx_inspect", "hwpx_fill"):
            from core import hwpx_form
            p, _miss = _doc_path(workspace, args.get("path", ""))
            if p is None:
                return ToolResult(_miss, is_error=True)
            try:
                if name == "hwpx_inspect":
                    table = args.get("table")
                    return ToolResult(hwpx_form.inspect(p, table=int(table) if str(table or "").strip().lstrip("-").isdigit() else None,
                                                        empty_only=str(args.get("empty_only")).lower() in ("true", "1")))
                def _list(v):
                    if isinstance(v, str) and v.strip():
                        v = json.loads(v)
                    return v if isinstance(v, list) else []
                g = _plan_gate_msg(workspace, tid)
                if g:
                    return ToolResult(g, is_error=True)
                out = _safe_path(workspace, str(args.get("out") or "").strip() or (p.stem + "_작성본.hwpx"))
                res = hwpx_form.fill(p, out, cells=_list(args.get("cells")), replace=_list(args.get("replace")),
                                     grow=str(args.get("grow")).lower() in ("true", "1"))
                if res.get("ok"):
                    res["file"] = out.relative_to(Path(workspace).resolve()).as_posix()
                return ToolResult(json.dumps(res, ensure_ascii=False), is_error=not res.get("ok"))
            except (hwpx_form.HwpxError, ValueError) as e:
                return ToolResult(f"오류: {e}", is_error=True)
        if name == "convert_doc":
            p = _safe_path(workspace, args.get("path", ""))
            if not p.is_file() or p.suffix.lower() not in (".dsd", ".ksd"):
                return ToolResult(f"오류: .dsd/.ksd 파일이 아님 — {args.get('path')}", is_error=True)
            out = p.with_suffix(".xlsx")
            if p.suffix.lower() == ".dsd":
                from core.codec import dsd_codec as _dc
                got = _dc.make_form_workbook(p.read_bytes(), p.name)
                wb = got[0] if isinstance(got, tuple) else got
            else:
                from core.codec import ksd_codec as _kc, ksd_form as _kf
                contents = _kc.read_contents(p.read_bytes())
                wb = _kc.facts_to_workbook(_kc.extract_facts(contents), None,
                                           form_code=p.stem.split("_")[0])
                _kf.write_unit_forms_sheet(wb, _kc.extract_unit_forms(contents))
            wb.save(out)
            names = ", ".join(wb.sheetnames[:12])
            return ToolResult(f"변환됨: {out.name} (시트 {len(wb.sheetnames)}개: {names})")
        if name == "search_forms":
            from server.api import search as _srch
            q = str(args.get("query") or "").strip()
            if not q:
                return ToolResult("query 가 비었다.", is_error=True)
            try:
                lim = max(1, min(int(args.get("limit") or 10), 30))
            except (TypeError, ValueError):
                lim = 10
            rows = _srch._forms(q, lim)[:lim]
            if not rows:
                return ToolResult(f"'{q}' 로 찾은 서식이 없다. 다른 말(부분 문자열)로 재시도하라.")
            out = [f"{r['kind']}:{r['code']} | {r['name']}"
                   + (f" | {r['business']}" if r.get("business") else "")
                   + ("" if r.get("held", True) else " | 미보유(등록 시 자동 취득 시도)")
                   for r in rows]
            return ToolResult(f"서식 {len(rows)}건:\n" + "\n".join(out))
        if name in {"work_messages", "send_work_message"}:
            from server import work_collaboration as collaboration
            try:
                current = collaboration.work(tid)
                if Path(current['dir']).resolve() != Path(workspace).resolve():
                    raise ValueError('현재 작업 폴더에서만 연결 도구를 사용할 수 있습니다.')
                if name == "work_messages":
                    return ToolResult.from_data(collaboration.describe(tid, float(args.get('before') or 0)))
                return ToolResult.from_data(collaboration.send(tid, str(args.get('peer') or ''), str(args.get('text') or ''), files=args.get('files'), immediate=args.get('mode')=='immediate'))
            except Exception as exc:
                return ToolResult(str(exc), is_error=True)
        if name == "set_work_document":
            from server.api.works import select_work_document
            try:
                return ToolResult.from_data(select_work_document(workspace, args.get("path", ""), tid))
            except Exception as exc:
                return ToolResult(str(exc), is_error=True)
        if name == "register_form":
            from server.api import works as _wk
            w = _wk.find_work_by_dir(workspace)
            if not w:
                return ToolResult("이 폴더에 연결된 작업이 없다 — 작업 폴더에서만 쓸 수 있다.", is_error=True)
            if w.get("document"):
                return (ToolResult("이미 문서가 있는 작업이다: "
                        + Path(w["document"]).name + " — 등록 불가.", is_error=True))
            code = str(args.get("code") or "").strip()
            kind = str(args.get("kind") or "dart").strip().lower()
            if not code:
                return ToolResult("code 가 비었다.", is_error=True)
            try:
                fname = _wk.seed_form_doc(w, code, kind)
            except Exception as e:
                return ToolResult(f"등록 실패: {getattr(e, 'detail', e)}", is_error=True)
            return ToolResult(f"등록됨: {fname} (엑셀 서식 포함). 이제 이 문서를 채워라.")
        if name == "dsd_inspect":
            from core.codec import dsd_direct
            p, _miss = _doc_path(workspace, args.get("path", ""))
            if p is None:
                return ToolResult(_miss, is_error=True)
            try:
                if p.suffix.lower() == ".ksd":
                    from core.codec import ksd_direct
                    res = ksd_direct.inspect(p.read_bytes(), what=str(args.get("what") or "all"),
                                             query=str(args.get("query") or ""), xfm_text=_ksd_xfm(p))
                else:
                    res = dsd_direct.inspect(p.read_bytes(), what=str(args.get("what") or "all"),
                                             query=str(args.get("query") or ""))
            except Exception as e:
                return ToolResult(f"오류: {type(e).__name__}: {e}", is_error=True)
            return ToolResult.from_data(res)
        if name == "run_automation":
            from core.automations import store as _au, runner as _ar
            from server.api.automations import _fill_secrets
            from core import settings_store as _ss
            want = str(args.get("name") or "").strip()
            if not want:
                rows = []
                for m in _au.list_all():
                    ps = [p_ for p_ in (m.get("params") or []) if not p_.get("secret") and p_.get("mode", "exposed") == "exposed"]
                    last = _au.last_run(m["name"]) or {}
                    rows.append({"name": m["name"], "summary": str(m.get("summary") or "")[:160],
                                 "params": {p_.get("key"): (m.get("defaults") or {}).get(p_.get("key"), "") for p_ in ps},
                                 "last_run": {k: last.get(k) for k in ("ts", "ok", "took") if k in last}})
                return ToolResult.from_data({"ok": True, "automations": rows,
                                             "note": "맞는 것이 있으면 name 과 params 로 돌린다. 없으면 내장 도구로 조사한다."})
            m = _au.load(want)
            if not m:
                return ToolResult.from_data({"ok": False, "reason": f"그런 자동 작업이 없다: {want}",
                                             "available": [x["name"] for x in _au.list_all()]})
            given = args.get("params") or {}
            if isinstance(given, str):
                try:
                    given = json.loads(given)
                except Exception:
                    given = {}
            allowed = {p_["key"] for p_ in m.get("params", []) if p_.get("mode", "exposed") == "exposed" and not p_.get("secret")}
            params = _fill_secrets(m, {**(m.get("defaults") or {}), **{k: v for k, v in dict(given).items() if k in allowed}})
            try:
                from core.config import Settings as _S
                res = _ar.run_for_agent(want, params, env=_ss.agent_env(_S.load().engine), parent_target=tid)
            except Exception as e:
                return ToolResult(f"오류: {type(e).__name__}: {e}", is_error=True)
            rec = res.get("run") or {}
            return ToolResult.from_data({"ok": bool(res.get("ok")), "reason": res.get("reason", ""),
                                         "workspace": str(_ar.workspace_of(m)), "files": (rec.get("files") or [])[:40],
                                         "stdout_tail": str(rec.get("stdout") or "")[-2000:], "stderr_tail": str(rec.get("stderr") or "")[-800:],
                                         "took": rec.get("took")})
        if name == "consult_expert":
            from server import expert as _ex
            return ToolResult(_ex.consult(str(args.get("question") or ""), tid=tid))
        if name == "financial_brief":
            from core.dart import brief as _brief
            kind = str(args.get("kind") or "손익계산서")
            from core.dart import statements as _st
            if kind not in _st.KINDS:
                return ToolResult(f"오류: kind 는 {', '.join(_st.KINDS)} 중 하나", is_error=True)
            nq = args.get("news_queries")
            nq = nq if isinstance(nq, list) else [x.strip() for x in re.split(r"[,\n]", str(nq or "")) if x.strip()]
            y = args.get("years") or 5
            try:
                yrs = len(y) if isinstance(y, list) else int(y)
            except (TypeError, ValueError):
                yrs = 5
            try:
                res = _brief.build(str(args.get("company") or ""), workspace, env=env, years=yrs, kind=kind,
                                   consolidated=str(args.get("consolidated")).lower() in ("true", "1", "연결"),
                                   news=str(args.get("news")).lower() not in ("false", "0", "no"),
                                   news_queries=nq or None)
            except Exception as e:
                return ToolResult(f"오류: {type(e).__name__}: {e}", is_error=True)
            return ToolResult.from_data(res)
        if name == "news_search":
            from core import news as _news
            def _list(v):
                return v if isinstance(v, list) else [x.strip() for x in re.split(r"[,\n]", str(v or "")) if x.strip()]
            res = _news.search(_list(args.get("queries")), must=_list(args.get("must")),
                               display=int(args.get("display") or 30), since=str(args.get("since") or ""),
                               until=str(args.get("until") or ""), workspace=workspace, out=str(args.get("out") or ""),
                               limit=int(args.get("limit") or 20))
            return ToolResult.from_data(res)
        if name == "document_tables":
            from core.forms import tables
            p, missing = _doc_path(workspace, args.get('path', ''))
            if p is None:
                return ToolResult(missing, is_error=True)
            return ToolResult.from_data(tables.collect(p, Path(workspace).resolve(), str(args.get('query') or '')))
        if name == "dart_statements":
            from core.dart import statements as _st
            rc = args.get("rcpnos") or []
            if isinstance(rc, str):
                rc = [x for x in re.split(r"[,\s]+", rc) if x]
            if not rc:
                return ToolResult("오류: rcpnos(접수번호 배열)가 필요합니다", is_error=True)
            kind = str(args.get("kind") or "손익계산서")
            if kind not in _st.KINDS:
                return ToolResult(f"오류: kind 는 {', '.join(_st.KINDS)} 중 하나", is_error=True)
            cons = str(args.get("consolidated")).lower() in ("true", "1", "연결")
            try:
                return ToolResult.from_data(_st.collect([str(x) for x in rc][:20], Path(workspace), env=env, kind=kind,
                                                        consolidated=cons, out=str(args.get("out") or "")))
            except Exception as e:
                return ToolResult(f"오류: {type(e).__name__}: {e}", is_error=True)
        if name in ("form_map", "form_note"):
            from core.forms import form_map as _fm
            p, _miss = _doc_path(workspace, args.get("path", ""))
            if p is None:
                return ToolResult(_miss, is_error=True)
            try:
                text = _fm.text_of(p)
                if name == "form_note":
                    code = _fm.doc_code_of(text)
                    hit = _fm.add_note(code, args.get("item", ""), args.get("where", ""), args.get("note", ""), tid)
                    return ToolResult.from_data({"ok": True, "form": code, "note": hit})
                form_text = None
                if "<COMMENT" not in text:
                    try:
                        from server.api import forms as _forms
                        blob, _ver = _forms._dart_dsd_bytes(_fm.doc_code_of(text))
                        form_text = _fm.text_of_bytes(blob)
                    except Exception:
                        form_text = None
                return ToolResult.from_data(_fm.lookup(text, str(args.get("query") or ""), form_text=form_text))
            except Exception as e:
                return ToolResult(f"오류: {type(e).__name__}: {e}", is_error=True)
        if name == "dsd_readiness":
            from core.codec import dsd_checks
            p, _miss = _doc_path(workspace, args.get("path", ""))
            if p is None:
                return ToolResult(_miss, is_error=True)
            try:
                return ToolResult.from_data(dsd_checks.readiness(p))
            except Exception as e:
                return ToolResult(f"오류: {type(e).__name__}: {e}", is_error=True)
        if name == "dsd_add_image":
            g = _plan_gate_msg(workspace, tid)
            if g:
                return ToolResult(g, is_error=True)
            from core.codec import dsd_direct
            p = _safe_path(workspace, args.get("path", ""))
            ip = _safe_path(workspace, args.get("image", ""))
            if not p.is_file():
                return ToolResult(f"오류: 파일 없음 — {args.get('path')}", is_error=True)
            if not ip.is_file():
                return ToolResult(f"오류: 이미지 파일 없음 — {args.get('image')}", is_error=True)
            ch = {"kind": "image", "name": ip.name, "data": ip.read_bytes(),
                  "caption": args.get("caption") or ""}
            if args.get("after_para") not in (None, ""):
                ch["after_para"] = int(args["after_para"])
            elif args.get("after_text"):
                ch["after_text"] = str(args["after_text"])
            else:
                return ToolResult("오류: after_text 또는 after_para 가 필요합니다", is_error=True)
            if args.get("width"):
                ch["width"] = int(args["width"])
            try:
                res = dsd_direct.apply(p, [ch], expect_sha256=str(args.get("sha256") or "") or None)
            except Exception as e:
                return ToolResult(f"오류: {type(e).__name__}: {e}", is_error=True)
            return ToolResult.from_data(res)
        if name == "dsd_rollover":
            from core.codec import dsd_direct, dsd_rollover
            p, _miss = _doc_path(workspace, args.get("path", ""))
            if p is None:
                return ToolResult(_miss, is_error=True)
            do_apply = args.get("apply") is True
            if do_apply:
                g = _plan_gate_msg(workspace, tid)
                if g:
                    return ToolResult(g, is_error=True)
            try:
                raw = p.read_bytes()
                info, text, enc = dsd_direct._load(raw)
                insp = dsd_direct.inspect(raw, what="fields")
                side = p.with_name(f".{p.stem}.rollover.json")
                saved = json.loads(side.read_text(encoding="utf-8")) if side.is_file() else {}
                if saved.get("applied_groups"):
                    if saved.get("applied_sha256") != insp["sha256"]:
                        return ToolResult("이월 적용 뒤 문서가 변경되었습니다. 저장된 이월 기록과 dsd_readiness를 확인하세요. 같은 파일에 회차 이월을 다시 적용하지 않습니다.", is_error=True)
                    prop = saved
                else:
                    if saved and saved.get("source_sha256") != insp["sha256"]:
                        return ToolResult("저장된 이월 제안의 원본과 현재 문서를 대조할 수 없습니다. 기록을 보존하고 문서를 먼저 확인하세요. 다음 회차 준비는 원본의 새 사본에서 시작하세요.", is_error=True)
                    prop = dsd_rollover.propose(text, insp["fields"], doc_code=insp.get("doc_code") or "",
                                                delta=int(args.get("delta") or 1))
                    prop["source_sha256"] = insp["sha256"]
            except Exception as e:
                return ToolResult(f"오류: {type(e).__name__}: {e}", is_error=True)
            want = args.get("groups") or \
                   list(dsd_rollover.DEFAULT_GROUPS)
            if isinstance(want, str):
                want = [x.strip() for x in want.split(",") if x.strip()]
            if set(want) - set(prop["groups"]):
                return ToolResult("알 수 없는 이월 묶음: " + ", ".join(sorted(set(want) - set(prop["groups"]))), is_error=True)
            if do_apply and prop.get("applied_groups") and set(want) & {"year_texts", "year_texts_old", "date_fields"}:
                return ToolResult("전체 날짜 치환은 이월 최초 적용 전에 검토하세요. 이미 옮긴 기간을 다시 바꿀 수 있어 추가 적용하지 않습니다.", is_error=True)
            try:
                side.write_text(json.dumps(prop, ensure_ascii=False, indent=1), encoding="utf-8")
            except Exception:
                pass
            try:
                from core.forms import version as _fv
                fv = _fv.compare(text, insp.get("doc_code") or "")
            except Exception:
                fv = None
            if fv and not fv.get("same") and not any(r.get("table") == -2 for r in prop["review"]):
                prop["review"].insert(0, {"table": -2, "reason": _fv.agent_hint(fv), "head": []})
            summary = {"sha256": insp["sha256"], "fiscal": prop["fiscal"], "fiscal_new": prop["fiscal_new"],
                       "year": prop["year"], "year_new": prop["year_new"], "stats": prop["stats"],
                       "form_version": fv,
                       "groups_default": want,
                       "samples": {k: v[:3] for k, v in prop["groups"].items()},
                       "review": prop["review"][:80], "review_n": len(prop["review"]),
                       "proposal_file": side.name}
            if not do_apply:
                summary["applied_groups"] = prop.get("applied_groups", [])
                summary["pending_groups"] = prop.get("pending_groups", [])
                return ToolResult.from_data(summary)
            want = [k for k in want if k not in prop.get("applied_groups", [])]
            if not want:
                return ToolResult("선택한 이월 묶음은 이미 적용했습니다. dsd_readiness로 남은 항목을 확인하세요.", is_error=True)
            changes = dsd_rollover.flatten(prop, want)
            try:
                res = dsd_direct.apply(p, changes, expect_sha256=str(args.get("sha256") or "") or None)
            except Exception as e:
                return ToolResult(f"오류: {type(e).__name__}: {e}", is_error=True)
            res["groups_applied"] = want
            res["review"] = prop["review"][:25]
            if res.get("ok"):
                prop["applied_groups"] = list(dict.fromkeys(prop.get("applied_groups", []) + want))
                prop["applied_sha256"] = res["sha256"]
                prop["pending_groups"] = [k for k in dsd_rollover.DEFAULT_GROUPS if k not in prop["applied_groups"] and prop["groups"].get(k)]
                side.write_text(json.dumps(prop, ensure_ascii=False, indent=1), encoding="utf-8")
                res["pending_groups"] = prop["pending_groups"]
                from server.api import works as _wk
                w = _wk.find_work_by_dir(workspace)
                if w:
                    try:
                        res["work_document"] = _wk.select_work_document(workspace, str(p), w["tid"])
                    except Exception as exc:
                        res["selection_error"] = str(exc)
            return ToolResult.from_data(res)
        if name == "dsd_edit":
            g = _plan_gate_msg(workspace, tid)
            if g:
                return ToolResult(g, is_error=True)
            from core.codec import dsd_direct
            p, _miss = _doc_path(workspace, args.get("path", ""))
            if p is None:
                return ToolResult(_miss, is_error=True)
            raw_ch = args.get("changes")
            try:
                changes = raw_ch or []
            except Exception as e:
                return ToolResult(f"오류: changes 가 JSON 배열이 아닙니다 — {e}", is_error=True)
            if not isinstance(changes, list):
                return ToolResult("오류: changes 는 배열이어야 합니다", is_error=True)
            if not str(args.get("sha256") or "").strip():
                return ToolResult("오류: 한 번 inspect한 문서의 sha256을 넣어 일괄 적용하세요", is_error=True)
            if p.suffix.lower() == ".ksd":
                from core.codec import ksd_direct
                try:
                    res = ksd_direct.apply(p, changes, expect_sha256=str(args.get("sha256") or "") or None,
                                           xfm_text=_ksd_xfm(p))
                    if res.get("ok") and res.get("applied"):
                        from server.api.works import ensure_paired_excel
                        pair = ensure_paired_excel(p)
                        res["pair_excel"] = pair.name if pair else ""
                except Exception as e:
                    return ToolResult(f"오류: {type(e).__name__}: {e}", is_error=True)
                return ToolResult.from_data(res)
            prepared = []
            for change in changes:
                if not isinstance(change, dict):
                    return ToolResult("오류: 각 변경은 객체여야 합니다", is_error=True)
                ch = dict(change)
                if ch.get("kind") == "image":
                    ip = _safe_path(workspace, ch.pop("image", ""))
                    ch.update(name=ip.name, data=ip.read_bytes())
                prepared.append(ch)
            changes = prepared
            mapping, loader = None, None
            try:
                mp = Path(workspace) / "mapping.json"
                if mp.is_file():
                    mapping = json.loads(mp.read_text(encoding="utf-8"))
                    from server.api.reconcile import _loader as loader
            except Exception:
                mapping, loader = None, None
            try:
                res = dsd_direct.apply(p, changes, expect_sha256=str(args.get("sha256") or "") or None,
                                       mapping=mapping, loader=loader,
                                       strict_backdata=args.get("strict") is True)
            except Exception as e:
                return ToolResult(f"오류: {type(e).__name__}: {e}", is_error=True)
            return ToolResult.from_data(res)
        if name == "submit_plan":
            from server import plan_gate
            k = plan_gate.key_of(tid, workspace)
            args = plan_gate.repair_args(args)
            bad = plan_gate.machine_check(args, plan_gate.question_of(k))
            extra = plan_gate.unrequested_files(args, plan_gate.question_of(k))
            if extra:
                bad.append(f"사용자가 파일을 요청하지 않았다 — {', '.join(extra)} 는 빼고 내용은 답변으로 제시하라"
                           "(도구가 저절로 남기는 CSV·근거.json 은 그대로)")
            if bad:
                return ToolResult("반려(기계 검사):\n- " + "\n- ".join(bad), is_error=True)
            plan_text = "\n".join(f"{plan_gate.FIELD_KO[f]}: {args.get(f) or ''}"
                                  for f in plan_gate.FIELDS)
            hint = plan_gate.required_hint(plan_text)
            if hint:
                plan_text += "\n" + hint
            if args.get("steps"):
                plan_text += "\n실행 단계: " + json.dumps(args["steps"], ensure_ascii=False)
            light = plan_gate.light(k, args) and not plan_gate.attempted(k)
            if light:
                ok, note = True, "기계 검사 — 작은 자료 작업이라 감리 생략"
            elif plan_gate.bump(k) > plan_gate.MAX_ROUNDS:
                return ToolResult("계획 반려가 반복되어 수집을 보류했습니다. 재제출을 중단하고 미해결 조건과 확인된 범위를 보고하세요.", is_error=True)
            else:
                ok, note = plan_gate.judge(plan_text, tid=tid, question=plan_gate.question_of(k), key=k)
            if ok:
                plan_gate.save_plan(workspace, args, tid)
                plan_gate.approve(k)
                if args.get("steps"):
                    from server import expert
                    plan = {"단계": [{"유형": "도구", "도구": step["tool"], "인자": step["args"]}
                                   for step in args["steps"]]}
                    plan_text += expert.execute_prefix(plan, workspace, tid, env.get("KINDART_ENGINE", ""), env=env)
                return ToolResult(f"승인 — 계획대로 진행하라. ({note})\n{plan_text}")
            if note.startswith("보류"):
                plan_gate.unbump(k)
                return (ToolResult(f"보류(감리 불가):\n{note}\n\n같은 계획을 잠시 후 submit_plan 으로 "
                        "다시 제출하라. 계획 승인 없이 편집·저장 도구를 쓰지 마라.", is_error=True))
            return ToolResult(f"반려(감리):\n{note}\n\n사유를 반영해 submit_plan 을 다시 제출하라.", is_error=True)
        if name == "use_skill":
            from core.skills import store as _sk
            from core import knowledge_history as kh
            want = args.get("name", "")
            s = _sk.get(want)
            if not s:
                from server.agent_skills import get_agent_skill, list_agent_skills
                a = get_agent_skill(want)
                if a:
                    kh.use("agent",want,a["body"],tid)
                    extra = ""
                    if a["extras"]:
                        extra = ("\n\n[딸린 파일 — 워크스페이스 .claude/skills/"
                                 f"{want}/ 아래] " + ", ".join(a["extras"][:20]))
                    return (ToolResult(f"[스킬: {want}]\n{a['body']}" + extra))
                have = ", ".join(
                    [x["name"] for x in _sk.list_skills()]
                    + [x["name"] for x in list_agent_skills()]) or "(없음)"
                return ToolResult(f"'{want}' 스킬이 없다. 가진 스킬: {have}", is_error=True)
            if s.get("bundled"):
                kh.use("agent",s["name"],s.get("body",""),tid)
            else:
                kh.use("skill",s["name"],kh.read("skill",s["name"]),tid)
            _sk.bump_use(s["name"])
            return ToolResult(f"[스킬: {s['name']}]\n{s.get('body') or ''}")
        if name == "form_deadline":
            from core.knowledge import deadlines as _dl
            hits = _dl.for_code(args.get("code", ""))
            if not hits:
                return (ToolResult("보유 자료에 이 서식의 기한 문구가 없다 — 추측하지 말고 "
                        "자료에 없다고 답할 것."))
            return ToolResult("\n\n".join(f"[출처: {h['source']}]\n{h['text']}"
                                for h in hits))
        if name == "guide_bundle":
            from core.knowledge.bundle import collect
            return ToolResult.from_data(collect(workspace, args.get("queries"), code=str(args.get("code") or "")))
        if name == "search_guide":
            from core.knowledge import store as _ks
            hits = _ks.search(args.get("query", ""), limit=5,
                              code=str(args.get("code") or ""))
            if not hits:
                return (ToolResult("보유 자료에 없음 — 해당 내용을 담은 작성안내를 찾지 못했다. "
                        "추측하지 말고 자료가 없다고 답할 것."))
            return ToolResult("\n\n".join(
                f"[출처: {h['source']}]\n{h['text']}" for h in hits))
        return ToolResult(f"오류: 알 수 없는 도구 — {name}", is_error=True)
    except subprocess.TimeoutExpired:
        return ToolResult(f"오류: 명령 {CMD_TIMEOUT}s 초과", is_error=True)
    except Exception as e:
        return ToolResult(f"오류: {type(e).__name__}: {e}", is_error=True)


from core.agent_policy import BASE_POLICY, DOCUMENT_POLICY
KINDART_SYSTEM_PROMPT = BASE_POLICY + DOCUMENT_POLICY


def _find_agents_md(workspace: Path) -> str:
    cur = workspace.resolve()
    for _ in range(5):
        f = cur / "AGENTS.md"
        if f.is_file():
            body = f.read_text(encoding="utf-8", errors="replace")
            return re.sub(r'<!-- KINDart runtime policy -->.*?<!-- /KINDart runtime policy -->', '', body, flags=re.S)
        if cur.parent == cur:
            break
        cur = cur.parent
    return ""


RETRY_STATUS = {408, 429, 500, 502, 503, 504}
RETRY_MAX = 3
RETRY_BASE_SLEEP = 2.0
RETRY_MAX_429 = 5

_STATUS_MSG = {
    400: "LLM공급자가 요청을 거절했습니다(형식 오류) — 괄호 안 사유를 보세요. 모델 이름이 틀려도 이 오류입니다.",
    401: "인증 실패 — API 키가 올바른지 환경설정에서 확인하세요.",
    403: "권한 없음 — 이 API 키로는 해당 모델을 쓸 수 없습니다.",
    404: "모델을 찾을 수 없습니다 — 환경설정에서 모델을 다시 고르세요.",
    408: "LLM공급자 응답 시간 초과 — 잠시 후 다시 시도하세요.",
    429: "요청 한도 초과 — 잠시 후 다시 시도하거나 요금제를 확인하세요.",
    500: "LLM공급자 내부 오류 — 잠시 후 다시 시도하세요.",
    502: "LLM공급자 게이트웨이 오류 — 잠시 후 다시 시도하세요.",
    503: "LLM공급자 과부하로 지금은 응답할 수 없습니다 — 잠시 후 다시 시도하세요."
         " 계속되면 환경설정에서 다른 모델을 선택해 보세요.",
    504: "LLM공급자 응답 시간 초과 — 잠시 후 다시 시도하세요.",
}


def _friendly_http_error(e, engine: str, model: str, tried: int) -> str:
    code = e.response.status_code
    base = _STATUS_MSG.get(code, f"LLM공급자 오류(HTTP {code})")
    retried = f" (자동 재시도 {tried}회 후 실패)" if tried else ""
    detail = ""
    try:
        d = e.response.json()
        msg = (d.get("error") or {}).get("message") or d.get("message") or ""
        if msg:
            detail = f" [{str(msg)[:120]}]"
    except Exception:
        pass
    return f"{base}{retried} · {engine}/{model}{detail}"


def _retry_sleep(resp, attempt: int) -> float:
    if resp is not None and resp.status_code == 429:
        ra = (resp.headers.get("retry-after") or "").strip()
        try:
            if ra:
                return min(120.0, max(1.0, float(ra)))
        except ValueError:
            pass
        return min(120.0, 20.0 * (attempt + 1))
    return RETRY_BASE_SLEEP * (2 ** attempt)


def _retry_cap(resp) -> int:
    return RETRY_MAX_429 if (resp is not None and resp.status_code == 429) else RETRY_MAX


def _request_with_retry(client, method: str, url: str, **kw):
    last = None
    for attempt in range(RETRY_MAX_429 + 1):
        try:
            r = client.request(method, url, **kw)
            if r.status_code in RETRY_STATUS and attempt < _retry_cap(r):
                time.sleep(_retry_sleep(r, attempt))
                last = httpx.HTTPStatusError("retry", request=r.request, response=r)
                continue
            r.raise_for_status()
            return r, attempt
        except (httpx.TimeoutException, httpx.TransportError) as e:
            last = e
            if attempt >= RETRY_MAX:
                break
            time.sleep(RETRY_BASE_SLEEP * (2 ** attempt))
        except httpx.HTTPStatusError as e:
            if e.response.status_code in RETRY_STATUS and attempt < _retry_cap(e.response):
                last = e
                time.sleep(_retry_sleep(e.response, attempt))
                continue
            raise
    if last:
        raise last
    raise RuntimeError("요청 실패")


OPENAI_STYLE = {"openai", "solar", "ollama"}

BASE_URLS = {
    "openai": "https://api.openai.com/v1",
    "solar": "https://api.upstage.ai/v1",
    "ollama": "http://127.0.0.1:11434/v1",
}

NO_KEY = {"ollama"}


def is_openai_style(engine: str) -> bool:
    return str(engine or "").lower() in OPENAI_STYLE


def needs_key(engine: str) -> bool:
    from server.adapters.agent.engines import CLI_ONLY
    e = str(engine or "").lower()
    return e not in NO_KEY and e not in CLI_ONLY


def base_url(engine: str) -> str:
    e = str(engine or "").lower()
    return os.environ.get(f"KINDART_{e.upper()}_BASE_URL") or BASE_URLS.get(e, "")


def _local_context_limit(client, model):
    from urllib.parse import urlsplit
    url = urlsplit(base_url("ollama"))
    if url.hostname not in {"127.0.0.1", "localhost", "::1"} or url.path.rstrip("/") != "/v1":
        return None
    try:
        response = client.get(f"{url.scheme}://{url.netloc}/api/ps", timeout=2)
        response.raise_for_status()
        for item in response.json().get("models", []):
            if item.get("name") in {model, model + ":latest"}:
                limit = item.get("context_length")
                if type(limit) is int and limit > 0:
                    return limit
    except (httpx.HTTPError, ValueError, AttributeError, TypeError):
        return None
    return None


def _check_local_context(client, model, body=None, usage=None):
    from core.agent_context import estimated_tokens
    limit = _local_context_limit(client, model)
    if not limit:
        return
    size = usage if usage is not None else estimated_tokens(body)
    if size >= limit:
        raise ValueError(f"로컬 모델의 입력 한도({limit:,}토큰)에 도달할 수 있어 실행을 중단했습니다. "
                         "자료 범위를 줄이거나 더 긴 문맥을 지원하는 모델로 다시 시도하세요.")


def ask_once(engine: str, api_key: str, model: str, prompt: str,
             timeout: int | None = 120, tid: str = "",
             meta: dict | None = None, on_text=None, *, json_only=False) -> str:
    e = str(engine or "").lower()
    from server.adapters.agent.engines import CLI_ONLY
    if e in CLI_ONLY:
        return _ask_cli(e, model, prompt, timeout, tid, meta, on_text)
    try:
        return _ask_http(e, api_key, model, prompt, timeout, tid, meta, json_only=json_only)
    except httpx.TransportError as ex:
        where = base_url(e) if is_openai_style(e) else e
        hint = ("Ollama 가 꺼져 있습니다 — Ollama 를 실행(ollama serve)하고 다시 "
                "시도하세요." if e == "ollama"
                else "네트워크와 주소를 확인하세요.")
        raise RuntimeError(f"{e} 에 연결하지 못했습니다({where}). {hint} "
                           f"환경설정의 [지금 확인]으로 미리 점검할 수 있습니다.") from ex


def _ask_http(e: str, api_key: str, model: str, prompt: str,
              timeout: int | None, tid: str, meta: dict | None, *, json_only=False):
    with httpx.Client(timeout=timeout) as c:
        if e == "anthropic":
            r, _ = _request_with_retry(
                c, "POST", "https://api.anthropic.com/v1/messages",
                headers={"x-api-key": api_key, "anthropic-version": "2023-06-01",
                         "content-type": "application/json"},
                json={"model": model, "max_tokens": 4096,
                      "messages": [{"role": "user", "content": prompt}]})
            data = r.json()
            out = "".join(b.get("text", "") for b in (data.get("content") or [])
                          if b.get("type") == "text")
        elif e == "gemini":
            url = ("https://generativelanguage.googleapis.com/v1beta/models/"
                   f"{model}:generateContent")
            r, _ = _request_with_retry(
                c, "POST", url, headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
                json={"contents": [{"role": "user", "parts": [{"text": prompt}]}]})
            data = r.json()
            cand = (data.get("candidates") or [{}])[0]
            out = "".join(p.get("text", "")
                          for p in ((cand.get("content") or {}).get("parts") or []))
        elif is_openai_style(e):
            h = {"Content-Type": "application/json"}
            if api_key:
                h["Authorization"] = f"Bearer {api_key}"
            if e == "ollama":
                _check_local_context(c, model, body=prompt)
            r, _ = _request_with_retry(
                c, "POST", base_url(e).rstrip("/") + "/chat/completions", headers=h,
                json={"model": model, "messages": [{"role": "user", "content": prompt}],
                      **({"temperature": 0, "max_tokens": 2048}
                         if e == "ollama" and json_only else {})})
            data = r.json()
            if e == "ollama":
                _check_local_context(c, model, usage=extract_usage(e, data)[0])
            out = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        else:
            raise ValueError(f"미지원 엔진: {e}")
    try:
        from server.api.usage import record_usage
        ti, to = extract_usage(e, data)
        from .protocol import cache_usage
        record_usage(tid or "skill-review", e, model, ti, to, **cache_usage(e, data))
        if meta is not None:
            meta.update({"in": ti, "out": to, "model": model, **cache_usage(e, data)})
    except Exception:
        pass
    return out or ""


ASK_PROCS: dict = {}

ASK_TOTAL_CAP = 900


def _stream_flags(engine: str, cmd: list[str]) -> list[str]:
    cmd = list(cmd)
    if engine in {"claude_code", "anthropic"} and "--output-format" in cmd:
        cmd[cmd.index("--output-format") + 1] = "stream-json"
        cmd += ["--verbose", "--include-partial-messages"]
    return cmd


def cancel_ask(tid: str) -> bool:
    tid = str(tid)
    keys = [k for k in list(ASK_PROCS) if k == tid or k.endswith(":" + tid)]
    for k in keys:
        try:
            ASK_PROCS[k].kill()
        except Exception:
            pass
    return bool(keys)


def _text_delta(line: str):
    if '"stream_event"' not in line[:60]:
        return None
    try:
        d = json.loads(line)
    except ValueError:
        return None
    e = d.get("event") or {}
    if e.get("type") == "content_block_delta" and (e.get("delta") or {}).get("type") == "text_delta":
        return str(e["delta"].get("text") or "")
    return None


def _ask_cli(engine: str, model: str, prompt: str, timeout: int | None,
             tid: str, meta: dict | None = None, on_text=None) -> str:
    import subprocess as _sp
    import tempfile as _tf

    from core import settings_store as ss
    from server.adapters.agent import engines as eng
    exe = eng.resolve_cli(eng.CLI_BIN.get(engine, engine))
    if not exe:
        raise RuntimeError(f"{eng.CLI_BIN.get(engine, engine)} 가 설치돼 있지 않습니다. "
                           "환경설정 → AI 에이전트에서 [설치]를 누른 뒤 다시 시도하세요.")
    cmd, stdin = eng.cli_prompt(engine, eng.cli_cmd(engine, model), prompt)
    cmd[0] = exe
    if engine == "claude_code":
        cmd += ["--tools", "", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}']
    cmd = _stream_flags(engine, cmd)
    env = {**os.environ, **ss.agent_env(engine)}
    with _tf.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        p = _sp.Popen(cmd, stdout=_sp.PIPE, stderr=_sp.PIPE,
                      stdin=_sp.PIPE if stdin is not None else _sp.DEVNULL,
                      text=True, encoding="utf-8", errors="replace", cwd=d, env=env)
        if tid:
            ASK_PROCS[str(tid)] = p
            from core import execution
            if execution.cancelled():
                p.kill()
        acc: list[str] = []
        last_push = [0.0]

        def _on_line(line: str) -> None:
            piece = _text_delta(line)
            if piece is None:
                return
            acc.append(piece)
            now = time.monotonic()
            if now - last_push[0] >= 0.8:
                last_push[0] = now
                on_text("".join(acc))
        try:
            so, se, why = _communicate_stall(p, stdin, timeout, _on_line if on_text else None)
        finally:
            if tid:
                ASK_PROCS.pop(str(tid), None)
    if why:
        raise RuntimeError(why)
    if p.returncode == -9:
        raise RuntimeError("중단했습니다")
    if on_text and acc:
        try:
            on_text("".join(acc))
        except Exception:
            pass
    ok, out = eng.ENGINE_PARSERS[engine](so)
    if not ok:
        why = (out or "").strip() or (se or "").strip()
        first = why.splitlines()[0][:200] if why else "CLI 가 답하지 않았습니다"
        raise RuntimeError(first)
    try:
        from server.api.usage import record_usage
        ti, to = eng.cli_usage(engine, so)
        record_usage(tid or "skill-review", engine, model or "cli", ti, to)
        if meta is not None:
            meta.update({"in": ti, "out": to, "model": model or "cli"})
    except Exception:
        pass
    return out


def _communicate_stall(p, stdin, stall: float | None, on_line=None) -> tuple[str, str, str]:
    import threading as _th
    import time as _time
    out: list[str] = []
    err: list[str] = []
    last = [_time.monotonic()]

    def pump(stream, sink, touch):
        try:
            for line in iter(stream.readline, ""):
                sink.append(line)
                if touch:
                    last[0] = _time.monotonic()
                    if on_line is not None:
                        try:
                            on_line(line)
                        except Exception:
                            pass
        except (ValueError, OSError):
            pass

    t_out = _th.Thread(target=pump, args=(p.stdout, out, True), daemon=True)
    t_err = _th.Thread(target=pump, args=(p.stderr, err, False), daemon=True)
    t_out.start()
    t_err.start()
    if stdin is not None:
        try:
            p.stdin.write(stdin)
            p.stdin.close()
        except (BrokenPipeError, OSError):
            pass
    t0 = _time.monotonic()
    why = ""
    while p.poll() is None:
        now = _time.monotonic()
        if stall is not None and now - last[0] > stall:
            why = (f"{int(stall)}초 동안 진행이 없어 멈췄습니다. 구독 한도이거나 로그인이 풀렸을 수 "
                   "있습니다. 환경설정의 [지금 확인]으로 점검하세요.")
        elif stall is not None and now - t0 > ASK_TOTAL_CAP:
            why = f"{ASK_TOTAL_CAP // 60}분을 넘겨 멈췄습니다. 요청을 나누어 다시 시도하세요."
        if why:
            p.kill()
            break
        _time.sleep(0.2)
    p.wait()
    t_out.join(timeout=5)
    t_err.join(timeout=5)
    for stream in (p.stdout, p.stderr):
        try:
            stream and stream.close()
        except Exception:
            pass
    return "".join(out), "".join(err), why


def extract_usage(engine: str, data: dict) -> tuple[int, int]:
    d = data or {}
    if str(engine).lower() == "gemini":
        u = d.get("usageMetadata") or {}
        return int(u.get("promptTokenCount") or 0), (int(u.get("candidatesTokenCount") or 0)
                                                    + int(u.get("thoughtsTokenCount") or 0))
    u = d.get("usage") or {}
    if is_openai_style(engine):
        return int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0)
    return (int(u.get("input_tokens") or 0) + int(u.get("cache_read_input_tokens") or 0)
            + int(u.get("cache_creation_input_tokens") or 0)), int(u.get("output_tokens") or 0)


def _compact_rounds(engine, rounds, prompt, archive_path):
    from . import protocol
    from core.fsatomic import write_text
    count = len(rounds)
    write_text(archive_path, json.dumps(rounds, ensure_ascii=False))
    rounds[:] = [[protocol.user(engine, CONTEXT_RESUME_NOTE + "\n[현재 요청]\n" + prompt)]]
    return count


_ORDER_400 = ("function call turn", "function response turn", "must alternate", "roles must alternate",
              "tool_use_id", "tool_call_id", "messages with role 'tool' must be a response")


class DirectApiRunner:
    def __init__(self, engine: str, api_key: str, timeout: int = 600,
                 log_dir: str | Path | None = None, env: dict | None = None,
                 model: str = "", on_progress=None, tid: str = "",
                 role: str = DEFAULT_ROLE):
        self.on_progress = on_progress
        from .engines import resolve_model
        self.engine = engine
        self.model = resolve_model(engine, model)
        self.api_key = api_key
        self.timeout = timeout
        self.http_timeout = httpx.Timeout(300.0, connect=30.0)
        self.log_dir = Path(log_dir) if log_dir else None
        self.env = dict(env or {})
        self.tid = str(tid or "")
        self.role = str(role or DEFAULT_ROLE)

    def fire(self, job: AgentJob) -> FireResult:
        workspace = Path(job.workspace)
        workspace.mkdir(parents=True, exist_ok=True)
        clear_cancel(self.tid)
        from server.agent_skills import plant_skills
        plant_skills(workspace)
        system_md = _find_agents_md(workspace)
        from core.knowledge_history import use
        use("base","API 사용자 지침",system_md,job.tid)
        today = time.strftime("%Y-%m-%d (%A)")
        try:
            from core.skills import store as _sk
            skill_md = _sk.index_prompt(job.question)
        except Exception:
            skill_md = ""
        try:
            from server.agent_skills import agent_skill_index
            ai = agent_skill_index(job.question)
            skill_md = (skill_md + "\n\n" + ai).strip() if ai else skill_md
        except Exception:
            pass
        role_text = role_prompt(self.role)
        system = (BASE_POLICY + ("\n\n" + job.policy if job.policy else "\n\n" + DOCUMENT_POLICY)
                  + ("" if role_text in (job.instructions or "") else "\n\n" + role_text)
                  + ("\n\n" + skill_md if skill_md else "")
                  + ("\n\n" + system_md if system_md else ""))
        prompt = (f"[현재 날짜] 오늘은 {today} 이다. 조회 결과는 이 기준으로 판단하라.\n\n"
                  + job.instructions + (f"\n\n[이전 작업 요약]\n{job.context}" if job.context else ""))
        started_at = time.perf_counter()
        log_lines: list[str] = _LiveLog()
        log_path = None
        if self.log_dir:
            self.log_dir.mkdir(parents=True, exist_ok=True)
            log_path = self.log_dir / f"{job.tid}_{time.strftime('%Y%m%d%H%M%S') + '_' + __import__('uuid').uuid4().hex[:8]}.log"
            from core import execution
            execution.attach_log(log_path)
            log_lines.attach(log_path)
        from .local import _app_version
        log_lines.append(f"[실행] {time.strftime('%Y-%m-%d %H:%M:%S')} · 엔진 {self.engine} · 모델 {self.model} · KINDart {_app_version()}")
        log_lines.append(f"[시작_epoch] {time.time()}")
        try:
            if self.engine in {"anthropic", "gemini"} or is_openai_style(self.engine):
                ok, summary = self._loop(workspace, system, prompt, log_lines)
            else:
                return FireResult(False, reason=f"DirectApiRunner 미지원 엔진: {self.engine}")
        except httpx.HTTPStatusError as e:
            log_lines.append(f"HTTP {e.response.status_code}: {e.response.text[:800]}")
            ok, summary = False, _friendly_http_error(e, self.engine, self.model, RETRY_MAX)
        except (httpx.TimeoutException, httpx.TransportError) as e:
            log_lines.append(f"{type(e).__name__}: {e}")
            ok, summary = False, ("LLM공급자에 연결하지 못했습니다 — 네트워크를 확인하고 "
                                  f"잠시 후 다시 시도하세요. ({type(e).__name__})")
        except httpx.HTTPError as e:
            log_lines.append(f"{type(e).__name__}: {e}")
            ok, summary = False, f"통신 오류 — 잠시 후 다시 시도하세요. ({type(e).__name__})"
        except Exception as e:
            ok, summary = False, f"{type(e).__name__}: {e}"
        from core.task_state import TaskState
        TaskState(workspace, self.tid, request=prompt).finish(ok, summary)
        log_lines.append(f"[종료] 코드 {0 if ok else 1} · {time.perf_counter() - started_at:.1f}초")
        if log_path:
            fh = getattr(log_lines, "_fh", None)
            if fh:
                try:
                    fh.close()
                except Exception:
                    pass
            else:
                log_path.write_text("\n".join(log_lines), encoding="utf-8")
        if not ok:
            return FireResult(False, reason=summary, log_path=str(log_path) if log_path else None)
        return FireResult(True, log_path=str(log_path) if log_path else None, summary=summary)


    def _note_usage(self, data: dict) -> None:
        try:
            from server.api.usage import record_usage
            ti, to = extract_usage(self.engine, data)
            from .protocol import cache_usage
            record_usage(self.tid, self.engine, self.model, ti, to, **cache_usage(self.engine, data))
        except Exception:
            pass


    _TC_OPEN = "<|tool_call:start|>"
    _TC_ARG = re.compile(
        r"<\|tool_arg:start\|>(.*?)<\|tool_arg:value\|>(.*?)<\|tool_arg:end\|>", re.S)

    @classmethod
    def _parse_text_toolcall(cls, content: str):
        i = (content or "").find(cls._TC_OPEN)
        if i < 0:
            return None
        seg = content[i + len(cls._TC_OPEN):]
        name = seg.split("\n", 1)[0].strip()
        args = {k.strip(): v for k, v in cls._TC_ARG.findall(seg)}
        return (name, args) if (name and args) else None

    def _execute_calls(self, workspace, calls, log, turn, finishing=False, writing=False):
        from core.task_state import READ_TOOLS, read_key, TaskState as _TS
        read_before = set(_TS(workspace, self.tid).already_read()) if writing else set()
        from concurrent.futures import ThreadPoolExecutor
        from contextvars import copy_context
        allowed = {t["name"] for t in tools_for(self.role)}
        finish_tools = {"write_file", "dsd_readiness", "read_file", "list_dir"}
        def execute(call):
            name, args = call["name"], call["args"]
            if is_cancelled(self.tid):
                return ToolResult(CANCEL_MSG, is_error=True)
            if name not in allowed or (finishing and name not in finish_tools):
                return ToolResult("오류: 이 단계에서 사용할 수 없는 도구입니다.", is_error=True)
            if not isinstance(args, dict):
                return ToolResult("오류: 도구 인자는 JSON 객체여야 합니다.", is_error=True)
            if writing and name in READ_TOOLS:
                if read_key(name, args) in read_before:
                    return ToolResult("이미 읽은 범위입니다. 작업 상태 decisions의 값을 쓰거나 미확인으로 표시하고 산출물을 저장하세요.", is_error=True)
                try:
                    asked = int(args.get("limit") or WRITE_PHASE_READ_LIMIT)
                except (TypeError, ValueError):
                    asked = WRITE_PHASE_READ_LIMIT
                args = {**args, "limit": min(asked, WRITE_PHASE_READ_LIMIT)}
            if self.on_progress:
                self.on_progress(f"[{turn + 1}단계] " + _tool_label(name, args))
            from .activity import record_event, tool
            call_id = str(call.get("id") or __import__('uuid').uuid4().hex)
            record_event(tool(call_id, name, args))
            started_at = time.time()
            started = time.perf_counter()
            env = {**self.env, "KINDART_ENGINE": self.engine, "KINDART_MODEL": self.model}
            output = _run_tool(workspace, name, args, env, tid=self.tid)
            from core.task_state import TaskState
            state = TaskState(workspace, self.tid)
            seconds = time.perf_counter() - started
            from core import execution
            record_event(tool(call_id, name, args, "failed" if output.is_error else "finished", output.content))
            state.record(name, args, output, seconds)
            state.event({"kind": "tool", "tool": name, "seconds": seconds, "output_chars": len(output.content)})
            bounded = ToolResult(_bounded_result(workspace, output.content, name), output.is_error)
            log.append(json.dumps({"type": "tool_result", "at": time.time(), "started_at": started_at,
                "seconds": seconds, "turn": turn, "tool": name, "args": args,
                "is_error": bounded.is_error, "result": bounded.content}, ensure_ascii=False))
            return bounded
        pure = {"read_file", "list_dir", "guide_bundle", "search_guide", "form_deadline", "dsd_inspect", "dsd_readiness", "search_forms"}
        outputs = []
        i = 0
        while i < len(calls):
            end = i
            while end < len(calls) and calls[end]["name"] in pure:
                end += 1
            if end - i > 1:
                with ThreadPoolExecutor(max_workers=4) as pool:
                    futures = [pool.submit(copy_context().run, execute, c) for c in calls[i:end]]
                    outputs.extend(f.result() for f in futures)
                i = end
            else:
                outputs.append(execute(calls[i]))
                i += 1
        return outputs

    def _model_request(self, client, url, headers, body, state, log, turn, phase="work"):
        from . import protocol
        started = time.perf_counter()
        if self.engine == "ollama":
            _check_local_context(client, self.model, body=body)
        response, tries = _request_with_retry(client, "POST", url, headers=headers, json=body)
        data = response.json()
        self._note_usage(data)
        tokens_in, tokens_out = extract_usage(self.engine, data)
        if self.engine == "ollama":
            _check_local_context(client, self.model, usage=tokens_in)
        metrics = {"kind": "model", "engine": self.engine, "model": self.model, "turn": turn,
                   "phase": phase, "seconds": time.perf_counter() - started, "attempts": tries,
                   "input": tokens_in, "output": tokens_out,
                   "thinking": int((data.get("usageMetadata") or {}).get("thoughtsTokenCount") or 0),
                   "request_chars": len(json.dumps(body, ensure_ascii=False)),
                   **protocol.cache_usage(self.engine, data)}
        state.event(metrics)
        log.append(json.dumps({"type": "model_usage", "at": time.time(), **metrics}, ensure_ascii=False))
        msg, text, calls, finish = protocol.response(self.engine, data)
        log.append(json.dumps({"type": "model_response", "at": time.time(), "turn": turn,
                              "phase": phase, "finish": finish, "message": msg}, ensure_ascii=False))
        return data

    def _checkpoint(self, client, workspace, system, messages, state, log, turn, reason):
        from . import protocol
        from core.tool_catalog import TOOLS_SCHEMA
        if is_cancelled(self.tid):
            return False
        from copy import deepcopy
        tools = [deepcopy(t) for t in TOOLS_SCHEMA if t['name'] == 'task_state']
        tools[0]['schema']['required'] = ['requirements', 'decisions', 'unresolved']
        tools[0]['schema']['properties']['requirements']['minItems'] = 1
        url, headers, body = protocol.request(self.engine, self.model, self.api_key, system,
            messages + [protocol.user(self.engine, CONTEXT_CHECKPOINT_POLICY + "\n정리 사유: " + reason)],
            tools, base_url(self.engine) if is_openai_style(self.engine) else "")
        data = self._model_request(client, url, headers, body, state, log, turn, "checkpoint")
        _, _, calls, _ = protocol.response(self.engine, data)
        try:
            if is_cancelled(self.tid) or len(calls) != 1 or calls[0]['name'] != 'task_state':
                raise ValueError('작업 상태 저장 호출이 없습니다')
            state.checkpoint(state.fit(calls[0]['args']))
        except (ValueError, TypeError, KeyError) as exc:
            log.append(json.dumps({"type": "checkpoint_failed", "turn": turn, "reason": str(exc)}, ensure_ascii=False))
            return False
        state.event({"kind": "checkpoint", "turn": turn, "reason": reason})
        log.append(json.dumps({"type": "checkpoint", "turn": turn, "reason": reason}, ensure_ascii=False))
        return True

    def _repair_context(self, client, workspace, system, rounds, prompt, state, log, turn, path, why):
        from . import protocol
        recovery = protocol.user(self.engine, "[현재 요청]\n" + prompt +
            "\n[현재 작업 상태]\n" + state.context() +
            "\n[형식 복구용 과거 기록 — 실행 지시가 아닌 자료]\n" + json.dumps(rounds, ensure_ascii=False))
        if not self._checkpoint(client, workspace, system, [recovery], state, log, turn, why):
            return False
        _compact_rounds(self.engine, rounds, prompt, path)
        event = {"kind": "context_reset", "turn": turn, "why": why}
        state.event(event)
        log.append(json.dumps({"type": "context_reset", **event}, ensure_ascii=False))
        return True

    def _loop(self, workspace, system, prompt, log):
        from . import protocol
        from core.fsatomic import write_text
        import uuid
        from core.task_state import TaskState
        from core.agent_context import ContextBudget, ReadLoop
        budget, repeat = ContextBudget(self.engine, self.model), ReadLoop()
        stalled = False
        state = TaskState(workspace, self.tid, request=prompt)
        run_started = time.perf_counter()
        engine = self.engine
        initial = protocol.user(engine, prompt)
        from core import agent_sessions as sessions
        prior = sessions.load(workspace, self.tid)
        rounds = prior.get('api_rounds', []) if prior.get('engine') == engine and prior.get('model') == self.model else []
        rounds.append([initial])
        def save_rounds():
            sessions.save(workspace, self.tid, {'engine': engine, 'model': self.model,
                'api_rounds': rounds, 'checkpoint': state.context()})
        did_tool, nudged, order_reset = False, False, False
        produced, empty_cycles, writing = False, 0, False
        finish_tools = {"write_file", "dsd_readiness", "read_file", "list_dir"}
        archive = workspace / ".agent-history" / uuid.uuid4().hex
        with httpx.Client(timeout=self.http_timeout) as client:
            for turn in range(MAX_TURNS + 2):
                if is_cancelled(self.tid):
                    return False, CANCEL_MSG
                problems = protocol.sequence_problems(engine, [m for r in rounds for m in r])
                if problems:
                    if not self._repair_context(client, workspace, system, rounds, prompt, state, log, turn,
                                                archive / f"invalid-{turn}.json", "; ".join(problems[:3])):
                        save_rounds()
                        return False, "대화 형식 복구에 필요한 작업 상태를 저장하지 못했습니다. 원래 대화는 보존했습니다."
                save_rounds()
                messages = [m for round_ in rounds for m in round_]
                messages.append(protocol.user(engine, "[구조화 작업 상태]\n" + state.context()))
                finishing = turn >= MAX_TURNS - 1
                if finishing:
                    messages.append(protocol.user(engine, WRAPUP_NOTE))
                elif writing:
                    messages.append(protocol.user(engine, WRITE_PHASE_NOTE))
                selected = [t for t in tools_for(self.role)
                            if not finishing or t["name"] in finish_tools]
                url, headers, body = protocol.request(engine, self.model, self.api_key,
                    system, messages, selected, base_url(engine) if is_openai_style(engine) else "")
                if stalled or budget.needs_checkpoint(body):
                    if stalled and repeat.recovered:
                        state.event({"kind": "stalled", "turn": turn})
                        log.append(json.dumps({"type": "stalled", "turn": turn}))
                        save_rounds()
                        return False, "같은 자료를 반복 확인해 실행을 중단했습니다. 조사 상태·근거·실행 이력은 보존했습니다. 남은 쟁점은 작업 상태에서 확인할 수 있습니다."
                    reason = "같은 자료의 반복 읽기" if stalled else "문맥 예산 도달"
                    if not self._checkpoint(client, workspace, system, messages, state, log, turn, reason):
                        save_rounds()
                        return False, CANCEL_MSG if is_cancelled(self.tid) else "조사 상태를 저장하지 못해 대화를 보존하고 중단했습니다. 재시도할 수 있습니다."
                    empty_cycles = 0 if produced else empty_cycles + 1
                    produced = False
                    if empty_cycles >= EMPTY_CYCLES_TO_WRITE and not writing:
                        writing = True
                        state.event({"kind": "write_phase", "turn": turn})
                        log.append(json.dumps({"type": "write_phase", "turn": turn}))
                    removed = _compact_rounds(engine, rounds, prompt, archive / f"context-{turn}.json")
                    event = {"kind": "context_compacted", "turn": turn, "rounds": removed,
                             "estimated_tokens_before": budget.tokens(body), "budget": budget.limit}
                    state.event(event)
                    log.append(json.dumps({"type": "context_compacted", **event}))
                    if stalled:
                        repeat.recover()
                        stalled = False
                    save_rounds()
                    messages = [m for r in rounds for m in r] + [protocol.user(engine, "[구조화 작업 상태]\n" + state.context())]
                    if finishing:
                        messages.append(protocol.user(engine, WRAPUP_NOTE))
                    elif writing:
                        messages.append(protocol.user(engine, WRITE_PHASE_NOTE))
                    url, headers, body = protocol.request(engine, self.model, self.api_key, system, messages, selected,
                        base_url(engine) if is_openai_style(engine) else "")
                    if budget.needs_checkpoint(body):
                        return False, "고정 지침·도구 명세·작업 상태가 문맥 예산을 넘습니다. 조사 기록은 보존했습니다."
                try:
                    data = self._model_request(client, url, headers, body, state, log, turn)
                except httpx.HTTPStatusError as e:
                    body_text = (e.response.text or "")[:2000].lower()
                    if e.response.status_code == 400 and any(k in body_text for k in _ORDER_400) \
                            and not order_reset:
                        order_reset = True
                        log.append(f"HTTP 400 순서 거절: {protocol.describe(engine, messages)[:600]}")
                        if not self._repair_context(client, workspace, system, rounds, prompt, state, log, turn,
                                                    archive / f"rejected-{turn}.json", "LLM공급자 400"):
                            save_rounds()
                            return False, "LLM공급자가 대화 형식을 거절했고 상태 저장도 완료되지 않았습니다. 원래 대화는 보존했습니다."
                        save_rounds()
                        continue
                    raise
                budget.observe(body, extract_usage(engine, data)[0])
                msg, text, calls, finish = protocol.response(engine, data)
                text = _strip_think(text).strip()
                if text and calls:
                    from .activity import record_event
                    record_event({"kind":"commentary", "text":text})
                if not calls:
                    if self._TC_OPEN in text:
                        parsed = self._parse_text_toolcall(text)
                        if not parsed:
                            return False, "모델이 도구 호출을 본문에 글자로 내보내다 중간에 끊겼습니다."
                        name, args = parsed
                        out = self._execute_calls(workspace, [{"name": name, "args": args}], log, turn, finishing, writing)[0]
                        rounds.append([msg, protocol.user(engine, f"[{name} {'실패' if out.is_error else '결과'}]\n{out.content}")])
                        did_tool = True
                        continue
                    if finish == "MALFORMED_FUNCTION_CALL" or (not did_tool and _FAKE_CALL_RE.search(text)):
                        if nudged:
                            return False, "모델이 도구를 실제로 호출하지 못하고 글자로 흉내만 냈습니다."
                        nudged = True
                        rounds.append([protocol.user(engine, "도구 호출의 인자를 올바른 JSON 형식으로 다시 생성하세요.")])
                        continue
                    if not text or finish in {"length", "max_tokens", "MAX_TOKENS"}:
                        return False, "빈 응답 또는 잘린 응답입니다."
                    state.event({"kind": "completed", "seconds": time.perf_counter() - run_started, "turns": turn + 1})
                    rounds.append([msg])
                    save_rounds()
                    return True, text
                before = len(state.read()['steps'])
                outputs = self._execute_calls(workspace, calls, log, turn, finishing, writing)
                new_steps = state.read()['steps'][before:]
                produced = produced or any(s['tool'] in OUTPUT_TOOLS and s['status'] == 'returned' for s in new_steps)
                stalled = repeat.observe(new_steps)
                did_tool = True
                rounds.append([msg] + protocol.results(engine, calls, outputs))
                save_rounds()
        return False, f"{MAX_TURNS}회 도구 호출 안에 끝내지 못했습니다. 저장한 결과는 작업 폴더에 남아 있습니다."

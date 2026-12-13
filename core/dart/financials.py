import csv
from datetime import date
import io
import json
from pathlib import Path
import re
import time

from core import evidence as ev
from core.fsatomic import write_text

VERSION = "financial-statements-1"
REPORTS = {"11011", "11012", "11013", "11014"}
AMOUNTS = ("thstrm_amount", "thstrm_add_amount", "frmtrm_amount", "frmtrm_add_amount", "bfefrmtrm_amount")


def collect(workspace, corp_code, years, *, report_code="11011", fs_divs=("CFS", "OFS"),
            env=None, refresh=False, fetch=None, cancelled=lambda: False, task_id=""):
    if not isinstance(corp_code, str) or not re.fullmatch(r"\d{8}", corp_code):
        raise ValueError("corp_code는 확정한 DART 고유번호 8자리입니다")
    if not isinstance(years, (list, tuple)) or not 1 <= len(years) <= 10 or any(
            type(y) is not int or not 2015 <= y <= date.today().year for y in years):
        raise ValueError("years에는 2015년 이후 사업연도 1~10개를 정수로 지정하세요")
    if report_code not in REPORTS or not isinstance(fs_divs, (list, tuple)) or not fs_divs or any(
            f not in {"CFS", "OFS"} for f in fs_divs):
        raise ValueError("보고서 코드 또는 별도/연결 구분이 올바르지 않습니다")
    from core.dart.client import request, DartError
    fetch = fetch or (lambda params: request("fnlttSinglAcntAll.json", params, env=env))
    spec = {"corp_code": corp_code, "years": sorted(set(years)), "report_code": report_code,
            "fs_divs": sorted(set(fs_divs))}
    base = Path(workspace) / "financials" / ev.digest(VERSION + ev.canonical(spec))[:20]
    if not base.resolve().is_relative_to(Path(workspace).resolve()):
        raise ValueError("결과 경로가 작업 폴더 밖입니다")
    started = time.perf_counter()
    state = {"version": VERSION, "spec": spec, "complete": False, "calls": 0,
             "cache_hits": 0, "periods": [], "observed_at": time.time()}
    rows, preview = [], []
    for year in spec["years"]:
        for fs in spec["fs_divs"]:
            params = {"corp_code": corp_code, "bsns_year": str(year), "reprt_code": report_code, "fs_div": fs}
            key = "fnlttSinglAcntAll:" + ev.canonical(params)
            period = {"year": year, "fs_div": fs, "report_code": report_code}
            try:
                if cancelled():
                    raise InterruptedError("사용자가 중단했습니다")
                cache_key = ev.task_request_key(workspace, task_id, VERSION, key)
                cached = ev.cached_request(cache_key) if cache_key and not refresh else None
                if cached:
                    body, sid = cached["body"], cached["id"]
                    validate_response(body, params)
                    state["cache_hits"] += 1
                else:
                    state["calls"] += 1
                    body = fetch(params)
                    validate_response(body, params)
                    sid = ev.put_source(key, body)
                    if cache_key:
                        ev.cache_request(cache_key, sid, time.time() + 86400)
                source_path = base / f"{year}-{fs}-{sid[:12]}.json"
                if not source_path.exists():
                    write_text(source_path, json.dumps(body, ensure_ascii=False, sort_keys=True, indent=2))
                period.update(status="no_data" if body["status"] == "013" else "collected", source_id=sid,
                              source_path=source_path.relative_to(workspace).as_posix())
                facts, period_rows = [], []
                for i, item in enumerate(body.get("list", [])):
                    row = dict(item, fs_div=fs, source_id=sid, locator=f"/list/{i}",
                               source_path=period["source_path"])
                    indices = []
                    for amount in AMOUNTS:
                        if amount in item and item[amount] not in (None, "", "-"):
                            indices.append(len(facts))
                            facts.append({"issuer": corp_code, "receipt": item["rcept_no"],
                                "field": item.get("account_id", "") + ":" + amount,
                                "value": item[amount], "unit": item.get("currency", ""),
                                "period": f"{year}:{report_code}:{fs}:{amount}",
                                "locator": f"/list/{i}/{amount}", "status": "api_value"})
                    period_rows.append((row, indices))
                ids = ev.put_facts(sid, VERSION, facts)
                for row, indices in period_rows:
                    row["evidence_ids"] = [ids[i] for i in indices]
                    rows.append(row)
                    if row.get("sj_div") in {"IS", "CIS"} and row.get("account_id") in {
                            "ifrs-full_Revenue", "dart_OperatingIncomeLoss", "ifrs-full_ProfitLoss"}:
                        preview.append({k: row.get(k, "") for k in ("bsns_year", "fs_div", "sj_div", "account_id",
                            "account_nm", "thstrm_amount", "thstrm_add_amount", "currency", "rcept_no")})
            except Exception as exc:
                period.update(status="failed", error=type(exc).__name__)
                if isinstance(exc, DartError):
                    period["reason"] = str(exc)
                state["periods"].append(period)
                break
            state["periods"].append(period)
        if state["periods"][-1]["status"] == "failed":
            break
    expected = len(spec["years"]) * len(spec["fs_divs"])
    state["complete"] = len(state["periods"]) == expected and all(p["status"] != "failed" for p in state["periods"])
    state["seconds"] = time.perf_counter() - started
    state["rows"] = len(rows)
    state["limitations"] = ["현재 API 관측값: 과거 시점·재작성 전 수치의 재현이 아님. 캐시 최대 24시간.",
        "no_data는 해당 조회 자료 없음이며 0이나 다른 재무제표와 같다는 뜻이 아님.",
        "thstrm_amount는 당기, thstrm_add_amount는 누적. 분기·반기 기간과 currency를 확인할 것.",
        "요약에 없는 회사별 계정은 data.csv에서 확인. 주석·전환사채 조건은 원문 별도 확인."]
    write_text(base / "state.json", json.dumps(state, ensure_ascii=False, indent=2))
    write_text(base / "evidence.json", json.dumps(rows, ensure_ascii=False, indent=2))
    fields = sorted({k for row in rows for k in row}) or ["bsns_year", "fs_div", "account_id"]
    def save_csv(path, selected):
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=fields)
        writer.writeheader()
        for row in selected:
            writer.writerow({**row, "evidence_ids": "|".join(row["evidence_ids"])})
        write_text(path, "\ufeff" + buf.getvalue())
    save_csv(base / "data.csv", rows)
    statements = {}
    for name, kinds in {"income": {"IS", "CIS"}, "balance": {"BS"}, "cashflow": {"CF"}, "equity": {"SCE"}}.items():
        selected = [r for r in rows if r.get("sj_div") in kinds]
        path = base / (name + ".csv")
        save_csv(path, selected)
        statements[name] = {"path": path.relative_to(workspace).as_posix(), "rows": len(selected)}
    KEY_ACCOUNTS = [("영업수익", "ifrs-full_Revenue"), ("영업비용", "ifrs-full_CostOfSales"),
                    ("영업이익(손실)", "dart_OperatingIncomeLoss"), ("금융수익", "ifrs-full_FinanceIncome"),
                    ("금융비용", "ifrs-full_FinanceCosts"), ("법인세비용차감전순이익(손실)", "ifrs-full_ProfitLossBeforeTax"),
                    ("법인세비용", "ifrs-full_IncomeTaxExpenseContinuingOperations"), ("당기순이익(손실)", "ifrs-full_ProfitLoss"),
                    ("지배주주순이익(손실)", "ifrs-full_ProfitLossAttributableToOwnersOfParent"),
                    ("기본주당이익(원)", "ifrs-full_BasicEarningsLossPerShare")]
    try:
        cell = {}
        for r in rows:
            if r.get("sj_div") in ("IS", "CIS"):
                cell[(str(r.get("bsns_year")), str(r.get("fs_div")), str(r.get("account_id")))] = r.get("thstrm_amount", "")
        pivot_rows = []
        for y in sorted({str(r.get("bsns_year")) for r in rows}):
            for fs in sorted({str(r.get("fs_div")) for r in rows}):
                pr = {"사업연도": y, "구분": {"CFS": "연결", "OFS": "별도"}.get(fs, fs)}
                for ko, aid in KEY_ACCOUNTS:
                    pr[ko] = cell.get((y, fs, aid), "")
                pivot_rows.append(pr)
        if pivot_rows:
            buf = io.StringIO()
            w = csv.DictWriter(buf, fieldnames=list(pivot_rows[0].keys()))
            w.writeheader()
            w.writerows(pivot_rows)
            write_text(base / "pivot.csv", "\ufeff" + buf.getvalue())
            statements["pivot"] = {"path": (base / "pivot.csv").relative_to(workspace).as_posix(), "rows": len(pivot_rows),
                                   "note": "연도×별도/연결 주요 손익(원). 차트는 render_chart spec 의 csv 로 바로 쓴다"}
    except Exception:
        pass
    return {"ok": state["complete"], "directory": base.relative_to(workspace).as_posix(),
            "statements": statements, **state, "income_preview": preview}


def validate_response(body, params):
    if not isinstance(body, dict) or body.get("status") not in {"000", "013"}:
        raise ValueError("OpenDART 응답 실패")
    if body["status"] == "013":
        return
    rows = body.get("list")
    if not isinstance(rows, list) or not rows:
        raise ValueError("정상 응답의 재무제표가 비었습니다")
    for row in rows:
        if not isinstance(row, dict) or any(str(row.get(k)) != params[k] for k in ("corp_code", "bsns_year", "reprt_code")):
            raise ValueError("응답 기업·연도·보고서 불일치")
        if not re.fullmatch(r"\d{14}", str(row.get("rcept_no", ""))) or not row.get("currency"):
            raise ValueError("접수번호·통화가 없는 재무제표 행")

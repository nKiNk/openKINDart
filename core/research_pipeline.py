import calendar
import csv
from datetime import date
import io
import json
from pathlib import Path
import re
import time

from core import evidence as ev
from core.fsatomic import write_text

VERSION = "ipo-filings-1"
UNITS = {"stkcnt": "주", "fv": "원", "slprc": "원", "slta": "원", "udtcnt": "주", "udtamt": "원"}


def validate(spec):
    if not isinstance(spec, dict) or set(spec) - {"corp_codes", "bgn", "end"}:
        raise ValueError("명세는 corp_codes, bgn, end만 받습니다")
    codes = spec.get("corp_codes")
    if not isinstance(codes, list) or not 1 <= len(codes) <= 100 or any(
            not isinstance(c, str) or not re.fullmatch(r"\d{8}", c) for c in codes):
        raise ValueError("corp_codes에는 확정한 8자리 기업코드 1~100개가 필요합니다")
    for k in ("bgn", "end"):
        if not re.fullmatch(r"\d{8}", str(spec.get(k, ""))):
            raise ValueError("bgn/end는 YYYYMMDD입니다")
    bgn, end = (date.fromisoformat(spec[k]) for k in ("bgn", "end"))
    if bgn.year < 2015 or bgn > end or end > date.today():
        raise ValueError("2015년 이후부터 오늘까지의 유효한 기간이 필요합니다")
    return {"corp_codes": sorted(set(codes)), "bgn": spec["bgn"], "end": spec["end"]}


def windows(bgn, end):
    b, e = date.fromisoformat(bgn), date.fromisoformat(end)
    while b <= e:
        last = min(e, b.replace(day=calendar.monthrange(b.year, b.month)[1]))
        yield b.strftime("%Y%m%d"), last.strftime("%Y%m%d")
        from datetime import timedelta
        b = last + timedelta(days=1)


def _normalize(sid, api, body, period):
    key = ev.digest(sid + VERSION + period)
    cached = ev.extraction(key)
    if cached is not None:
        return cached, True
    groups = [("접수이력", body.get("list", []), "/list")] if api == "list" else [
        (g["title"], g["list"], f"/group/{i}/list") for i, g in enumerate(body.get("group", []))]
    rows, all_facts = [], []
    for title, items, pointer in groups:
        for i, item in enumerate(items):
            receipt = str(item.get("rcept_no") or "")
            facts = [{"issuer": item.get("corp_code", ""), "receipt": receipt,
                      "field": k, "value": v, "unit": UNITS.get(k, ""), "period": period,
                      "locator": f"{pointer}/{i}/{k.replace('~', '~0').replace('/', '~1')}",
                      "status": "api_value"} for k, v in item.items()]
            start = len(all_facts)
            all_facts.extend(facts)
            rows.append({"group": title, "data": item, "source_id": sid,
                         "locator": f"{pointer}/{i}", "fact_range": (start, len(all_facts)),
                         "url": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=" + receipt if receipt else ""})
    ids = ev.put_facts(sid, VERSION, all_facts)
    for row in rows:
        start, end = row.pop("fact_range")
        row["evidence_ids"] = ids[start:end]
    ev.extraction(key, rows)
    return rows, False


def _validate_response(api, body):
    if not isinstance(body, dict) or body.get("status") not in {"000", "013"}:
        raise ValueError("OpenDART 응답 실패: " + str(body.get("status", "unknown") if isinstance(body, dict) else "invalid"))
    if body["status"] == "013":
        return
    groups = [body] if api == "list" else body.get("group")
    if not isinstance(groups, list) or not groups:
        raise ValueError("정상 응답에 필수 데이터가 없습니다")
    for g in groups:
        if not isinstance(g, dict) or not isinstance(g.get("list"), list) or not g["list"]:
            raise ValueError("정상 응답의 행 목록이 비었습니다")
        if api != "list" and not isinstance(g.get("title"), str):
            raise ValueError("그룹명이 없습니다")
        if any(not isinstance(r, dict) or not re.fullmatch(r"\d{14}", str(r.get("rcept_no", ""))) for r in g["list"]):
            raise ValueError("접수번호가 없는 행입니다")
    if api == "list" and (int(body.get("total_page", 0)) < 1 or int(body.get("total_count", 0)) < 1):
        raise ValueError("페이지·전체 건수 정보가 없습니다")


DAILY_CAP = 8000


def _default_fetch(api, params):
    from core.dart.client import request
    params = dict(params)
    key = params.pop("crtfc_key", None)
    return request(api + ".json", params, api_keys=key)


def _calls_today():
    try:
        from core.dart import opendart as od
        d = od.calls_today() or {}
        return int(sum(v for v in d.values() if isinstance(v, (int, float))))
    except Exception:
        return 0


def run(workspace, spec, *, key=None, fetch=None, max_calls=200, refresh=False,
        cancelled=lambda: False, now=None):
    spec = validate(spec)
    fetch = fetch or _default_fetch
    now = time.time() if now is None else now
    job = ev.digest(VERSION + ev.canonical(spec))[:20]
    base = Path(workspace) / "ipo" / job
    if not base.resolve().is_relative_to(Path(workspace).resolve()):
        raise ValueError("조사 결과 경로 탈출 금지")
    state = {"version": VERSION, "spec": spec, "steps": {}, "complete": False,
             "calls": 0, "cache_hits": 0, "extraction_hits": 0, "observed_at": now}
    def save():
        write_text(base / "state.json", json.dumps(state, ensure_ascii=False, indent=2))

    def request(api, params):
        if cancelled():
            raise InterruptedError("사용자가 중단했습니다")
        request_key = api + ":" + ev.canonical(params)
        cached = None if refresh else ev.cached_request(request_key, now)
        if cached:
            state["cache_hits"] += 1
            sid, body = cached["id"], cached["body"]
        else:
            if state["calls"] >= max_calls or _calls_today() >= DAILY_CAP:
                raise RuntimeError("호출 예산에 도달했습니다. 완료된 단계는 보존됩니다")
            actual_key = key
            if not actual_key:
                from core.dart.tools import _get_api_key
                actual_key = _get_api_key()
            if not actual_key:
                raise ValueError("OpenDART API 키가 없습니다")
            state["calls"] += 1
            try:
                body = fetch(api, {**params, "crtfc_key": actual_key})
            except Exception as exc:
                raise RuntimeError(f"OpenDART 전송 실패 ({type(exc).__name__})") from None
            _validate_response(api, body)
            sid = ev.put_source(request_key, body)
            # 최근 공시는 정정·추가 제출을 빨리 반영한다.
            end = str(params.get("end_de") or "")
            historical = end and end < time.strftime("%Y%m%d", time.localtime(now - 86400))
            ttl = 86400 if historical else 900
            ev.cache_request(request_key, sid, now + ttl)
        state["steps"][ev.digest(request_key)] = {"api": api, "params": params, "source_id": sid, "status": "complete"}
        save()
        rows, hit = _normalize(sid, api, body, params["bgn_de"] + "~" + params["end_de"])
        state["extraction_hits"] += int(hit)
        return body, rows

    all_rows = []
    started = time.perf_counter()
    save()
    try:
        for corp in spec["corp_codes"]:
            for bgn, end in windows(spec["bgn"], spec["end"]):
                common = {"corp_code": corp, "bgn_de": bgn, "end_de": end}
                page, total, seen, expected = 1, 1, set(), None
                while page <= total:
                    body, rows = request("list", {**common, "pblntf_detail_ty": "C001", "page_no": page, "page_count": 100})
                    if body["status"] == "013":
                        if page > 1:
                            raise ValueError("페이지 도중 데이터가 사라졌습니다. refresh로 재조회하세요")
                        break
                    count = int(body["total_count"])
                    if expected is not None and count != expected:
                        raise ValueError("조회 중 전체 건수가 바뀌었습니다. refresh로 재조회하세요")
                    expected, total = count, int(body["total_page"])
                    for r in rows:
                        receipt = r["data"]["rcept_no"]
                        if receipt in seen:
                            raise ValueError("페이지에 중복 접수번호가 있습니다. refresh로 재조회하세요")
                        seen.add(receipt)
                    all_rows.extend(rows)
                    page += 1
                if expected is not None and len(seen) != expected:
                    raise ValueError("전체 건수와 수집 건수가 다릅니다. 완료로 처리하지 않습니다")
                _, rows = request("estkRs", common)
                all_rows.extend(rows)
        state["complete"] = True
    except (ValueError, RuntimeError, InterruptedError) as exc:
        state["error"] = str(exc)
    state["seconds"] = time.perf_counter() - started
    state["rows"] = len(all_rows)
    state["limitations"] = ["지분증권 신고서에는 IPO 외 발행도 포함됨: IPO 여부 별도 확인",
        "정정 공시는 별도 접수번호로 보존하며 대체 관계를 자동 추정하지 않음",
        "estkRs 기간은 최초접수일 기준, 접수이력과 기간 의미가 다름",
        "현재 API 관측값이며 과거 시점 스냅샷 아님; 캐시 최대 24시간, refresh로 재조회 가능",
        "API 정형표의 근거이며 본문 전체·거래소 상장주식수 확인을 대체하지 않음"]
    save()
    write_text(base / "evidence.json", json.dumps(all_rows, ensure_ascii=False, sort_keys=True, indent=2))
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["group", "corp_code", "rcept_no", "field", "value", "source_id", "locator", "url"])
    for r in all_rows:
        for field, value in sorted(r["data"].items()):
            writer.writerow([r["group"], r["data"].get("corp_code", ""), r["data"].get("rcept_no", ""), field,
                             value, r["source_id"], r["locator"], r["url"]])
    write_text(base / "data.csv", "\ufeff" + buf.getvalue())
    status = "수집 완료" if state["complete"] else "부분 수집 — 재실행 필요"
    write_text(base / "수집결과.md", f"# 증권신고서 비교 자료\n\n{status}\n\n"
               + f"범위: {ev.canonical(spec)}\n\n행: {len(all_rows)} / API 호출: {state['calls']} / 재사용: {state['cache_hits']}\n\n"
               + "\n".join("- " + x for x in state["limitations"])
               + "\n\n근거: evidence.json · 원시 데이터: data.csv · 실행 명세: state.json\n"
               + ("\n오류: " + state["error"] if state.get("error") else ""))
    return {"ok": state["complete"], **state, "directory": str(base.relative_to(workspace)),
            "sample": all_rows[:3], "next": "근거 파일을 분석하고 최상위 보고서.md에 결론·한계·출처를 작성하세요"}

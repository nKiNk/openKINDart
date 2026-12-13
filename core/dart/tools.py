from __future__ import annotations
from core.tool_results import ToolResult

def _kd_home():
    from core.runtime import home as _h
    return _h()


import json
import contextvars
import re
import hashlib
import time
import urllib.request
from pathlib import Path

from core.dart import corpcode, kind, opendart


def _get_api_keys(env: dict | None = None) -> list[str]:
    from core.dart.client import keys
    return keys(env=env)


def _get_api_key(env: dict | None = None) -> str:
    return ",".join(_get_api_keys(env))


_REASON_MSG = {
    "no_key": "오류: OpenDART API 키가 설정되지 않았습니다. 설정 화면에서 등록하세요.",
    "quota": ("오류: OpenDART 요청 한도 초과(status 020). 데이터가 없는 것이 "
              "아니라 일시적 제한입니다 — 잠시 후 재시도하거나 API 키를 추가 등록하세요."),
    "bad_key": "오류: OpenDART API 키가 유효하지 않습니다(status 010~012). 키를 확인하세요.",
    "all_keys_blocked": ("오류: 등록된 API 키가 모두 일시 차단 상태입니다(직전 한도 초과). "
                         "잠시 후 재시도하세요 — 데이터 부재가 아닙니다."),
}


def _empty_msg(st: dict, ctx: str) -> ToolResult:
    r = (st or {}).get("reason", "")
    if r in _REASON_MSG:
        return ToolResult(_REASON_MSG[r], is_error=True)
    return ToolResult(f"공시 목록 없음 — 조건에 맞는 공시가 실제로 없습니다 ({ctx})")


_KIND_REASON_MSG = {
    "no_query": "오류: 검색할 보고서명(report_nm)이 비었습니다.",
    "network": ("오류: KIND(kind.krx.co.kr) 접속 실패. 데이터가 없는 것이 아니라 "
                "네트워크/방화벽 문제입니다 — 잠시 후 재시도하세요."),
    "page_error": ("오류: KIND 가 '페이지 오류'를 반환했습니다(세션/폼 파라미터 문제). "
                   "데이터 부재가 아닙니다 — 재시도하세요."),
}


def _kind_empty_msg(st: dict, ctx: str) -> ToolResult:
    r = (st or {}).get("reason", "")
    if r in _KIND_REASON_MSG:
        base = _KIND_REASON_MSG[r]
        err = (st or {}).get("error")
        return ToolResult(f"{base} ({err})" if err else base, is_error=True)
    return (ToolResult("KIND 검색 결과 없음 — 해당 기간에 그 보고서명 공시가 실제로 없거나, "
            "KIND 의 보고서명 표기가 달라 매칭되지 않았습니다. 더 짧은 부분 문자열로 "
            f"다시 시도하세요(예: '현금ㆍ현물배당결정' → '배당'). ({ctx})"))


def dart_search_corp(query: str, env: dict | None = None) -> ToolResult:
    key = _get_api_key(env)
    kd_home = _kd_home()
    cache_dir = kd_home / "cache"
    try:
        hits = corpcode.search(cache_dir, query, api_key=key, limit=10)
        if not hits:
            return ToolResult(f"'{query}' 검색 결과 없음")
        res = ["corp_code\tstock_code\tcorp_name"]
        for h in hits:
            res.append(f"{h['corp_code']}\t{h['stock_code'] or '-'}\t{h['corp_name']}")
        return ToolResult("\n".join(res))
    except Exception as e:
        return ToolResult(f"DART 기업 검색 오류: {e}", is_error=True)


def dart_list_disclosures(corp_code: str = "", keyword: str = "", days: int = 365,
                          detail_ty: str = "", bgn: str = "", end: str = "",
                          limit: int = 50, env: dict | None = None) -> ToolResult:
    keys = _get_api_keys(env)
    if not keys:
        return ToolResult(_REASON_MSG["no_key"], is_error=True)
    try:
        st: dict = {}
        try:
            limit = max(1, min(int(limit), 200))
        except Exception:
            limit = 50
        hits = opendart.query_disclosures(keys, keyword=keyword, corp_code=corp_code or None,
                                          detail_ty=detail_ty or None,
                                          bgn=bgn or None, end=end or None,
                                          days=days, recent=limit, status_out=st)
        if not hits:
            return _empty_msg(st, f"corp_code={corp_code}, keyword={keyword}, days={days}")
        res = ["rcept_dt\tcorp_name\treport_nm\turl"]
        for h in hits:
            res.append(f"{h.get('date')}\t{h.get('company')}\t{h.get('reportNm')}\t{h.get('url')}")
        return ToolResult("\n".join(res))
    except Exception as e:
        return ToolResult(f"공시 목록 조회 오류: {e}", is_error=True)


AROUND_UNITS = 600
AROUND_SPAN = 400
AROUND_BUDGET = 100
_AROUND_HEAD = ["corp_code", "stock_code", "기준일", "조회시작", "조회종료", "상태",
                "rcept_dt", "corp_name", "report_nm", "rcept_no", "url"]
_AROUND_DATE_COLS = ("상장일", "기준일", "date", "결정일", "rcept_dt")


def _ymd8(v) -> str:
    d = re.sub(r"\D", "", str(v or ""))[:8]
    try:
        time.strptime(d, "%Y%m%d")
    except ValueError:
        return ""
    return d


def around_units(anchors=None, rows=None, date_column: str = "") -> tuple[list[dict], list[dict]]:
    items = []
    if rows is not None:
        cols = list(rows[0].keys()) if rows else []
        dcol = date_column if date_column in cols else next((c for c in _AROUND_DATE_COLS if c in cols), "")
        if not dcol:
            raise ValueError(f"기준일 열을 찾지 못했습니다(date_column 으로 지정). 있는 열: {', '.join(cols)[:200]}")
        for r in rows:
            items.append({"corp_code": r.get("corp_code") or r.get("고유번호") or "",
                          "stock_code": r.get("stock_code") or r.get("종목코드") or "", "date": r.get(dcol)})
    for a in anchors or []:
        if not isinstance(a, dict):
            raise ValueError("anchors 의 항목은 {corp_code 또는 stock_code, date} 객체여야 합니다")
        items.append({"corp_code": a.get("corp_code") or "", "stock_code": a.get("stock_code") or "",
                      "date": a.get("date") or a.get("기준일") or a.get("상장일")})
    by_stock = None
    units, bad, seen = [], [], set()
    for it in items:
        cc, sc, d = re.sub(r"\D", "", str(it["corp_code"])), str(it["stock_code"]).strip().upper(), _ymd8(it["date"])
        label = cc or sc or "?"
        if not d:
            bad.append({"unit": label, "reason": "기준일을 읽지 못함"}); continue
        if len(cc) != 8:
            if not sc:
                bad.append({"unit": label, "reason": "고유번호·종목코드 없음"}); continue
            if by_stock is None:
                from core.dart import listed
                by_stock = {str(v.get("stock") or "").strip().upper(): k for k, v in listed.corp_codes().items()
                            if str(v.get("stock") or "").strip()}
            cc = by_stock.get(sc) or by_stock.get(sc.zfill(6)) or ""
            if not cc:
                bad.append({"unit": sc, "reason": "종목코드로 고유번호를 찾지 못함(dart_search_corp 로 확인)"}); continue
        if (cc, d) in seen:
            continue
        seen.add((cc, d))
        units.append({"corp_code": cc, "stock_code": sc, "date": d})
    return units, bad


def dart_list_around(keyword: str, anchors=None, rows=None, date_column: str = "", before: int = 120, after: int = 30,
                     detail_ty: str = "", limit: int = 20, env: dict | None = None, workspace: str = "",
                     budget: float = AROUND_BUDGET, clock=time.monotonic) -> ToolResult:
    import csv
    from concurrent.futures import ThreadPoolExecutor
    from datetime import datetime, timedelta
    from core.dart import hold
    keys = _get_api_keys(env)
    if not keys:
        return ToolResult(_REASON_MSG["no_key"], is_error=True)
    keyword = str(keyword or "").strip()
    if not keyword:
        return ToolResult("keyword(보고서명)가 필요합니다", is_error=True)
    try:
        before, after = max(0, int(before)), max(0, int(after))
        limit = max(1, min(int(limit), 100))
    except (TypeError, ValueError):
        return ToolResult("before·after·limit 는 정수여야 합니다", is_error=True)
    if before + after > AROUND_SPAN:
        return ToolResult(f"기준일 앞뒤 폭은 합쳐 {AROUND_SPAN}일까지입니다(before {before} + after {after})", is_error=True)
    try:
        units, bad = around_units(anchors, rows, date_column)
    except ValueError as e:
        return ToolResult(str(e), is_error=True)
    if not units:
        return ToolResult.from_data({"ok": False, "error": "쓸 수 있는 기준일이 없습니다", "failed": bad[:20]})
    if len(units) > AROUND_UNITS:
        return ToolResult(f"기준일은 한 번에 {AROUND_UNITS}개까지입니다({len(units)}개). 나눠 부르세요", is_error=True)
    for u in units:
        d = datetime.strptime(u["date"], "%Y%m%d")
        u["bgn"], u["end"] = (d - timedelta(days=before)).strftime("%Y%m%d"), (d + timedelta(days=after)).strftime("%Y%m%d")

    from core import execution, reuse
    from contextvars import copy_context
    review = execution.review()
    fp, done = None, {}
    if workspace:
        tag = hashlib.sha256(f"{keyword}|{before}|{after}|{detail_ty}|{limit}".encode("utf-8")).hexdigest()[:8]
        name = re.sub(r"[^0-9A-Za-z가-힣]+", "_", keyword)[:24]
        fp = Path(workspace) / ".agent-results" / f"공시목록_기준일_{name}_{tag}.csv"
        if fp.exists() and 0 <= time.time() - fp.stat().st_mtime < opendart.CACHE_TTL and not (
                review and review.requires_refresh(str(fp))):
            with fp.open(encoding="utf-8-sig", newline="") as f:
                for r in csv.DictReader(f):
                    done.setdefault((r.get("corp_code"), r.get("기준일")), []).append(r)
    todo = [u for u in units if (u["corp_code"], u["date"]) not in done]

    if done:
        reuse.measure("OpenDART", len(units)-len(todo), 0)

    def one(u):
        st: dict = {}
        hits = opendart.query_disclosures(keys, keyword=keyword, corp_code=u["corp_code"], detail_ty=detail_ty or None,
                                          bgn=u["bgn"], end=u["end"], recent=limit, status_out=st)
        return hits

    start, failed, held, fresh = clock(), list(bad), "", []
    with ThreadPoolExecutor(4) as ex:
        for i in range(0, len(todo), 8):
            if clock() - start > budget or held:
                break
            if hold.remaining() > 0:
                held = hold.message(); break
            part = todo[i:i + 8]
            futs = [(u, ex.submit(copy_context().run, one, u)) for u in part]
            for u, f in futs:
                try:
                    hits = f.result()
                except hold.OpenDartHeld as e:
                    held = str(e); continue
                except Exception as e:
                    if hold.remaining() > 0:
                        held = hold.message(); continue
                    failed.append({"unit": u["corp_code"], "reason": f"{type(e).__name__}: {e}"[:300]}); continue
                base = [u["corp_code"], u["stock_code"], u["date"], u["bgn"], u["end"]]
                rows_out = [base + ["있음", h.get("date"), h.get("company"), h.get("reportNm"),
                                    str(h.get("url") or "").rsplit("=", 1)[-1], h.get("url")] for h in hits]
                fresh.append((u, rows_out or [base + ["없음", "", "", "", "", ""]]))
    if fp and fresh:
        fp.parent.mkdir(parents=True, exist_ok=True)
        new_file = not done
        with fp.open("w" if new_file else "a", encoding="utf-8-sig" if new_file else "utf-8", newline="") as f:
            w = csv.writer(f)
            if new_file:
                w.writerow(_AROUND_HEAD)
            for _u, rs in fresh:
                w.writerows(rs)
    got = {(u["corp_code"], u["date"]): [dict(zip(_AROUND_HEAD, r)) for r in rs] for u, rs in fresh}
    if fp and fresh and review:
        review.mark_current(str(fp))
    got.update({k: v for k, v in done.items() if k in {(u["corp_code"], u["date"]) for u in units}})
    with_hits = sum(1 for rs in got.values() if any(r.get("상태") == "있음" for r in rs))
    pending = len(units) - len(got) - sum(1 for x in failed if x not in bad)
    out = {"ok": not failed and not held and pending <= 0, "requested": len(units) + len(bad), "done": len(got),
           "with_hits": with_hits, "without_hits": len(got) - with_hits, "pending": max(0, pending),
           "window": f"기준일 -{before}일 ~ +{after}일", "failed": failed[:20]}
    if len(failed) > 20:
        out["failed_more"] = len(failed) - 20
    if fp:
        out["saved"] = f".agent-results/{fp.name}"
        out["columns"] = _AROUND_HEAD
    show = [r for rs in list(got.values())[:15] for r in rs[:2] if r.get("상태") == "있음"][:15]
    if show:
        out["preview"] = "\n".join(["corp_code\t기준일\trcept_dt\tcorp_name\treport_nm\trcept_no"] + [
            "\t".join(str(r.get(k) or "") for k in ("corp_code", "기준일", "rcept_dt", "corp_name", "report_nm", "rcept_no"))
            for r in show])
    if held:
        out["held"] = held
        out["next"] = "OpenDART 정지 중이다. 기다리거나 다른 길로 받지 말고 받은 범위를 보고하라. 정지가 풀린 뒤 같은 인자로 부르면 남은 회사만 받는다."
    elif out["pending"]:
        out["next"] = f"남은 {out['pending']}곳: 같은 인자로 다시 부르면 이어서 받는다(받은 회사는 건너뛴다)."
    elif failed:
        out["next"] = "failed 의 회사만 고유번호를 확인해(dart_search_corp) anchors 로 다시 부른다. 받은 회사는 다시 부르지 않는다."
    elif out["without_hits"]:
        out["next"] = "'없음' 회사만 골라 before 를 넓히거나 보고서명을 바꿔 다시 부른다. 전체를 다시 부르지 않는다."
    return ToolResult.from_data(out)


KIND_TITLES = (
    "자기주식 취득 결정", "자기주식 처분 결정", "자기주식처분결과보고서", "자기주식취득결과보고서",
    "자기주식취득 신탁계약 체결 결정", "자기주식취득 신탁계약 해지 결정", "주식 소각 결정",
    "현금ㆍ현물 배당 결정", "현금ㆍ현물배당 결정", "현금ㆍ현물배당을 위한 주주명부폐쇄 결정", "중간배당을위한주주명부폐쇄결정",
    "유상증자결정", "무상증자결정", "전환사채권발행결정", "신주인수권부사채권발행결정", "교환사채권발행결정",
    "증권발행실적보고서", "유상증자 또는 주식관련사채 등의 발행결과", "유상증자 또는 주식관련사채 등의 청약결과",
    "자기 전환사채 만기전 취득 결정", "연결재무제표기준영업실적", "연결재무제표 기준 영업실적", "영업실적",
    "결산실적공시 예고", "기업설명회 개최", "타인에대한채무보증결정", "타법인주식및출자증권취득결정",
    "타법인주식및출자증권처분결정", "회사합병 결정", "회사분할 결정", "주식병합결정", "주식분할결정",
    "소송등의판결ㆍ결정", "최대주주변경", "임원ㆍ주요주주특정증권등소유상황보고서", "주식등의대량보유상황보고서",
)


def _kind_norm(s) -> str:
    return re.sub(r"\s+", "", str(s or "").replace("·", "ㆍ"))


KIND_RENAMED = (("사외이사", "독립이사"),)


KIND_SHOW = 50


def kind_search_disclosures(report_nm: str, bgn: str = "", end: str = "",
                            limit: int = 100, env: dict | None = None, workspace: str = "") -> ToolResult:
    report_nm = (report_nm or "").strip()
    renamed = ""
    for old, new in KIND_RENAMED:
        if old in report_nm:
            report_nm = report_nm.replace(old, new)
            renamed = f"# KIND 는 '{old}' 공시를 '{new}' 이름으로 싣는다(지난 공시 포함) — '{report_nm}' 로 찾았다."
    try:
        limit = max(1, min(int(limit), 10000))
    except Exception:
        limit = 100
    try:
        st: dict = {}
        norm = _kind_norm(report_nm)
        queries = [t for t in KIND_TITLES if norm and norm in _kind_norm(t)]
        if report_nm not in queries and (" " in report_nm or not queries):
            queries.insert(0, report_nm)
        if len(queries) > 1:
            from concurrent.futures import ThreadPoolExecutor
            def _one(q):
                s1: dict = {}
                return kind.search(q, bgn=bgn or "", end=end or "", size=10000, days=120, status_out=s1), s1
            with ThreadPoolExecutor(min(4, len(queries))) as ex:
                parts = list(ex.map(lambda q: contextvars.copy_context().run(_one, q), queries))
            seen, hits = set(), []
            for rows, s1 in parts:
                for h in rows:
                    if h.get("acptno") not in seen and norm in _kind_norm(h.get("title")):
                        seen.add(h.get("acptno")); hits.append(h)
            hits.sort(key=lambda h: str(h.get("date") or ""), reverse=True)
            st = {"reason": "ok" if hits else "no_match", "total": len(hits), "queries": queries}
            hits = hits[:limit]
        else:
            hits = kind.search(queries[0], bgn=bgn or "", end=end or "",
                               size=limit, days=120, status_out=st)
        if not hits:
            return _kind_empty_msg(st, f"report_nm={report_nm}, bgn={bgn}, end={end}")
        saved = ""
        if workspace and len(hits) > KIND_SHOW:
            import csv
            name = re.sub(r"[^0-9A-Za-z가-힣]+", "_", report_nm)[:30]
            fp = Path(workspace) / ".agent-results" / f"kind_{name}_{re.sub(r'[^0-9]', '', bgn or '')}_{re.sub(r'[^0-9]', '', end or '')}.csv"
            fp.parent.mkdir(parents=True, exist_ok=True)
            with fp.open("w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow(["rcept_dt", "corp_name", "report_nm", "kind_acptno"])
                for h in hits:
                    w.writerow([h.get("date"), h.get("company"), h.get("title"), h.get("acptno")])
            saved = str(fp)
        from core.dart import kind_ids
        kind_ids.remember(workspace, hits)
        res = ["rcept_dt\tcorp_name\treport_nm\tkind_acptno\turl"]
        res.insert(0, "# " + kind_ids.NOTE)
        if renamed:
            res.insert(0, renamed)
        if saved:
            res.insert(0, f"# 전체 {len(hits):,}건을 CSV 로 저장: {saved} — 아래는 앞 {KIND_SHOW}건. "
                          "거르기·결합은 이 파일을 로컬에서(sqlite·pandas) 하라. 같은 검색을 다시 부르지 마라.")
            hits_show = hits[:KIND_SHOW]
        else:
            hits_show = hits
        for h in hits_show:
            res.append(f"{h.get('date')}\t{h.get('company')}\t{h.get('title')}\t{h.get('acptno')}\t"
                       f"{kind.viewer_url(h.get('acptno'))}")
        res.append("# kind_acptno 는 KIND 번호다. DART 원문은 dart_list_disclosures(corp_code, 같은 날 bgn=end)로 "
                   "rcept_no 를 확인한 뒤 부를 것. 받은 원문의 회사명·보고서명이 맞는지 확인할 것")
        total = st.get("total", -1)
        if isinstance(total, int) and total > len(hits):
            res.append(f"# KIND 전체 {total:,}건 중 {len(hits):,}건 표시 — "
                       f"limit 을 올리거나 기간을 나눠 재조회할 것")
        return ToolResult("\n".join(res))
    except Exception as e:
        return ToolResult(f"KIND 공시 검색 오류: {e}", is_error=True)


_STOCK_CODE = re.compile(r"(?<![0-9A-Z])A?([0-9][0-9A-Z]{5})(?![0-9A-Z])")


def stock_code(text: str) -> str:
    q = str(text or "").strip()
    m = _STOCK_CODE.search(q.upper())
    if m:
        return m.group(1)
    from core.dart.listed import find_corp
    hits = [c for c in find_corp(q) if c.get("stock")]
    exact = [c for c in hits if c["name"] == q]
    pick = exact or (hits if len(hits) == 1 else [])
    return pick[0]["stock"] if pick else ""


def stock_price_series(code: str, start: str, end: str, workspace: str = "", out: str = "") -> ToolResult:
    found = stock_code(code)
    if not found:
        return ToolResult(f"종목을 찾지 못했습니다: {code} (종목코드 6자리 또는 상장사 이름)", is_error=True)
    code = found
    s = re.sub(r"\D", "", str(start or ""))[:8]
    e = re.sub(r"\D", "", str(end or ""))[:8]
    if len(s) != 8 or len(e) != 8 or s > e:
        return ToolResult("기간은 YYYYMMDD 시작·종료(시작 ≤ 종료)로 주세요", is_error=True)
    url = (f"https://api.stock.naver.com/chart/domestic/item/{code}/day"
           f"?startDateTime={s}0000&endDateTime={e}0000")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=20) as r:
            rows = json.loads(r.read().decode("utf-8"))
    except Exception as ex:
        return ToolResult(f"시세 조회 오류: {ex}", is_error=True)
    if not isinstance(rows, list) or not rows:
        return ToolResult.from_data({"ok": False, "rows": 0, "reason": "해당 기간 시세 없음(상장 전이거나 코드 오류)"})
    import csv
    name = out or f"주가_일별_{code}_{s}_{e}.csv"
    base = Path(workspace) if workspace else Path.cwd()
    base.mkdir(parents=True, exist_ok=True)
    p = base / Path(name).name
    with p.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["거래일", "종가", "시가", "고가", "저가", "거래량", "외국인보유율"])
        for it in rows:
            w.writerow([it.get("localDate", ""), it.get("closePrice", ""), it.get("openPrice", ""),
                        it.get("highPrice", ""), it.get("lowPrice", ""), it.get("accumulatedTradingVolume", ""),
                        it.get("foreignRetentionRate", "")])
    closes = [float(it.get("closePrice") or 0) for it in rows if it.get("closePrice") is not None]
    return ToolResult.from_data({"ok": True, "code": code, "rows": len(rows), "file": p.name,
                       "first": rows[0].get("localDate"), "last": rows[-1].get("localDate"),
                       "close_first": rows[0].get("closePrice"), "close_last": rows[-1].get("closePrice"),
                       "close_max": max(closes) if closes else None, "close_min": min(closes) if closes else None,
                       "source": "네이버 증권 일봉(수정주가 여부 미확인 — 액면분할·병합 전후는 원문 확인)",
                       "limits": "휴장일 없음, 상장 전 기간은 비어 있음"})


_KRX_CACHE: dict = {}
_KRX_TTL = 3600
_KRX_SHOW = 80


def krx_listings(kind: str = "신규상장", bgn: str = "", end: str = "", workspace: str = "",
                 env: dict | None = None) -> ToolResult:
    import csv
    from datetime import date, timedelta
    from core import krx_listings as kx
    kind = "예비심사" if "예비" in str(kind or "") or "심사" in str(kind or "") else "신규상장"
    e = re.sub(r"\D", "", str(end or ""))[:8] or date.today().strftime("%Y%m%d")
    s = re.sub(r"\D", "", str(bgn or ""))[:8] or (date.today() - timedelta(days=365)).strftime("%Y%m%d")
    if len(s) != 8 or len(e) != 8 or s > e:
        return ToolResult("기간은 YYYYMMDD 시작·종료(시작 ≤ 종료)로 주세요", is_error=True)
    iso = lambda d: f"{d[:4]}-{d[4:6]}-{d[6:]}"
    key = (kind, s, e)
    from core import execution, reuse
    review = execution.review()
    hit = _KRX_CACHE.get(key)
    if review and review.requires_refresh(key):
        hit = None
    if hit and 0 <= time.time() - hit[0] < _KRX_TTL:
        rows = hit[1]
        reuse.measure("KIND", 1, 0)
    else:
        try:
            rows = kx.fetch_review(iso(s), iso(e)) if kind == "예비심사" else kx.fetch_listings_by_market(iso(s), iso(e))
        except Exception as ex:
            return ToolResult(f"거래소 목록 조회 오류: {type(ex).__name__}: {ex} — 망이 거래소(kind.krx.co.kr)를 막으면 "
                              f"kind_search_disclosures('신규상장') 공시 목록으로 대신한다", is_error=True)
        _KRX_CACHE[key] = (time.time(), rows)
        reuse.measure("KIND", 0, 1)
        if review:
            review.mark_current(key)
    if not rows:
        return ToolResult.from_data({"ok": True, "rows": 0, "reason": f"{iso(s)}~{iso(e)} 에 해당 목록 없음"})
    num = lambda v: re.sub(r"[,\s]", "", str(v or "")).strip("-")
    spac = lambda n: "Y" if re.search(r"스팩|기업인수목적", str(n or "")) else "N"
    if kind == "신규상장":
        head = ["시장", "회사명", "종목코드", "상장일", "상장유형", "증권구분", "공모가", "공모금액_천원", "최초상장주식수",
                "액면가", "스팩", "업종", "주선인", "국적", "주요제품"]
        table = [[r.get("market", ""), r.get("corp_name", ""), r.get("stock_code", ""), r.get("listing_date", ""),
                  r.get("listing_type", ""), r.get("secu_group", ""), num(r.get("offer_price")),
                  num(r.get("offer_amount_k")), num(r.get("initial_shares")), num(r.get("par_value")),
                  spac(r.get("corp_name")), r.get("industry", ""), r.get("underwriter", ""), r.get("nationality", ""),
                  r.get("main_product", "")] for r in rows]
        table.sort(key=lambda t: (t[3], t[1]))
        head.append("고유번호")
        try:
            from core.dart import corp_resolve
            newest = sorted(table, key=lambda t: t[3], reverse=True)
            got = corp_resolve.resolve([(t[2], t[1]) for t in newest], env=env, verify=env is not None)
        except Exception:
            got = {}
        for t in table:
            t.append((got.get(t[2]) or {}).get("corp_code", ""))
        blank = sum(1 for t in table if not t[-1])
        show, note = 7, ("공모가가 비었거나 0 이면 공모 없이 상장한 경우(이전상장·재상장·분할 등)다. 고유번호 열은 종목코드로 "
                         "확정한 DART 고유번호라 회사마다 다시 검색하거나 확인하지 않는다"
                         + (f"(빈 칸 {blank}곳만 dart_search_corp 로 찾는다)" if blank else "") + ". 시세는 종목코드로 받는다.")
    else:
        head = ["시장구분", "회사명", "상장유형", "청구일", "결과확정일", "심사결과", "주선인", "스팩"]
        table = [[r.get("market", ""), r.get("corp_name", ""), r.get("listing_type", ""), r.get("prelim_apply_date", ""),
                  r.get("prelim_approve_date", ""), r.get("review_result", ""), r.get("underwriter", ""),
                  spac(r.get("corp_name"))] for r in rows]
        table.sort(key=lambda t: (t[3], t[1]))
        show, note = 8, "상장을 마치지 않은 회사(심사중·철회·미승인)가 포함된다. 고유번호·종목코드는 없다."
    saved = ""
    if workspace:
        fp = Path(workspace) / ".agent-results" / f"거래소_{kind}_{s}_{e}.csv"
        fp.parent.mkdir(parents=True, exist_ok=True)
        import io
        from core.fsatomic import write_bytes
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer)
        writer.writerow(head)
        writer.writerows(table)
        write_bytes(fp, buffer.getvalue().encode("utf-8-sig"))
        saved = f".agent-results/{fp.name}"
    lines = [f"# 거래소 {kind} {iso(s)}~{iso(e)} · {len(table)}건" + (f" · 전체 열은 CSV: {saved}" if saved else ""),
             f"# {note}",
             f"# 답변의 근거 표기: 한국거래소 KIND {'신규상장기업현황' if kind == '신규상장' else '상장예비심사 현황'}"
             f"({iso(s)}~{iso(e)}, 조회일 {date.today().isoformat()})"
             + (" · 고유번호는 DART 고유번호 목록과 기업개황" if kind == "신규상장" else "")]
    if kind == "신규상장":
        by = {}
        for t in table:
            by[t[0] or "미상"] = by.get(t[0] or "미상", 0) + 1
        lines.append("# 시장별: " + " · ".join(f"{k} {v}" for k, v in by.items())
                     + f" · 스팩 {sum(1 for t in table if t[10] == 'Y')}")
        cols = [0, 1, 2, 3, 4, 6, 10, len(head) - 1]
    else:
        cols = list(range(show))
    if len(table) > _KRX_SHOW:
        lines.append(f"# 아래는 앞 {_KRX_SHOW}건. 거르기·결합은 CSV 를 로컬에서 하라. 같은 조회를 다시 부르지 마라.")
    lines.append("\t".join(head[i] for i in cols))
    lines += ["\t".join(str(t[i]) for i in cols) for t in table[:_KRX_SHOW]]
    return ToolResult("\n".join(lines))


def naver_stock_info(query: str) -> ToolResult:
    try:
        code = stock_code(query)
        if not code:
            return ToolResult(f"종목을 찾지 못했습니다: {query} (종목코드 6자리 또는 상장사 이름)", is_error=True)
        url = f"https://m.stock.naver.com/api/stock/{code}/integration"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as r:
            data = json.loads(r.read().decode("utf-8"))
            return ToolResult(json.dumps(data, ensure_ascii=False, indent=2)[:3000])
    except Exception as e:
        return ToolResult(f"네이버 증권 정보 조회 오류: {e}", is_error=True)

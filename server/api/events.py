from __future__ import annotations

import re

from fastapi import APIRouter, HTTPException, Query, Body

from core.dart import opendart
from core.rules import calendar as cr
from core import settings_store as ss
from core.config import Settings

router = APIRouter(tags=["events"])


def _dart_cfg() -> dict:
    st = Settings.load()
    cfg = opendart.load_config()
    cfg["opendart_api_keys"] = ss.load_secrets().get("opendart_api_keys") or cfg.get("opendart_api_keys") or []
    cfg["_has_key"] = bool(cfg["opendart_api_keys"])
    if st.company.get("listing_date"):
        cfg["our_listing_date"] = st.company["listing_date"]
    return cfg


@router.get("/api/events")
def list_events():
    evs = []
    for e in cr.EVENTS:
        dm = cr.get_dart_mapping(e["id"])
        evs.append({"id": e["id"], "category": e.get("category", ""), "name": e.get("name", ""),
                    "baseLabel": e.get("baseLabel", ""),
                    "criteria": cr.EVENT_CRITERIA.get(e["id"], ""),
                    "detailTy": dm.get("detailTy"),
                    "searchName": dm.get("searchName") or e.get("name", ""),
                    "disclosures": [{"name": d["name"], "authority": d["authority"],
                                     "deadlineLabel": cr.deadline_mode_label(d["deadline"]),
                                     "legalBasis": d.get("legalBasis", "")}
                                    for d in e.get("disclosures", [])]})
    return {"ok": True, "categories": cr.list_categories(), "events": evs}


@router.get("/api/deadlines")
def deadlines(event: str = Query(...), base: str = Query(...)):
    try:
        return cr.compute_event_deadlines(event, base)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/api/periodic")
def periodic(year: int = Query(...)):
    comp = Settings.load().company
    profile = {"fiscalYearEndMonth": int(comp.get("fiscal_year_end_month") or 12),
               "listingDate": comp.get("listing_date") or None,
               "ifrs": comp.get("ifrs", True)}
    return {"ok": True, "year": year, "schedule": cr.generate_periodic_schedule(year, profile)}


@router.get("/api/similar")
def similar(name: str = Query(""), category: str = Query(""), detail_ty: str = Query("")):
    cfg = _dart_cfg()
    if not cfg.get("opendart_api_keys"):
        raise HTTPException(400, "DART OpenAPI 키가 필요합니다 — 환경설정에서 등록하세요.")
    if not name:
        raise HTTPException(400, "name 이 필요합니다(절차의 searchName 사용).")
    try:
        return opendart.similar_by_name(name, category, cfg=cfg, detail_ty=detail_ty or None)
    except Exception as e:
        raise HTTPException(502, f"유사사례 조회 실패: {e}")


def _win(when: str, base: str, span: str, base2: str = "") -> tuple[str, str, str]:
    import datetime as _dt
    today = _dt.date.today()
    fmt = "%Y%m%d"

    def d(s: str):
        s = (s or "").replace(".", "-").replace("/", "-").strip()
        for f in ("%Y-%m-%d", "%Y-%m", "%Y"):
            try:
                return _dt.datetime.strptime(s, f).date()
            except Exception:
                continue
        return None

    try:
        months = max(1, int(str(span or "6").strip()))
    except Exception:
        months = 6
    b = d(base)
    if when == "between":
        b2 = d(base2)
        if b and b2:
            if b > b2:
                b, b2 = b2, b
            return b.strftime(fmt), b2.strftime(fmt), f"{b} ~ {b2}"
        if b:
            return b.strftime(fmt), today.strftime(fmt), f"{b} 이후"
        if b2:
            return b2.replace(year=b2.year - 3).strftime(fmt), b2.strftime(fmt), f"{b2} 이전"
    if when == "after" and b:
        return b.strftime(fmt), today.strftime(fmt), f"{b} 이후"
    if when == "before" and b:
        start = b.replace(year=b.year - 3)
        return start.strftime(fmt), b.strftime(fmt), f"{b} 이전"
    if when == "around" and b:
        days = months * 30
        s = b - _dt.timedelta(days=days)
        e = min(today, b + _dt.timedelta(days=days))
        return s.strftime(fmt), e.strftime(fmt), f"{b} 전후 {months}개월"
    start = today - _dt.timedelta(days=365)
    return start.strftime(fmt), today.strftime(fmt), "최근 1년"


EVENT_FIELDS = {"listing": ("listing_date", "상장일"),
                "apply": ("apply_date", "예비심사 청구일"),
                "approve": ("approve_date", "심사 승인일")}
EVENT_YEARS = 3


def _add_months(d, m: int):
    import datetime as _dt
    y, mo = divmod((d.year * 12 + (d.month - 1)) + m, 12)
    day = min(d.day, [31, 29 if (y % 4 == 0 and (y % 100 or y % 400 == 0)) else 28,
                      31, 30, 31, 30, 31, 31, 30, 31, 30, 31][mo])
    return _dt.date(y, mo + 1, day)


def _ev_date(v):
    import datetime as _dt
    t = str(v or "").replace(".", "-").replace("/", "-").strip()[:10]
    try:
        return _dt.datetime.strptime(t, "%Y-%m-%d").date()
    except Exception:
        return None


def event_order(event: str, m_from: int, m_to: int):
    import datetime as _dt
    from core.dart import listed
    field, _ko = EVENT_FIELDS.get(event, ("", ""))
    if not field:
        return []
    today = _dt.date.today()
    floor = _dt.date(today.year - EVENT_YEARS, today.month, 1)
    rows = []
    for c in listed.load():
        d = _ev_date(c.get(field))
        cc = str(c.get("corp_code") or "").strip()
        if d is None or d < floor or not cc:
            continue
        b, e = _add_months(d, m_from), min(_add_months(d, m_to), today)
        if b > e:
            continue
        rows.append((d, cc, str(c.get("name") or ""),
                     b.strftime("%Y%m%d"), e.strftime("%Y%m%d")))
    rows.sort(reverse=True)
    return [(cc, nm, b, e) for _d, cc, nm, b, e in rows]


def event_windows(event: str, m_from: int, m_to: int):
    import datetime as _dt
    from core.dart import listed
    field, ko = EVENT_FIELDS.get(event, ("", ""))
    if not field:
        return {}, ("", ""), ""
    today = _dt.date.today()
    floor = _dt.date(today.year - EVENT_YEARS, today.month, 1)
    wins, lo, hi = {}, None, None
    for c in listed.load():
        d = _ev_date(c.get(field))
        if d is None or d < floor:
            continue
        b, e = _add_months(d, m_from), _add_months(d, m_to)
        key = str(c.get("corp_code") or "").strip()
        if key:
            wins[key] = (b, e)
        nm = str(c.get("name") or "").strip()
        if nm:
            wins.setdefault("n:" + nm, (b, e))
        lo = b if lo is None or b < lo else lo
        hi = e if hi is None or e > hi else hi
    if not wins:
        return {}, ("", ""), ""
    hi = min(hi, today)
    lo = max(lo, _dt.date(today.year - EVENT_YEARS - 1, today.month, 1))
    sgn = lambda n: (f"+{n}" if n > 0 else str(n))
    span_ko = (f"{ko} 기준 {sgn(m_from)}~{sgn(m_to)}개월"
               f" · 대상 {sum(1 for k in wins if not k.startswith('n:')):,}곳"
               f" · 훑은 기간 {lo} ~ {hi}")
    return wins, (lo.strftime("%Y%m%d"), hi.strftime("%Y%m%d")), span_ko


@router.post("/api/similar/search")
def similar_search(payload: dict = Body(default={})):
    p0 = payload or {}
    if str(p0.get("nl") or "").strip():
        from server.api.ask import start_job, step

        def _w(job):
            step(job, "접수 · 말로 준 조건 해석")
            out = _similar_search_impl(p0, job=job)
            step(job, f"검색 완료 · {out.get('total', 0)}건")
            return out

        return {"ok": True,
                "ask": start_job("유사사례 검색", str(p0.get("name") or ""), _w)["id"]}
    return _similar_search_impl(p0)


def _similar_search_impl(payload: dict, job: dict | None = None):
    from core.dart import listed
    p = payload or {}
    name = str(p.get("name") or "").strip()
    if not name:
        raise HTTPException(400, "서식 이름이 필요합니다.")
    cfg = _dart_cfg()
    if not cfg.get("opendart_api_keys"):
        raise HTTPException(400, "DART OpenAPI 키가 필요합니다 — 환경설정에서 등록하세요.")

    when = str(p.get("when") or "recent")
    markets = [str(m).upper() for m in (p.get("markets") or [])]
    metric = str(p.get("metric") or "")
    cmp_ = str(p.get("cmp") or "gte")
    nl = str(p.get("nl") or "").strip()
    ai_note = ""
    if nl:
        got = _nl_to_filters(nl, job=job)
        if got:
            ai_note = got.get("why") or ""
            fill = {k: v for k, v in got.items()
                    if k != "why" and v not in (None, "", [])}
            if str(p.get("when") or "recent") != "recent":
                for k in ("when", "base", "span", "base2"):
                    fill.pop(k, None)
            if str(p.get("when") or "") == "event":
                for k in ("event", "evfrom", "evto"):
                    fill.pop(k, None)
            if markets:
                fill.pop("markets", None)
            if metric:
                for k in ("metric", "cmp", "v1", "v2"):
                    fill.pop(k, None)
            if fill.get("event"):
                ev_map = {"상장일": "listing", "listing": "listing",
                          "예비심사 청구일": "apply", "청구일": "apply", "apply": "apply",
                          "심사 승인일": "approve", "승인일": "approve",
                          "approve": "approve"}
                fill["event"] = ev_map.get(str(fill["event"]).strip(),
                                           str(fill["event"]).strip())
            when = fill.get("when") or when
            p = {**p, **fill}
            markets = [str(m).upper() for m in (fill.get("markets") or markets)]
            metric = fill.get("metric") or metric
            cmp_ = fill.get("cmp") or cmp_

    def num(x):
        try:
            return float(str(x).replace(",", "").strip()) * 100_000_000
        except Exception:
            return None

    v1, v2 = num(p.get("v1")), num(p.get("v2"))
    ev_wins = {}
    if when == "event":
        try:
            m_from = int(str(p.get("evfrom") or 0))
            m_to = int(str(p.get("evto") or 6))
        except Exception:
            m_from, m_to = 0, 6
        if m_from > m_to:
            m_from, m_to = m_to, m_from
        ev_wins, (bgn, end), when_ko = event_windows(str(p.get("event") or ""),
                                                     m_from, m_to)
        if not ev_wins:
            raise HTTPException(400,
                                "그 이벤트의 날짜를 가진 회사가 없습니다 — 환경설정에서 "
                                "상장사 자료를 갱신하거나 다른 기준을 고르세요.")
    else:
        bgn, end, when_ko = _win(when, str(p.get("base") or ""),
                                 str(p.get("span") or ""), str(p.get("base2") or ""))

    try:
        cap = max(1, min(int(p.get("count") or 20), 200))
    except Exception:
        cap = 20
    detail = str(p.get("detail_ty") or "") or None
    import threading as _th
    _kind_out = {"rows": []}

    def _kind_search():
        try:
            from core.dart import kind as _kind
            _kind_out["rows"] = _kind.search(name, size=min(200, cap * 10),
                                             bgn=bgn, end=end)
        except Exception:
            _kind_out["rows"] = []
    _kind_th = _th.Thread(target=_kind_search, daemon=True)
    _kind_th.start()
    route_ko = ""
    if ev_wins:
        import datetime as _dt
        order = event_order(str(p.get("event") or ""), m_from, m_to)
        days = max(1, (_dt.datetime.strptime(end, "%Y%m%d")
                       - _dt.datetime.strptime(bgn, "%Y%m%d")).days)
        pty = opendart.CAT_TO_PBLNTF.get(str(p.get("category") or ""), "B")
        avg = opendart.probe_pages_span(cfg["opendart_api_keys"], bgn, end,
                                        pblntf_ty=pty, detail_ty=detail, samples=4)
        nwin = opendart.window_count(bgn, end)
        broad_calls = int(nwin * avg) if avg > 0 else 0
        route = opendart.pick_route(broad_calls, len(order))
        if route == "peer":
            rows, used, seen_n = opendart.by_company(
                cfg["opendart_api_keys"], name, order, detail_ty=detail, want=cap)
            raw = {"all": rows, "peers_flat": []}
            left = len(order) - seen_n
            route_ko = (f"회사별 {seen_n:,}곳 조회({used:,}회)"
                        + (f" · {left:,}곳 남김" if left > 0 else ""))
        else:
            fetch_n = min(200, cap * 10)
            raw = opendart.similar_by_name(name, str(p.get("category") or ""), cfg=cfg,
                                           detail_ty=detail, bgn=bgn, end=end,
                                           recent=fetch_n, with_peers=False)
            route_ko = f"전체시장 훑기({broad_calls:,}회)"
    else:
        raw = opendart.similar_by_name(name, str(p.get("category") or ""), cfg=cfg,
                                       detail_ty=detail, bgn=bgn, end=end, recent=cap,
                                       with_peers=False)
        fetch_n = cap
    items = []
    for key in ("all", "peers_flat", "items"):
        v = raw.get(key) if isinstance(raw, dict) else None
        if isinstance(v, list):
            items += [x for x in v if isinstance(x, dict) and
                      (x.get("rcpNo") or x.get("url") or x.get("reportNm"))]
    seen, uniq = set(), []
    for it in items:
        k = str(it.get("rcpNo") or it.get("url") or it.get("reportNm"))
        if k in seen:
            continue
        seen.add(k)
        uniq.append(it)

    kind_n = 0
    try:
        from core.dart import kind as _kind
        _kind_th.join(timeout=120)
        krows = _kind_out["rows"] or []
        for k in krows:
            uniq.append({"acptno": k.get("acptno"), "reportNm": k.get("title") or "",
                         "company": k.get("company") or "", "date": k.get("date") or "",
                         "url": _kind.viewer_url(str(k.get("acptno") or "")),
                         "src": "KIND"})
        kind_n = len(krows)
    except Exception:
        pass

    def _sig(it) -> str:
        t = re.sub(r"\[[^\]]*\]", "", str(it.get("reportNm") or ""))
        t = re.sub(r"\s+|\(.*?\)", "", t)
        d = str(it.get("date") or "").replace("-", "").replace(".", "")[:8]
        return f"{str(it.get('company') or '').strip()}|{d}|{t}"
    sig_seen, merged = set(), []
    for it in uniq:
        g = _sig(it)
        if g in sig_seen:
            continue
        sig_seen.add(g)
        merged.append(it)
    dropped = len(uniq) - len(merged)
    uniq = merged

    kw_extra = re.sub(r"[^가-힣0-9A-Za-z]", "", str(p.get("kw") or ""))
    kw_note = ""
    if kw_extra:
        before_kw = len(uniq)
        uniq = [it for it in uniq
                if kw_extra in re.sub(r"[^가-힣0-9A-Za-z]", "",
                                      str(it.get("reportNm") or ""))]
        kw_note = f"제목에 '{kw_extra}' 포함({before_kw}건 중 {len(uniq)}건)"

    def _in_win(it) -> bool:
        d = str(it.get("date") or "").replace("-", "").replace(".", "")[:8]
        if not d:
            return True
        if not ev_wins:
            return bgn <= d <= end
        w = (ev_wins.get(str(it.get("corpCode") or "").strip())
             or ev_wins.get("n:" + str(it.get("company") or "").strip()))
        if not w:
            return False
        return w[0].strftime("%Y%m%d") <= d <= w[1].strftime("%Y%m%d")
    uniq = [it for it in uniq if _in_win(it)]

    idx = listed.by_corp()
    name_idx = {str(c.get("name") or ""): c for c in listed.load()}
    out = []
    for it in uniq:
        comp = idx.get(str(it.get("corpCode") or "")) or name_idx.get(str(it.get("company") or ""))
        if markets or metric:
            if not comp:
                continue
            if not listed.matches(comp, markets, metric, cmp_, v1, v2):
                continue
        if comp:
            it = {**it, "market": comp.get("market") or "",
                  "scale": _scale_ko(comp, metric)}
        out.append(it)

    bits = [when_ko]
    if markets:
        ko = {"KOSPI": "코스피", "KOSDAQ": "코스닥", "KONEX": "코넥스", "UNLISTED": "비상장"}
        bits.append("·".join(ko.get(m, m) for m in markets))
    if metric:
        mk = {"assets": "자산", "revenue": "매출", "profit": "영업이익"}.get(metric, metric)
        ck = {"gte": "이상", "lte": "이하", "between": "사이"}.get(cmp_, cmp_)
        amt = " ~ ".join(str(x) for x in (p.get("v1"), p.get("v2")) if x)
        bits.append(f"{mk} {amt}억 {ck}")
    if kw_note:
        bits.append(kw_note)
    if route_ko:
        bits.append(route_ko)
    if kind_n:
        bits.append(f"DART+거래소{f' · 중복 {dropped}건 제외' if dropped else ''}")
    if ai_note:
        bits.append(f"AI 해석: {ai_note}")
    note = ""
    if not out:
        note = "조건에 맞는 사례가 없습니다 — 기간을 넓히거나 규모 조건을 풀어 보세요."
        if kw_extra:
            note += (f" 이 서식은 제목에 '{kw_extra}' 구분이 드러나지 않을 수 "
                     "있습니다 — 해당 구분이 들어간 서식(예: 임시주주총회 관련 "
                     "거래소 서식)으로 검색해 보세요.")
        if metric and listed.stale():
            note += " (상장사 재무가 오래됐습니다 — 환경설정에서 갱신하세요)"
    raw_meta = listed._load_raw()
    return {"ok": True, "items": out[:cap], "count": cap, "total": len(out),
            "applied": " · ".join(bits), "note": note,
            "fy_end": (raw_meta.get("fy_end_common") or raw_meta.get("fy_end") or "")
                      if metric else "",
            "listed_updated": listed.updated_at()}


def _scale_ko(comp: dict, metric: str) -> str:
    v = comp.get(metric or "assets")
    if not isinstance(v, (int, float)):
        return ""
    mk = {"assets": "자산", "revenue": "매출", "profit": "영업이익"}.get(metric or "assets", "")
    return f"{mk} {v / 100_000_000:,.0f}억"


def _nl_to_filters(text: str, job: dict | None = None) -> dict:
    import json as _j
    from core.config import Settings
    from core import settings_store as ss
    from server.adapters.agent import api_runner as ar
    from server.adapters.agent.engines import resolve_model
    st = Settings.load()
    key = (ss.load_secrets().get(f"{st.engine}_api_key") or "")
    if ar.needs_key(st.engine) and not key:
        return {}
    prompt = (
        "다음 한국어 조건을 공시 유사사례 검색 필터로 바꿔라. **대상 회사 범위를 "
        "좁히는 조건(시장·규모)부터 잡고**, 시점은 그다음이다. 모르는 값은 비워라. "
        "'상장일부터 N개월'처럼 **회사별 기준일**을 말하면 when=event 로 하고 "
        "event 에 기준 이벤트명(상장일 등), evfrom/evto 에 개월 구간을 적어라 — "
        "날짜 모드로 뭉개지 마라.\n\n"
        f"[조건] {text}\n\n"
        "[출력 — JSON 하나만]\n"
        '{"when":"recent|after|before|around|event","base":"YYYY-MM-DD","span":"개월수",'
        '"event":"listing(상장일)|apply(예비심사 청구일)|approve(심사 승인일)",'
        '"evfrom":"개월(정수)","evto":"개월(정수)",'
        '"markets":["KOSPI","KOSDAQ","KONEX","UNLISTED"],'
        '"metric":"assets|revenue|profit|","cmp":"gte|lte|between",'
        '"v1":"억원","v2":"억원",'
        '"kw":"결과 제목에 반드시 들어가야 할 낱말(임시·정기 등, 없으면 비움)",'
        '"why":"어떻게 해석했는지 한 줄"}')
    try:
        if job is not None:
            from server.api.ask import ask_in_job
            raw = ask_in_job(job, prompt, what="조건 해석")
        else:
            raw = ar.ask_once(st.engine, key, resolve_model(st.engine, st.model),
                              prompt, tid="similar-filter")
        s = raw.strip()
        i, j = s.find("{"), s.rfind("}")
        return _j.loads(s[i:j + 1]) if i >= 0 and j > i else {}
    except Exception:
        return {}

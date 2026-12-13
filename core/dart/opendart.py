#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations

def _kd_home():
    from core.runtime import home as _h
    return _h()


import argparse
import hashlib
import html
import json
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from datetime import date, timedelta
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
CFG_DIR = ROOT / "config"
CATALOG = ROOT / "data" / "catalog" / "catalog.json"
PEERS_FILE = ROOT / "data" / "reference" / "listed_companies.json"
CACHE_DIR = _kd_home() / "cache" / "opendart"
CACHE_TTL = 6 * 3600

LIST_URL = "https://opendart.fss.or.kr/api/list.json"
DOC_URL = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo="
SEARCH_URL = "https://dart.fss.or.kr/dsab007/detailSearch.ax"

MAJOR_TO_PBLNTF = {
    "정기공시": "A", "주요사항보고": "B", "발행공시": "C", "지분공시": "D",
    "기타공시": "E", "외부감사관련": "F", "펀드공시": "G", "자산유동화": "H",
    "공정위": "J",
}
CODE_TO_DETAIL = {
    "00634": "D002",
    "00636": "D001", "00637": "D001",
    "00681": "E001", "00683": "E001",
    "00691": "E002", "00693": "E002",
    "11332": "B001", "11333": "B001",
}


def load_config() -> dict:
    local = CFG_DIR / "settings.local.json"
    example = CFG_DIR / "settings.example.json"
    path = local if local.exists() else example
    try:
        cfg = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        cfg = {}
    env_keys = [k.strip() for k in re.split(r"[\n,]+", os.environ.get("OPENDART_API_KEY", ""))
                if k.strip()]
    keys = env_keys + [k for k in (cfg.get("opendart_api_keys") or []) if k and "입력" not in k]
    seen = set()
    cfg["opendart_api_keys"] = [k for k in keys if not (k in seen or seen.add(k))]
    try:
        baked = json.loads(PEERS_FILE.read_text(encoding="utf-8")).get("companies", [])
    except Exception:
        baked = []
    if baked:
        cfg["peer_companies"] = baked
    else:
        cfg["peer_companies"] = cfg.get("peer_companies") or []
    cfg["_from"] = str(path) + ("+env" if env_keys else "")
    cfg["_has_key"] = bool(cfg["opendart_api_keys"])
    return cfg


def _cache_file(key: str) -> Path:
    ascii_part = re.sub(r"[^A-Za-z0-9_]", "", key)[:40]
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]
    return CACHE_DIR / f"{ascii_part}_{digest}.json"


def _cache_get(key: str, ttl: float | None = None):
    f = _cache_file(key)
    if f.exists() and (time.time() - f.stat().st_mtime) < (ttl or CACHE_TTL):
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None


def _cache_put(key: str, val) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    from core import fsatomic
    fsatomic.write_text(_cache_file(key), json.dumps(val, ensure_ascii=False))


def _norm(s: str) -> str:
    return re.sub(r"[^가-힣0-9]", "", str(s or ""))


def _fmt_date(s: str) -> str:
    s = str(s or "")
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) == 8 else s


def _http_json(url: str, timeout: int = 20) -> dict:
    from core.dart.client import request_url
    return request_url(url, timeout)


_PAGE_CAP = 8
_PAGE_WORKERS = 4
_CORP_SEM = threading.BoundedSemaphore(4)


def _months_back(epoch: float, n: int = 3) -> float:
    t = time.localtime(epoch)
    y, m = divmod((t.tm_year * 12 + (t.tm_mon - 1)) - n, 12)
    day = min(t.tm_mday, [31, 29 if (y % 4 == 0 and (y % 100 or y % 400 == 0)) else 28,
                          31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m])
    return time.mktime((y, m + 1, day, 12, 0, 0, 0, 0, -1))


def _ymd(s: str):
    try:
        return time.mktime(time.strptime(str(s).strip(), "%Y%m%d"))
    except Exception:
        return None


def query_disclosures(keys: list[str], *, keyword: str, corp_code: str | None = None,
                      pblntf_ty: str | None = None, detail_ty: str | None = None,
                      recent: int = 5, days: int = 180,
                      bgn: str | None = None, end: str | None = None,
                      page_cap: int = 0,
                      status_out: dict | None = None) -> list[dict]:
    def _stat(reason: str, **kw):
        if status_out is not None:
            status_out.clear(); status_out["reason"] = reason; status_out.update(kw)
    keys = [k for k in (keys or []) if k and "입력" not in k]
    if not keys:
        _stat("no_key")
        return []
    if not corp_code and bgn and end:
        _b, _e = _ymd(bgn), _ymd(end)
        if _b is not None and _e is not None and _b < _months_back(_e, 3):
            wins: list = []
            cur = _e
            while cur > _b:
                w_bgn = max(_b, _months_back(cur, 3) + 86400)
                wins.append((time.strftime("%Y%m%d", time.localtime(w_bgn)),
                             time.strftime("%Y%m%d", time.localtime(cur))))
                cur = w_bgn - 86400

            def _one_win(w):
                return query_disclosures(
                    keys, keyword=keyword, pblntf_ty=pblntf_ty, detail_ty=detail_ty,
                    recent=recent, page_cap=page_cap, bgn=w[0], end=w[1])

            picks_all: list = []
            seen_rn: set = set()

            def _absorb(rows):
                for it in rows:
                    if it["url"] in seen_rn:
                        continue
                    seen_rn.add(it["url"])
                    picks_all.append(it)

            _absorb(_one_win(wins[0]))
            rest = wins[1:]
            if rest and len(picks_all) < recent:
                import concurrent.futures as _cf
                with _cf.ThreadPoolExecutor(max_workers=min(4, len(rest))) as ex:
                    futures = [ex.submit(copy_context().run, _one_win, w) for w in rest]
                    for rows in (f.result() for f in futures):
                        _absorb(rows)
            return picks_all[:recent]
    if not corp_code and not (bgn and end):
        span = min(max(int(days or 90), 90), 365)
        span = min(span, 180)
        if span > 90:
            picks_all2: list = []
            seen_rn2: set = set()
            now_t = time.time()
            offset = 0
            while offset < span and len(picks_all2) < recent:
                w_end = time.strftime("%Y%m%d", time.localtime(now_t - offset * 86400))
                w_bgn = time.strftime("%Y%m%d",
                                      time.localtime(now_t - min(offset + 90, span) * 86400))
                for it in query_disclosures(
                        keys, keyword=keyword, pblntf_ty=pblntf_ty, detail_ty=detail_ty,
                        recent=recent, bgn=w_bgn, end=w_end):
                    if it["url"] in seen_rn2:
                        continue
                    seen_rn2.add(it["url"])
                    picks_all2.append(it)
                offset += 90
            return picks_all2[:recent]
    if bgn and end:
        if bgn > end:
            return []
    else:
        if not corp_code:
            days = min(days, 90)
        end = time.strftime("%Y%m%d")
        bgn = time.strftime("%Y%m%d", time.localtime(time.time() - days * 86400))
    ck = f"ex_{corp_code or ''}_{detail_ty or ''}_{pblntf_ty or ''}_{_norm(keyword)}_{bgn}_{end}_{recent}_{page_cap}"
    from core import execution, reuse
    review = execution.review()
    hit = None if review and review.requires_refresh(ck) else _cache_get(ck)
    if hit is not None:
        reuse.measure("OpenDART", 1, 0)
        _stat("ok" if hit else "no_data", count=len(hit))
        return hit

    params = {"bgn_de": bgn, "end_de": end, "page_count": "100",
              "sort": "date", "sort_mth": "desc"}
    if corp_code:
        params["corp_code"] = corp_code
    if detail_ty:
        params["pblntf_detail_ty"] = detail_ty
    elif pblntf_ty:
        params["pblntf_ty"] = pblntf_ty
    nk = _norm(keyword)

    def _page(page_no):
        url = LIST_URL + "?" + urllib.parse.urlencode(
            {**params, "page_no": str(page_no), "crtfc_key": ",".join(keys)})
        if corp_code:
            with _CORP_SEM:
                return _http_json(url)
        return _http_json(url)

    data = _page(1)
    reuse.measure("OpenDART", 0, 1)
    if data.get("status") == "013":
        _cache_put(ck, [])
        if review:
            review.mark_current(ck)
        _stat("no_data")
        return []
    if not data.get("list"):
        raise RuntimeError("OpenDART 정상 응답에 공시 목록이 없습니다")
    rows = list(data.get("list") or [])
    try:
        total_page = int(data.get("total_page") or 1)
    except Exception:
        total_page = 1
    if (nk or recent > len(rows)) and total_page > 1:
        more = min(total_page, page_cap or _PAGE_CAP)
        got = {}
        with ThreadPoolExecutor(max_workers=_PAGE_WORKERS) as ex:
            futs = {ex.submit(_page, p): p for p in range(2, more + 1)}
            for f in futs:
                d2 = f.result()
                if d2 and d2.get("status") == "000" and d2.get("list"):
                    got[futs[f]] = d2["list"]
                else:
                    raise RuntimeError("OpenDART 추가 페이지를 받지 못했습니다. 결과를 저장하지 않았습니다.")
        for p in range(2, more + 1):
            rows.extend(got.get(p, []))

    picks, seen = [], set()

    def add(it):
        rn = it.get("rcept_no")
        if rn in seen:
            return
        seen.add(rn)
        picks.append({
            "company": it.get("corp_name", ""),
            "date": _fmt_date(it.get("rcept_dt")),
            "reportNm": re.sub(r"\s+", " ", it.get("report_nm", "")).strip(),
            "url": DOC_URL + str(rn),
        })
    for it in rows:
        if len(picks) >= recent:
            break
        nm = it.get("report_nm", "")
        if nk and nk not in _norm(nm):
            continue
        if nm.startswith("["):
            continue
        add(it)
    for it in rows:
        if len(picks) >= recent:
            break
        if not nk or nk in _norm(it.get("report_nm", "")):
            add(it)
    _cache_put(ck, picks)
    if review:
        review.mark_current(ck)
    _stat("ok", count=len(picks))
    return picks


VIEWER_URL = DOC_URL

def attachment_list(rcp_no: str, timeout: int = 15) -> list[str]:
    rcp_no = re.sub(r"\D", "", str(rcp_no or ""))
    if not rcp_no:
        return []
    ck = f"att_{rcp_no}"
    hit = _cache_get(ck)
    if hit is not None:
        return hit
    try:
        req = urllib.request.Request(VIEWER_URL + rcp_no, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            m = re.search(r"charset=([\w-]+)", r.headers.get("Content-Type", ""), re.I)
            enc = m.group(1) if m else "utf-8"
        page = raw.decode(enc, "replace")
    except Exception:
        return []
    sel = re.search(r'<select[^>]*id="att"[\s\S]*?</select>', page)
    if not sel:
        _cache_put(ck, [])
        return []
    names = []
    for val, txt in re.findall(r'<option\s+value="([^"]*)"[^>]*>([^<]*)</option>', sel.group(0)):
        if val == "null" or not val.strip():
            continue
        nm = html.unescape(re.sub(r"\s+", " ", txt)).strip()
        nm = re.sub(r"^\d{4}\.\d{2}\.\d{2}\s*", "", nm).strip()
        if nm and nm not in names:
            names.append(nm)
    _cache_put(ck, names)
    return names


KRX_PBLNTF_ORDER = ["I", "B", "C", "D", "E"]
_ATT_FETCH_CAP = 8


def similar_attachments(name: str, category: str = "", cfg: dict | None = None,
                        detail_ty: str | None = None,
                        pblntf_order: list[str] | None = None) -> dict:
    cfg = cfg or load_config()
    keys = cfg.get("opendart_api_keys") or []
    recent = int(cfg.get("recent_count", 5))
    days = int(cfg.get("lookback_days", 180))
    order = pblntf_order or (
        [CAT_TO_PBLNTF[category]] if category in CAT_TO_PBLNTF else list(KRX_PBLNTF_ORDER))
    first_hit = None
    fetched = 0
    for pty in order:
        hits = query_disclosures(keys, keyword=name, pblntf_ty=pty, detail_ty=detail_ty,
                                 recent=recent, days=days)
        if hits and first_hit is None:
            first_hit = hits[0]
        for h in hits:
            if fetched >= _ATT_FETCH_CAP:
                break
            m = re.search(r"rcpNo=(\d+)", h.get("url", ""))
            if not m:
                continue
            fetched += 1
            atts = attachment_list(m.group(1))
            if atts:
                return {"source": h, "attachments": atts, "pblntf_ty": pty,
                        "has_key": cfg.get("_has_key", False)}
        if fetched >= _ATT_FETCH_CAP:
            break
    return {"source": first_hit, "attachments": [], "pblntf_ty": None,
            "has_key": cfg.get("_has_key", False)}


def search_deeplink(detail_ty: str | None, report_name: str = "", days: int = 365) -> str:
    end = time.strftime("%Y.%m.%d")
    bgn = time.strftime("%Y.%m.%d", time.localtime(time.time() - days * 86400))
    q = {"currentPage": "1", "maxResults": "15", "maxLinks": "10",
         "sort": "date", "series": "desc",
         "startDate": bgn, "endDate": end}
    if detail_ty:
        q["publicType"] = detail_ty
    return SEARCH_URL + "?" + urllib.parse.urlencode(q)


def form_info(code: str) -> dict:
    from core.dart import catalog as _catalog

    info = _catalog.form_info(code)
    if info:
        cats = info.get("categories") or []
        major = cats[0].split(" > ")[0] if cats else ""
        minor = cats[0].split(" > ")[1] if (cats and " > " in cats[0]) else ""
        return {"major": major, "minor": minor, "name": info.get("name") or "",
                "pblntf_ty": MAJOR_TO_PBLNTF.get(major),
                "detail_ty": CODE_TO_DETAIL.get(code), "known": True}

    try:
        cat = json.loads(CATALOG.read_text(encoding="utf-8"))
    except Exception:
        cat = []
    for main in cat:
        for biz in main.get("businesses", []):
            for rpt in biz.get("reports", []):
                if rpt.get("code") == code:
                    return {
                        "major": main["name"], "minor": biz["name"],
                        "name": rpt["name"],
                        "pblntf_ty": MAJOR_TO_PBLNTF.get(main["name"]),
                        "detail_ty": CODE_TO_DETAIL.get(code), "known": True,
                    }
    return {"major": "", "minor": "", "name": "", "pblntf_ty": None,
            "detail_ty": None, "known": False}


OUR_LISTING_DEFAULT = ""
PEER_LISTED_WITHIN_DAYS = 5 * 365
PEER_QUERY_LIMIT = 120
PEER_MAX_WORKERS = 8


def _parse_ymd(s):
    s = str(s or "").strip()
    m = re.match(r"(\d{4})[-.]?(\d{1,2})?[-.]?(\d{1,2})?", s)
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2) or 1), int(m.group(3) or 1))
    except ValueError:
        return None


def similar_disclosures(code: str, cfg: dict | None = None) -> dict:
    fi = form_info(code)
    if not fi.get("known") or not fi.get("name"):
        return {"ok": False, "reason": "no_catalog", "items": [], "peers": [],
                "note": ("서식 카탈로그가 없어 유사사례를 조회하지 않았습니다 — "
                         "환경설정 공시 자료에서 'DART 서식 카탈로그'를 받으세요.")}
    return _similar(fi["name"], fi["pblntf_ty"], fi["detail_ty"], cfg=cfg, form=fi)


CAT_TO_PBLNTF = {"정기공시": "A", "지분공시": "D", "발행공시": "C", "외부감사관련": "F"}


_NAME_PTY = [
    (("사업보고서", "반기보고서", "분기보고서", "반기보고", "분기보고", "사업보고"), "A"),
    (("증권신고서", "일괄신고", "투자설명서", "증권발행실적"), "C"),
    (("주식등의대량보유", "임원ㆍ주요주주", "임원·주요주주", "소유상황보고"), "D"),
    (("감사보고서", "외부감사"), "F"),
]


def _pty_of_name(name: str) -> str:
    n = _norm(name)
    for words, pty in _NAME_PTY:
        if any(_norm(w) in n for w in words):
            return pty
    return ""


def similar_by_name(name: str, category: str = "", cfg: dict | None = None,
                    detail_ty: str | None = None,
                    bgn: str = "", end: str = "", recent: int = 0,
                    with_peers: bool = True) -> dict:
    pty = _pty_of_name(name) or CAT_TO_PBLNTF.get(category, "") or "B"
    fi = {"name": name, "major": category, "minor": "", "pblntf_ty": pty, "detail_ty": detail_ty}
    return _similar(name, pty, detail_ty, cfg=cfg, form=fi, bgn=bgn, end=end,
                    recent=recent, with_peers=with_peers)


_KW_ALIASES = {
    "영업양수도결정": "영업양",
    "주식교환ㆍ이전": "주식의포괄적교환",
    "타법인주식및출자증권취득결정": "타법인주식",
    "최대주주변경을수반하는주식담보": "최대주주변경을수반하는주식담보",
}


def _similar(kw: str, pblntf_ty, detail_ty, cfg: dict | None = None, form: dict | None = None,
             bgn: str = "", end: str = "", recent: int = 0,
             with_peers: bool = True) -> dict:
    cfg = cfg or load_config()
    keys = cfg.get("opendart_api_keys") or []
    recent = int(recent or cfg.get("recent_count", 5))
    days = int(cfg.get("lookback_days", 180))
    market_days = max(days, 365)

    win = {"bgn": bgn, "end": end} if (bgn and end) else {"days": market_days}
    all_hits = query_disclosures(
        keys, keyword=kw, pblntf_ty=pblntf_ty, detail_ty=detail_ty,
        recent=recent, **win)

    kw_used = kw
    if not all_hits:
        alias = _KW_ALIASES.get(_norm(kw)) or _KW_ALIASES.get(kw)
        if alias and _norm(alias) != _norm(kw):
            alt = query_disclosures(
                keys, keyword=alias, pblntf_ty=pblntf_ty, detail_ty=detail_ty,
                recent=recent, **win)
            if alt:
                all_hits, kw_used = alt, alias

    broad = (detail_ty in ("B001", "I001")) or (pblntf_ty == "B")
    if not all_hits and not broad:
        base = re.sub(r"\s*\([^()]*\)\s*$", "", kw).strip()
        if base and base != kw:
            alt = query_disclosures(
                keys, keyword=base, pblntf_ty=pblntf_ty, detail_ty=detail_ty,
                recent=recent, **win)
            if alt:
                all_hits, kw_used = alt, base

    our_listing = _parse_ymd(cfg.get("our_listing_date") or OUR_LISTING_DEFAULT)
    if our_listing is None:
        our_listing = date.today()
    today = date.today()
    elapsed_days = max(0, (today - our_listing).days)
    eligible = []
    for p in (cfg.get("peer_companies") or []):
        cc = str(p.get("corp_code", "")).strip()
        pl = _parse_ymd(p.get("listing_date"))
        if not cc or cc == "00000000" or pl is None:
            continue
        if (today - pl).days > PEER_LISTED_WITHIN_DAYS:
            continue
        eligible.append((pl, cc, p))
    eligible.sort(key=lambda t: t[0], reverse=True)
    eligible = eligible[:PEER_QUERY_LIMIT]

    def _one(item):
        pl, cc, p = item
        win_bgn = pl
        win_end = min(pl + timedelta(days=elapsed_days), today)
        hits = query_disclosures(
            keys, keyword=kw_used, corp_code=cc, detail_ty=detail_ty, recent=recent,
            bgn=win_bgn.strftime("%Y%m%d"), end=win_end.strftime("%Y%m%d"))
        return {"company": p.get("name", cc), "corp_code": cc,
                "listing_date": p.get("listing_date", ""),
                "window": f"{win_bgn.isoformat()}~{win_end.isoformat()}",
                "items": hits}

    peers = []
    if not with_peers:
        eligible = []
    if eligible:
        with ThreadPoolExecutor(max_workers=PEER_MAX_WORKERS) as ex:
            peers = list(ex.map(_one, eligible))

    flat = [{**it, "company": p["company"], "listing_date": p["listing_date"]}
            for p in peers for it in (p.get("items") or [])]
    flat.sort(key=lambda x: x.get("date", ""), reverse=True)
    seen, peers_flat = set(), []
    for it in flat:
        if it["company"] in seen:
            continue
        seen.add(it["company"])
        peers_flat.append(it)
        if len(peers_flat) >= recent:
            break

    return {
        "form": form or {"name": kw, "pblntf_ty": pblntf_ty, "detail_ty": detail_ty},
        "all": all_hits,
        "peers": peers,
        "peers_flat": peers_flat,
        "recent": recent,
        "peer_window": {"our_listing": our_listing.isoformat(),
                        "elapsed_days": elapsed_days,
                        "x_months": round(elapsed_days / 30)},
        "search_url": search_deeplink(detail_ty, kw),
        "has_key": cfg.get("_has_key", False),
    }


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="OpenDART 최근 유사 공시 조회")
    ap.add_argument("--code", required=True, help="서식코드 (예: 00634)")
    ap.add_argument("--peers", action="store_true", help="동종 회사별도 조회")
    args = ap.parse_args()

    cfg = load_config()
    r = similar_disclosures(args.code, cfg)
    fi = r["form"]
    print(f">> [{args.code}] {fi['name']}  ({fi['major']} > {fi['minor']})")
    print(f"   설정: {cfg['_from']} / 키: {'있음' if r['has_key'] else '없음(검색링크 폴백)'}")
    print(f"\n== 같은 서식 최근 {len(r['all'])}건 (전체) ==")
    for it in r["all"]:
        print(f"   {it['date']}  {it['company']}  | {it['reportNm']}\n      {it['url']}")
    if not r["all"]:
        print(f"   (결과 없음) 검색: {r['search_url']}")
    if args.peers:
        print("\n== 동종 회사 ==")
        for p in r["peers"]:
            print(f" - {p['company']} ({p['corp_code']}): {len(p['items'])}건")
            for it in p["items"]:
                print(f"     {it['date']}  {it['reportNm']}  {it['url']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


SEARCH_CALL_BUDGET = 1000
PEER_WORKERS = 12

BROAD_CALLS_PER_SEC = 10
PEER_CALLS_PER_SEC = 30


def pick_route(broad_calls: int, peer_calls: int) -> str:
    if broad_calls <= 0:
        return "peer"
    if peer_calls <= 0:
        return "broad"
    return "broad" if (broad_calls / BROAD_CALLS_PER_SEC) <= (peer_calls / PEER_CALLS_PER_SEC) else "peer"


PROBE_TTL = 30 * 86400


def probe_pages(keys: list[str], bgn: str, end: str,
                pblntf_ty: str | None = None, detail_ty: str | None = None) -> int:
    keys = [k for k in (keys or []) if k and "입력" not in k]
    if not keys:
        return 0
    live = str(end) >= time.strftime("%Y%m%d")
    ck = f"probe_{pblntf_ty or ''}_{detail_ty or ''}_{bgn}_{end}"
    if not live:
        hit = _cache_get(ck, PROBE_TTL)
        if isinstance(hit, int):
            return hit
    params = {"bgn_de": bgn, "end_de": end, "page_count": "100", "page_no": "1",
              "sort": "date", "sort_mth": "desc"}
    if pblntf_ty:
        params["pblntf_ty"] = pblntf_ty
    if detail_ty:
        params["pblntf_detail_ty"] = detail_ty
    url = LIST_URL + "?" + urllib.parse.urlencode({**params, "crtfc_key": ",".join(keys)})
    d = _http_json(url)
    if d and d.get("status") == "000":
        try:
            n = int(d.get("total_page") or 1)
        except Exception:
            n = 1
        if not live:
            _cache_put(ck, n)
        return n
    if d and d.get("status") == "013":
        if not live:
            _cache_put(ck, 1)
        return 1
    if d and d.get("status") == "100":
        return -1
    return -1


def by_company(keys: list[str], keyword: str, windows: list[tuple],
               detail_ty: str | None = None, want: int = 20,
               budget: int = SEARCH_CALL_BUDGET) -> tuple[list[dict], int, int]:
    out: list[dict] = []
    calls = seen_n = 0
    batch = max(1, PEER_WORKERS)
    for i in range(0, len(windows), batch):
        if len(out) >= want or calls >= budget:
            break
        chunk = windows[i:i + batch]

        def _one(w):
            cc, nm, b, e = w
            return nm, query_disclosures(keys, keyword=keyword, corp_code=cc,
                                         detail_ty=detail_ty, recent=want,
                                         bgn=b, end=e)
        with ThreadPoolExecutor(max_workers=batch) as ex:
            for nm, rows in ex.map(_one, chunk):
                calls += 1
                seen_n += 1
                for r in rows:
                    out.append({**r, "company": r.get("company") or nm})
    out.sort(key=lambda x: str(x.get("date") or ""), reverse=True)
    return out, calls, seen_n


DAILY_CALL_LIMIT = 40000

def note_call(api: str = "list", n: int = 1) -> None:
    from core.dart.client import note_call as record
    record(api, n)


def calls_today() -> dict:
    from core.dart.client import usage_history
    return usage_history().get(time.strftime("%Y-%m-%d"), {})


def calls_history(days: int = 14) -> list[dict]:
    from core.dart.client import usage_history
    return [{"date": k, "total": sum(v.values()), **v}
            for k, v in sorted(usage_history().items())][-days:]


def probe_pages_span(keys: list[str], bgn: str, end: str,
                     pblntf_ty: str | None = None, detail_ty: str | None = None,
                     samples: int = 4) -> float:
    b, e = _ymd(bgn), _ymd(end)
    if b is None or e is None or b >= e:
        return -1
    wins, cur = [], e
    while cur > b and len(wins) < 64:
        w_b = max(b, _months_back(cur, 3) + 86400)
        wins.append((w_b, cur))
        cur = w_b - 86400
    if not wins:
        return -1
    pool = wins[1:] if len(wins) > 1 else wins
    picks = pool[:max(1, int(samples))]
    got = []
    for w_b, w_e in picks:
        v = probe_pages(keys,
                        time.strftime("%Y%m%d", time.localtime(w_b)),
                        time.strftime("%Y%m%d", time.localtime(w_e)),
                        pblntf_ty=pblntf_ty, detail_ty=detail_ty)
        if v > 0:
            got.append(v)
    if not got:
        return -1
    return sum(got) / len(got)


def window_count(bgn: str, end: str) -> int:
    b, e = _ymd(bgn), _ymd(end)
    if b is None or e is None or b >= e:
        return 0
    n, cur = 0, e
    while cur > b and n < 64:
        cur = _months_back(cur, 3)
        n += 1
    return n

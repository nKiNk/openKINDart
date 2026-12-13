from __future__ import annotations

def _kd_home():
    from core.runtime import home as _h
    return _h()


import json
import os
import re
import time
from pathlib import Path

REFRESH_DAYS = 7
CORP_REFRESH_DAYS = 7
BATCH = 100
ROOT = Path(__file__).resolve().parent.parent.parent
SEED = ROOT / "data" / "reference" / "listed_companies.json"
CORP_CODES = ROOT / "data" / "reference" / "corp_codes.json.gz"

ACCOUNTS = {"자산총계": "assets", "매출액": "revenue", "영업이익": "profit"}


def home() -> Path:
    return _kd_home()


def path() -> Path:
    return home() / "catalog" / "listed.json"


def _load_raw() -> dict:
    p = path()
    if p.is_file():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    try:
        seed = json.loads(SEED.read_text(encoding="utf-8"))
        return {"updated": "", "companies": seed.get("companies") or []}
    except Exception:
        return {"updated": "", "companies": []}


def load() -> list[dict]:
    return _load_raw().get("companies") or []


def updated_at() -> str:
    return _load_raw().get("updated") or ""


def stale(days: int = REFRESH_DAYS) -> bool:
    u = updated_at()
    if not u:
        return True
    try:
        t = time.mktime(time.strptime(u[:10], "%Y-%m-%d"))
    except Exception:
        return True
    return (time.time() - t) > days * 86400


def by_corp() -> dict:
    return {str(c.get("corp_code") or ""): c for c in load() if c.get("corp_code")}


_CORP_CACHE: dict | None = None


def corp_codes() -> dict:
    global _CORP_CACHE
    if _CORP_CACHE is not None:
        return _CORP_CACHE
    import gzip
    out: dict = {}
    for src in (home() / "catalog" / "corp_codes.json.gz", CORP_CODES):
        if not src.is_file():
            continue
        try:
            raw = gzip.decompress(src.read_bytes())
            for r in json.loads(raw).get("rows") or []:
                out[r["c"]] = {"name": r.get("n", ""), "stock": r.get("s", ""),
                               "market": r.get("m", ""), "listed": r.get("d", "")}
            break
        except Exception:
            continue
    _CORP_CACHE = out
    return out


def find_corp(name: str) -> list[dict]:
    q = str(name or "").strip()
    if not q:
        return []
    exact, part = [], []
    for code, c in corp_codes().items():
        n = c["name"]
        if n == q:
            exact.append({"corp_code": code, **c})
        elif q in n and len(part) < 30:
            part.append({"corp_code": code, **c})
    return (exact + part)[:30]


def refresh(api_key: str = "", year: str = "", limit: int = 0) -> dict:
    import urllib.parse
    import urllib.request

    key = api_key or _api_key()
    if not key:
        return {"ok": False, "reason": "OpenDART 키가 없습니다."}
    comps = load()
    if limit:
        comps = comps[:limit]
    year = year or time.strftime("%Y")
    got, failed = 0, 0
    index = {str(c.get("corp_code")): c for c in comps if c.get("corp_code")}
    codes = [c for c in index if c]
    for i in range(0, len(codes), BATCH):
        chunk = codes[i:i + BATCH]
        q = urllib.parse.urlencode({"crtfc_key": key, "corp_code": ",".join(chunk),
                                    "bsns_year": year, "reprt_code": "11011"})
        url = f"https://opendart.fss.or.kr/api/fnlttMultiAcnt.json?{q}"
        try:
            from core.dart.client import request_url
            data = request_url(url, timeout=60)
        except Exception:
            failed += len(chunk)
            continue
        if str(data.get("status")) not in ("000", "013"):
            failed += len(chunk)
            continue
        for row in data.get("list") or []:
            c = index.get(str(row.get("corp_code") or ""))
            field = ACCOUNTS.get(str(row.get("account_nm") or "").strip())
            if not c or not field:
                continue
            raw = str(row.get("thstrm_amount") or "").replace(",", "").strip()
            try:
                c[field] = int(raw)
                got += 1
            except Exception:
                continue
            c["fy"] = str(row.get("bsns_year") or year)
            dt = str(row.get("thstrm_dt") or "")
            m = re.findall(r"(\d{4})[.\-](\d{1,2})[.\-](\d{1,2})", dt)
            if m:
                y, mo, d2 = m[-1]
                c["fy_end"] = f"{y}-{int(mo):02d}-{int(d2):02d}"
            c["fs_div"] = str(row.get("fs_div") or "")
    ends = [c.get("fy_end") for c in comps if c.get("fy_end")]
    out = {"updated": time.strftime("%Y-%m-%d"), "year": year,
           "fy_end_common": max(set(ends), key=ends.count) if ends else "",
           "companies": comps, "filled": got, "failed": failed}
    if not limit:
        p = path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return {"ok": True, "companies": len(comps), "filled": got, "failed": failed,
            "year": year, "updated": out["updated"],
            "fy_end": out["fy_end_common"],
            "with_value": sum(1 for c in comps if c.get("assets") is not None)}


KRX_MARKETS = (("KOSPI", "stockMkt"), ("KOSDAQ", "kosdaqMkt"), ("KONEX", "konexMkt"))


def refresh_markets() -> dict:
    import re as _re
    import urllib.request

    rows: dict[str, dict] = {}
    fetched = {}
    for market, q in KRX_MARKETS:
        url = ("https://kind.krx.co.kr/corpgeneral/corpList.do"
               f"?method=download&marketType={q}")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            html = urllib.request.urlopen(req, timeout=60).read().decode("euc-kr",
                                                                          "replace")
        except Exception as e:
            fetched[market] = f"실패({type(e).__name__})"
            continue
        n = 0
        for tr in _re.findall(r"<tr[^>]*>(.*?)</tr>", html, _re.S):
            tds = [_re.sub(r"<[^>]+>", "", t).strip()
                   for t in _re.findall(r"<td[^>]*>(.*?)</td>", tr, _re.S)]
            if len(tds) < 6 or not _re.fullmatch(r"[0-9A-Z]{6}", (tds[2] or "").strip()):
                continue
            rows[tds[2]] = {"market": market, "industry": tds[3],
                            "listing_date": tds[5], "fy_month": tds[6] if len(tds) > 6 else ""}
            n += 1
        fetched[market] = n

    comps = load()
    hit = 0
    for c in comps:
        r = rows.get(str(c.get("stock_code") or "").strip())
        if not r:
            continue
        c["market"] = r["market"]
        if r.get("industry"):
            c["industry"] = r["industry"]
        if r.get("listing_date") and not c.get("listing_date"):
            c["listing_date"] = r["listing_date"]
        if r.get("fy_month"):
            c["fy_month"] = r["fy_month"]
        hit += 1
    have = {str(c.get("stock_code") or "").strip() for c in comps}
    by_stock = {}
    for code, r in corp_codes().items():
        sc = str(r.get("stock") or "").strip()
        if sc:
            by_stock[sc] = {**r, "corp_code": code}
    added = 0
    for sc, r in rows.items():
        if sc in have:
            continue
        cc = by_stock.get(sc) or {}
        comps.append({"corp_code": str(cc.get("corp_code") or ""),
                      "stock_code": sc,
                      "name": str(cc.get("name") or ""),
                      "market": r["market"], "industry": r.get("industry", ""),
                      "listing_date": r.get("listing_date", ""),
                      "fy_month": r.get("fy_month", "")})
        added += 1

    raw = _load_raw()
    raw["companies"] = comps
    raw["markets_updated"] = time.strftime("%Y-%m-%d")
    pth = path()
    pth.parent.mkdir(parents=True, exist_ok=True)
    pth.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    return {"ok": True, "krx": fetched, "matched": hit, "added": added,
            "total": len(comps)}


def refresh_corp_codes(api_key: str = "") -> dict:
    import gzip
    import io
    import urllib.request
    import xml.etree.ElementTree as ET
    import zipfile

    key = api_key or _api_key()
    if not key:
        return {"ok": False, "reason": "OpenDART 키가 없습니다."}
    url = f"https://opendart.fss.or.kr/api/corpCode.xml?crtfc_key={key}"
    try:
        from core.dart.client import request_url
        blob = request_url(url, timeout=120)
    except Exception as e:
        return {"ok": False, "reason": f"{type(e).__name__}: {e}"}
    if not zipfile.is_zipfile(io.BytesIO(blob)):
        return {"ok": False, "reason": "응답이 zip 이 아닙니다(키를 확인하세요)."}
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        xml = z.read(z.namelist()[0])
    rows = []
    for el in ET.fromstring(xml).iter("list"):
        def g(t):
            n = el.find(t)
            return (n.text or "").strip() if n is not None else ""
        rows.append({"c": g("corp_code"), "s": g("stock_code"), "n": g("corp_name"),
                     "m": "", "d": g("modify_date")[:10]})
    dst = home() / "catalog" / "corp_codes.json.gz"
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(gzip.compress(json.dumps(
        {"source": "DART 고유번호 전체목록", "updated": time.strftime("%Y-%m-%d"),
         "rows": rows}, ensure_ascii=False, separators=(",", ":")).encode(), 9))
    global _CORP_CACHE
    _CORP_CACHE = None
    return {"ok": True, "rows": len(rows), "path": str(dst),
            "updated": time.strftime("%Y-%m-%d")}


def corp_codes_updated_at() -> str:
    import gzip
    for src in (home() / "catalog" / "corp_codes.json.gz", CORP_CODES):
        if not src.is_file():
            continue
        try:
            return str(json.loads(gzip.decompress(src.read_bytes())).get("updated") or "")
        except Exception:
            return ""
    return ""


def corp_codes_stale(days: int = CORP_REFRESH_DAYS) -> bool:
    import gzip
    for src in (home() / "catalog" / "corp_codes.json.gz", CORP_CODES):
        if not src.is_file():
            continue
        try:
            u = json.loads(gzip.decompress(src.read_bytes())).get("updated") or ""
            t = time.mktime(time.strptime(u[:10], "%Y-%m-%d"))
            return (time.time() - t) > days * 86400
        except Exception:
            return True
    return True


def _api_key() -> str:
    try:
        from core.dart.tools import _get_api_key
        return _get_api_key() or ""
    except Exception:
        return ""


def matches(comp: dict, markets: list[str] | None, metric: str, cmp: str,
            v1: float | None, v2: float | None) -> bool:
    if markets:
        mk = str(comp.get("market") or "").upper() or "UNLISTED"
        if mk not in markets:
            return False
    if not metric:
        return True
    val = comp.get(metric)
    if val is None:
        return False
    if cmp == "lte":
        return v1 is None or val <= v1
    if cmp == "between":
        lo, hi = sorted([x for x in (v1, v2) if x is not None]) or [None, None]
        return lo is not None and hi is not None and lo <= val <= hi
    return v1 is None or val >= v1

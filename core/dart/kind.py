from __future__ import annotations

def _kd_home():
    from core.runtime import home as _h
    return _h()


import hashlib
import html as _html
import http.cookiejar
import json
import os
import contextvars
import re
import ssl
import time
import urllib.parse
import urllib.request
from pathlib import Path

CACHE_DIR = _kd_home() / "cache" / "kind"
CACHE_TTL = 6 * 3600

BASE = "https://kind.krx.co.kr"
DETAILS_MAIN = BASE + "/disclosure/details.do?method=searchDetailsMain"
DETAILS_URL = BASE + "/disclosure/details.do"
VIEWER_URL = BASE + "/common/disclsviewer.do?method=search&acptno="

PAGE_SIZE = 100
MAX_PAGES = 50

_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"


def _cache_file(key: str) -> Path:
    ascii_part = re.sub(r"[^A-Za-z0-9_]", "", key)[:40]
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]
    return CACHE_DIR / f"{ascii_part}_{digest}.json"


def _cache_get(key: str):
    f = _cache_file(key)
    if f.exists() and (time.time() - f.stat().st_mtime) < CACHE_TTL:
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None


def _cache_put(key: str, val) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        _cache_file(key).write_text(json.dumps(val, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _opener():
    ctx = ssl.create_default_context()
    op = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
        urllib.request.HTTPSHandler(context=ctx))
    op.addheaders = [("User-Agent", _UA)]
    return op


def _form_fields(seg: str) -> dict:
    fields: dict[str, str] = {}
    for m in re.finditer(r"<input[^>]*>", seg):
        tag = m.group(0)
        n = re.search(r'name="([^"]+)"', tag)
        if not n:
            continue
        typ = (re.search(r'type="([^"]+)"', tag) or [None, "text"])[1].lower()
        if typ in ("checkbox", "radio") and "checked" not in tag:
            continue
        v = re.search(r'value="([^"]*)"', tag)
        fields[n.group(1)] = v.group(1) if v else ""
    for sm in re.finditer(r'<select[^>]*name="([^"]+)"[\s\S]*?</select>', seg):
        sv = (re.search(r'selected[^>]*value="([^"]*)"', sm.group(0))
              or re.search(r'value="([^"]*)"[^>]*selected', sm.group(0)))
        fields[sm.group(1)] = sv.group(1) if sv else ""
    return fields


def _ymd(s: str) -> str:
    d = re.sub(r"\D", "", str(s or ""))
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) == 8 else ""


def _parse_rows(res: str) -> list[dict]:
    out = []
    for tr in re.findall(r"<tr[^>]*>[\s\S]*?</tr>", res):
        mv = re.search(r"openDisclsViewer\('?(\d+)'?", tr)
        if not mv:
            continue
        acpt = mv.group(1)
        mt = re.search(r"openDisclsViewer\([^)]*\)\"[^>]*title='([^']*)'", tr)
        title = _html.unescape(mt.group(1)).strip() if mt else ""
        md = re.search(r"<td[^>]*>\s*(\d{4}-\d{2}-\d{2})", tr)
        date = md.group(1) if md else ""
        mc = re.search(r"companysummary_open\('[^']*'\);[^>]*title='([^']*)'", tr)
        company = _html.unescape(mc.group(1)).strip() if mc else ""
        out.append({"acptno": acpt, "title": title, "company": company, "date": date})
    return out


def _parse_total(res: str) -> int:
    m = re.search(r"전체\s*<em>\s*([\d,]+)\s*</em>", res)
    return int(m.group(1).replace(",", "")) if m else -1


MAX_SPAN_DAYS = 1095


def search(report_nm: str, days: int = 120, size: int = 15,
           bgn: str = "", end: str = "", timeout: int = 20,
           status_out: dict | None = None) -> list[dict]:
    import datetime as _dt
    end_d = _ymd(end) or time.strftime("%Y-%m-%d")
    bgn_d = _ymd(bgn) or time.strftime("%Y-%m-%d", time.localtime(time.time() - days * 86400))
    try:
        b0, e0 = _dt.date.fromisoformat(bgn_d), _dt.date.fromisoformat(end_d)
    except ValueError:
        return _search_window(report_nm, days, size, bgn, end, timeout, status_out)
    if (e0 - b0).days <= MAX_SPAN_DAYS:
        return _search_window(report_nm, days, size, bgn_d, end_d, timeout, status_out)
    spans, hi = [], e0
    while hi >= b0:
        lo = max(b0, hi - _dt.timedelta(days=MAX_SPAN_DAYS))
        spans.append((lo, hi))
        hi = lo - _dt.timedelta(days=1)
    from concurrent.futures import ThreadPoolExecutor

    def _win(span):
        st: dict = {}
        rows = _search_window(report_nm, days, size, span[0].isoformat(), span[1].isoformat(), timeout, st)
        return rows, st
    with ThreadPoolExecutor(min(3, len(spans))) as ex:
        results = list(ex.map(lambda sp: contextvars.copy_context().run(_win, sp), spans))
    out: list[dict] = []
    total, windows = 0, len(spans)
    for rows, st in results:
        if st.get("reason") in ("network", "page_error"):
            if status_out is not None:
                status_out.clear(); status_out.update(st, windows=windows)
            return (out + rows)[:size]
        if isinstance(st.get("total"), int) and st["total"] > 0:
            total += st["total"]
        out += rows
    out = out[:size]
    if status_out is not None:
        status_out.clear()
        status_out.update(reason="ok" if out else "no_match", total=total, windows=windows)
    return out


def _search_window(report_nm: str, days: int = 120, size: int = 15,
                   bgn: str = "", end: str = "", timeout: int = 20,
                   status_out: dict | None = None) -> list[dict]:
    def _stat(reason: str, **kw):
        if status_out is not None:
            status_out.clear()
            status_out["reason"] = reason
            status_out.update(kw)

    report_nm = (report_nm or "").strip()
    if not report_nm:
        _stat("no_query")
        return []
    try:
        size = max(1, min(int(size), PAGE_SIZE * MAX_PAGES))
    except Exception:
        size = 15

    end_d = _ymd(end) or time.strftime("%Y-%m-%d")
    bgn_d = _ymd(bgn) or time.strftime("%Y-%m-%d", time.localtime(time.time() - days * 86400))

    ck = f"kind_search|{report_nm}|{bgn_d}|{end_d}|{size}"
    hit = _cache_get(ck)
    if hit is not None:
        _stat("cached", total=hit.get("total", -1))
        return hit.get("rows", [])

    out: list[dict] = []
    seen: set[str] = set()
    total = -1
    try:
        op = _opener()
        main = op.open(DETAILS_MAIN, timeout=timeout).read().decode("utf-8", "replace")
        fm = re.search(r'<form[^>]*id="searchForm"[\s\S]*?</form>', main)
        base_fields = _form_fields(fm.group(0)) if fm else {}

        pages = min(MAX_PAGES, (size + PAGE_SIZE - 1) // PAGE_SIZE)

        def _page(page: int) -> str:
            fields = dict(base_fields)
            fields.update({
                "method": "searchDetailsSub", "forward": "details_sub",
                "currentPageSize": str(PAGE_SIZE), "pageIndex": str(page),
                "orderMode": "1", "orderStat": "D",
                "reportNm": report_nm, "reportNmTemp": report_nm,
                "fromDate": bgn_d, "toDate": end_d,
            })
            req = urllib.request.Request(
                DETAILS_URL, data=urllib.parse.urlencode(fields).encode(),
                headers={"Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                         "X-Requested-With": "XMLHttpRequest", "Referer": DETAILS_MAIN})
            return op.open(req, timeout=timeout).read().decode("utf-8", "replace")

        def _take(res: str) -> int:
            rows = _parse_rows(res)
            for r in rows:
                if r["acptno"] not in seen and len(out) < size:
                    seen.add(r["acptno"])
                    out.append(r)
            return len(rows)

        first = _page(1)
        if "페이지 오류" in first:
            _stat("page_error", page=1)
            return out
        total = _parse_total(first)
        n1 = _take(first)
        want = min(pages, (max(total, 0) + PAGE_SIZE - 1) // PAGE_SIZE) if total > 0 else pages
        if n1 >= PAGE_SIZE and len(out) < size and want > 1:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(4) as ex:
                bodies = list(ex.map(lambda n: contextvars.copy_context().run(_page, n), range(2, want + 1)))
            for page, res in enumerate(bodies, 2):
                if "페이지 오류" in res:
                    _stat("page_error", page=page)
                    return out
                if _take(res) < PAGE_SIZE or len(out) >= size:
                    break
    except Exception as e:
        _stat("network", error=f"{type(e).__name__}: {e}")
        return out

    if not out:
        _stat("no_match", total=total)
        return []
    _stat("ok", total=total)
    _cache_put(ck, {"rows": out, "total": total})
    return out


def attachments(acptno: str, timeout: int = 20) -> list[str]:
    acptno = re.sub(r"\D", "", str(acptno or ""))
    if not acptno:
        return []
    ck = f"kind_att|{acptno}"
    hit = _cache_get(ck)
    if hit is not None:
        return hit
    try:
        req = urllib.request.Request(VIEWER_URL + acptno,
                                     headers={"User-Agent": _UA, "Referer": BASE + "/"})
        page = _opener().open(req, timeout=timeout).read().decode("utf-8", "replace")
    except Exception:
        return []
    sel = re.search(r'<select[^>]*id="attachedDoc"[\s\S]*?</select>', page)
    names: list[str] = []
    if sel:
        for val, txt in re.findall(
                r"<option[^>]*value=['\"]([^'\"]+)['\"][^>]*>([^<]*)</option>", sel.group(0)):
            if not val.strip():
                continue
            nm = _html.unescape(re.sub(r"\s+", " ", txt)).strip()
            nm = re.sub(r"\s*\(\d{4}\.\d{2}\.\d{2}\)\s*$", "", nm).strip()
            if nm and nm not in names:
                names.append(nm)
    _cache_put(ck, names)
    return names


def viewer_title(acptno: str, timeout: int = 20) -> str:
    acptno = re.sub(r"\D", "", str(acptno or ""))
    if not acptno:
        return ""
    ck = f"kind_title|{acptno}"
    hit = _cache_get(ck)
    if hit is not None:
        return hit
    try:
        req = urllib.request.Request(VIEWER_URL + acptno,
                                     headers={"User-Agent": _UA, "Referer": BASE + "/"})
        page = _opener().open(req, timeout=timeout).read().decode("utf-8", "replace")
    except Exception:
        return ""
    m = re.search(r"<title[^>]*>(.*?)</title>", page, re.S | re.I)
    t = _html.unescape(" ".join((m.group(1) if m else "").split()))
    _cache_put(ck, t)
    return t


def similar_attachments(report_nm: str, days: int = 120) -> dict:
    results = search(report_nm, days=days)
    first = results[0] if results else None
    for r in results[:8]:
        atts = attachments(r["acptno"])
        if atts:
            src = {"company": r["company"], "date": r["date"],
                   "reportNm": r["title"], "acptno": r["acptno"],
                   "url": VIEWER_URL + r["acptno"]}
            return {"source": src, "attachments": atts}
    if first:
        first = {"company": first["company"], "date": first["date"],
                 "reportNm": first["title"], "acptno": first["acptno"],
                 "url": VIEWER_URL + first["acptno"]}
    return {"source": first, "attachments": []}


def viewer_url(acptno: str) -> str:
    return VIEWER_URL + re.sub(r"\D", "", str(acptno or ""))

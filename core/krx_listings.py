from __future__ import annotations

import re
import ssl
import urllib.parse
import urllib.request

UA = "Mozilla/5.0 (KINDart)"
REVIEW_URL = "https://kind.krx.co.kr/listinvstg/listinvstgcom.do"
LISTING_URL = "https://kind.krx.co.kr/listinvstg/listingcompany.do"

_ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S)
_CELL = re.compile(r"<t[hd][^>]*>(.*?)</t[hd]>", re.S)
_TAG = re.compile(r"<[^>]+>")

REVIEW_COLS = ["market", "corp_name", "listing_type", "prelim_apply_date",
               "prelim_approve_date", "review_result", "underwriter"]
LISTING_COLS = ["corp_name", "stock_code", "listing_date", "listing_type", "secu_group",
                "industry", "nationality", "underwriter", "par_value", "offer_price",
                "offer_amount_k", "main_product", "initial_shares"]


def _ctx():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _post(url: str, data: dict, timeout: int = 90) -> bytes:
    req = urllib.request.Request(
        url, data=urllib.parse.urlencode(data).encode(),
        headers={"User-Agent": UA, "Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_ctx()) as r:
            return r.read()
    except (ssl.SSLError, urllib.error.URLError) as e:
        reason = getattr(e, "reason", e)
        if not isinstance(reason, ssl.SSLError) and not isinstance(e, ssl.SSLError):
            raise
        with urllib.request.urlopen(req, timeout=timeout,
                                    context=ssl._create_unverified_context()) as r:
            return r.read()


def _cells(tr: str) -> list[str]:
    return [_TAG.sub("", c).replace("&nbsp;", " ").strip() for c in _CELL.findall(tr)]


def _table(raw: bytes, cols: list[str], head_key: str) -> list[dict]:
    html = raw.decode("euc-kr", "replace")
    rows = [_cells(r) for r in _ROW.findall(html)]
    hi = next((i for i, c in enumerate(rows) if c and head_key in "".join(c)), -1)
    if hi < 0:
        return []
    head = rows[hi]
    off = 1 if head and head[0].strip() in ("번호", "No", "no") else 0
    out = []
    for c in rows[hi + 1:]:
        c = c[off:]
        if len(c) < len(cols):
            continue
        out.append(dict(zip(cols, [x.strip() for x in c[:len(cols)]])))
    return out


def fetch_review(from_date: str, to_date: str) -> list[dict]:
    raw = _post(REVIEW_URL, {
        "method": "searchListInvstgCorpSub", "forward": "listinvstgcom_down",
        "currentPageSize": "5000", "pageIndex": "1", "seq": "0", "marketType": "",
        "fromDate": from_date, "toDate": to_date, "listTypeArrStr": "",
        "invstgRsltArrStr": "", "searchCorpName": "", "searchCorpNameTmp": "",
        "orderMode": "", "orderStat": ""})
    return _table(raw, REVIEW_COLS, "청구일")


def fetch_listings(from_date: str, to_date: str, market: str = "") -> list[dict]:
    raw = _post(LISTING_URL, {
        "method": "searchListingTypeSub", "forward": "listingtype_down",
        "currentPageSize": "8000", "pageIndex": "1", "marketType": market,
        "fromDate": from_date, "toDate": to_date, "listTypeArrStr": "",
        "secuGrpArrStr": "ST|FS|MF|SC|RT|IF|DR", "choicTypeArrStr": "01|02|03|04|05|06",
        "searchCorpName": ""})
    return _table(raw, LISTING_COLS, "최초상장주식수")


MARKETS = (("1", "KOSPI"), ("2", "KOSDAQ"), ("6", "KONEX"))


def fetch_listings_by_market(from_date: str, to_date: str) -> list[dict]:
    import time
    out = []
    for i, (code, name) in enumerate(MARKETS):
        if i:
            time.sleep(0.5)
        out += [dict(r, market=name) for r in fetch_listings(from_date, to_date, market=code)]
    return out


_SUFFIX = re.compile(r"(주식회사|㈜|\(주\)|주\)|Co\.,?\s*Ltd\.?|Inc\.?|Corp\.?)", re.I)


def norm_name(s: str) -> str:
    t = _SUFFIX.sub("", str(s or ""))
    return re.sub(r"[\s.,·\-()]", "", t).strip().lower()

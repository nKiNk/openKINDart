from __future__ import annotations

import csv
import json
import os
import re
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROXY = "https://k-skill-proxy.nomadamas.org"
MAX_QUERIES = 8
KST = timezone(timedelta(hours=9))


def _fetch(q: str, display: int, sort: str, timeout: float = 15.0) -> dict:
    base = os.environ.get("KSKILL_PROXY_BASE_URL") or PROXY
    url = base.rstrip("/") + "/v1/naver-news/search?" + urllib.parse.urlencode(
        {"q": q, "display": display, "sort": sort})
    req = urllib.request.Request(url, headers={"User-Agent": "KINDart"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _kst(iso: str | None) -> str:
    if not iso:
        return ""
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(KST).strftime("%Y-%m-%d")
    except ValueError:
        return ""


def _outlet(url: str) -> str:
    host = urllib.parse.urlparse(url or "").netloc.lower()
    return re.sub(r"^(www|m|news|n)\.", "", host)


def search(queries: list[str], must: list[str] | None = None, display: int = 30, sort: str = "sim",
           since: str = "", until: str = "", workspace=None, out: str = "", limit: int = 20,
           fetch=None) -> dict:
    fetch = fetch or _fetch
    qs = [q.strip() for q in queries if isinstance(q, str) and len(q.strip()) >= 2][:MAX_QUERIES]
    if not qs:
        return {"ok": False, "reason": "검색어(2글자 이상)를 하나 이상 주세요"}
    display = max(1, min(100, int(display or 30)))
    sort = sort if sort in ("sim", "date") else "sim"
    errors, rows, seen = [], [], {}
    with ThreadPoolExecutor(len(qs)) as ex:
        results = list(ex.map(lambda q: _safe(fetch, q, display, sort), qs))
    for q, (data, err) in zip(qs, results):
        if err:
            errors.append({"query": q, "error": err})
            continue
        for it in (data or {}).get("items") or []:
            link = it.get("original_link") or it.get("link") or ""
            title = (it.get("title") or "").strip()
            key = link or title
            if key in seen or title in seen:
                seen.get(key, seen.get(title))["queries"].append(q)
                continue
            row = {"date": _kst(it.get("pub_date_iso")), "outlet": _outlet(link), "title": title,
                   "summary": (it.get("description") or "").strip(), "link": link, "queries": [q]}
            seen[key] = seen[title] = row
            rows.append(row)
    words = [w for w in (must or []) if isinstance(w, str) and w.strip()]
    total = len(rows)
    if words:
        rows = [r for r in rows if any(w in r["title"] + " " + r["summary"] for w in words)]
    if since:
        rows = [r for r in rows if not r["date"] or r["date"] >= _day(since)]
    if until:
        rows = [r for r in rows if not r["date"] or r["date"] <= _day(until)]
    rows.sort(key=lambda r: r["date"])
    saved = ""
    if out and workspace:
        path = Path(workspace) / Path(out).name
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["날짜", "언론사", "제목", "요약", "링크", "검색어"])
            for r in rows:
                w.writerow([r["date"], r["outlet"], r["title"], r["summary"], r["link"], " / ".join(r["queries"])])
        saved = path.name
    shown = [{**{k: r[k] for k in ("date", "outlet", "title", "link")}, "summary": r["summary"][:100]}
             for r in rows[:max(1, min(60, int(limit or 20)))]]
    while shown and len(json.dumps(shown, ensure_ascii=False)) > 6800:
        shown = shown[:-2]
    return {"ok": bool(rows) or not errors, "queries": qs, "fetched": total, "matched": len(rows),
            "shown": len(shown), "file": saved, "errors": errors, "items": shown,
            "note": "제목·요약은 API 가 준 글 그대로(요약이라 사실 단정 금지). 같은 사건의 다른 언론사 기사는 합치지 않았다."}


def _day(s: str) -> str:
    d = re.sub(r"\D", "", s or "")
    return f"{d[:4]}-{d[4:6] or '01'}-{d[6:8] or '01'}" if len(d) >= 4 else ""


def _safe(fetch, q, display, sort):
    try:
        return fetch(q, display, sort), ""
    except Exception as e:
        return None, f"{type(e).__name__}: {str(e)[:160]}"

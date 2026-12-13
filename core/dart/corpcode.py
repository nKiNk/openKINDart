from __future__ import annotations

import io
import json
import re
import time
import zipfile
from pathlib import Path

CORPCODE_URL = "https://opendart.fss.or.kr/api/corpCode.xml"
CACHE_TTL_DAYS = 30
_ENTRY = re.compile(
    r"<list>\s*<corp_code>(.*?)</corp_code>\s*<corp_name>(.*?)</corp_name>"
    r".*?<stock_code>(.*?)</stock_code>", re.S)


def _http_get(url: str, timeout: int = 120) -> bytes:
    from core.dart.client import request_url
    return request_url(url, timeout)


def ensure_index(cache_dir: str | Path, api_key: str, refresh: bool = False) -> Path:
    cache = Path(cache_dir)
    cache.mkdir(parents=True, exist_ok=True)
    idx = cache / "corpcode_index.json"
    if idx.exists() and not refresh:
        age_days = (time.time() - idx.stat().st_mtime) / 86400
        if age_days < CACHE_TTL_DAYS:
            return idx
    if not api_key:
        raise RuntimeError("DART OpenAPI 키가 필요합니다(최초 1회 목록 다운로드).")
    raw = _http_get(f"{CORPCODE_URL}?crtfc_key={api_key}")
    if not zipfile.is_zipfile(io.BytesIO(raw)):
        raise RuntimeError(f"응답이 zip 이 아님(키 확인): {raw[:120]!r}")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        xml = z.read(z.namelist()[0]).decode("utf-8")
    rows = [[c.strip(), n.strip(), s.strip()] for c, n, s in _ENTRY.findall(xml)]
    idx.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return idx


def search(cache_dir: str | Path, query: str, api_key: str = "",
           limit: int = 20, listed_first: bool = True) -> list[dict]:
    q = re.sub(r"\s+", "", str(query or ""))
    if not q:
        return []
    idx = ensure_index(cache_dir, api_key)
    rows = json.loads(idx.read_text(encoding="utf-8"))
    hits = [r for r in rows if q in re.sub(r"\s+", "", r[1])]
    def rank(r):
        name = re.sub(r"\s+", "", r[1])
        return (0 if r[2] else 1,
                0 if name == q else 1,
                len(name))
    if listed_first:
        hits.sort(key=rank)
    return [{"corp_code": c, "corp_name": n, "stock_code": s} for c, n, s in hits[:limit]]

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from core.dart import corpcode
from core import settings_store as ss
from core.config import home

router = APIRouter(prefix="/api/dart", tags=["dart"])


@router.get("/corp-search")
def corp_search(q: str = Query(..., min_length=1), refresh: bool = Query(False)):
    keys = ss.load_secrets().get("opendart_api_keys") or []
    cache = home() / "cache"
    try:
        if refresh and keys:
            corpcode.ensure_index(cache, ",".join(keys), refresh=True)
        results = corpcode.search(cache, q, api_key=(",".join(keys) if keys else ""))
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(502, f"검색 실패: {e}")
    return {"ok": True, "query": q, "results": results}

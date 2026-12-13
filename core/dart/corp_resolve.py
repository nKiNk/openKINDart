from __future__ import annotations

import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor

VERIFY_LIMIT = 60
PER_COMPANY = 4
_LOCK = threading.Lock()
_MISS: set = set()


_INDEX: dict = {}


def _norm(name: str) -> str:
    return re.sub(r"\(주\)|㈜|주식회사|유한회사|\s+", "", str(name or "")).replace("기업인수목적", "스팩").lower()


def _local_rows() -> dict:
    from core.config import home
    from core.dart import listed
    rows = {c: {"name": v.get("name", ""), "stock": v.get("stock", "")} for c, v in listed.corp_codes().items()}
    idx = home() / "cache" / "corpcode_index.json"
    try:
        st = idx.stat()
        key = (str(idx), st.st_mtime_ns, st.st_size)
        if _INDEX.get("key") != key:
            _INDEX["key"], _INDEX["rows"] = key, json.loads(idx.read_text(encoding="utf-8"))
        for c, n, s in _INDEX["rows"]:
            cur = rows.get(c)
            if cur is None:
                rows[c] = {"name": n, "stock": s}
            elif s and not cur["stock"]:
                cur["stock"] = s
    except (OSError, ValueError, TypeError):
        pass
    return rows


def _map_path():
    from core.config import home
    return home() / "catalog" / "krx_corp_map.json"


def _load_map() -> dict:
    try:
        data = json.loads(_map_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_map(data: dict) -> None:
    try:
        from core.fsatomic import write_text
        p = _map_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        write_text(p, json.dumps(data, ensure_ascii=False, indent=0, sort_keys=True))
    except OSError:
        pass


def _candidates(name: str, by_name: dict, names: list) -> list[str]:
    key = _norm(name)
    if not key:
        return []
    hits = list(by_name.get(key, []))
    if not hits and len(key) >= 3:
        hits = [c for n, c, _ in names if n.startswith(key) or (len(n) >= 3 and key.startswith(n))]
    stock = {c: s for _, c, s in names}
    hits.sort(key=lambda c: (1 if stock.get(c) else 0))
    return hits[:PER_COMPANY]


def resolve(pairs, env: dict | None = None, lookup=None, limit: int = VERIFY_LIMIT, verify: bool = True) -> dict:
    rows = _local_rows()
    by_stock = {v.get("stock"): c for c, v in rows.items() if v.get("stock")}
    names = [(_norm(v.get("name")), c, v.get("stock") or "") for c, v in rows.items()]
    by_name: dict = {}
    for n, c, _ in names:
        by_name.setdefault(n, []).append(c)
    known = _load_map()
    out, todo = {}, []
    for stock, name in pairs:
        stock = str(stock or "").strip()
        if not stock or stock in out:
            continue
        if stock in by_stock:
            out[stock] = {"corp_code": by_stock[stock], "how": "로컬 목록"}
        elif known.get(stock):
            out[stock] = {"corp_code": known[stock], "how": "기업개황 확인"}
        elif stock not in _MISS:
            todo.append((stock, name))
    if not todo or not verify:
        return out
    if lookup is None:
        from core.dart import client

        def lookup(corp_code):
            r = client.request("company.json", {"corp_code": corp_code}, env=env, timeout=20)
            return str(r.get("stock_code") or "").strip()
    asks = []
    for stock, name in todo:
        for c in _candidates(name, by_name, names):
            if len(asks) >= limit:
                break
            asks.append((stock, c))
    if not asks:
        return out
    stopped = threading.Event()

    def one(item):
        stock, corp = item
        if stopped.is_set():
            return stock, corp, None
        try:
            return stock, corp, lookup(corp)
        except Exception:
            stopped.set()
            return stock, corp, None
    with ThreadPoolExecutor(4) as ex:
        answers = list(ex.map(one, asks))
    found = {}
    for stock, corp, got in answers:
        if got and got == stock and stock not in found:
            found[stock] = corp
    asked = {s for s, _ in asks}
    with _LOCK:
        if found:
            known = _load_map()
            known.update(found)
            _save_map(known)
        if not stopped.is_set():
            _MISS.update(asked - set(found))
    for stock, corp in found.items():
        out[stock] = {"corp_code": corp, "how": "기업개황 확인"}
    return out

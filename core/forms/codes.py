from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from core.forms import store

UNMAPPED = "99999999999999"


def _read(p: Path) -> str:
    return p.read_bytes().decode("cp949", "replace").replace("\r", "")


def table_class(value: str) -> str:
    return str(value or "").split(":")[0].strip()


def account_key(name: str) -> str:
    s = str(name or "").replace("&amp;", "&")
    s = re.sub(r"\(주석[^)]*\)|\(주[\d,\s]+\)", "", s)
    s = re.sub(r"^\s*(?:[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫ]+|[IVX]+)\s*\.", "", s)
    s = re.sub(r"^\s*\(\d+\)|^\s*\d+\s*[.)]", "", s)
    return re.sub(r"[\s　·ㆍ]+", "", s)


def _stamp() -> float:
    try:
        return (store.codes_dir() / "_meta.json").stat().st_mtime
    except OSError:
        return 0.0


@lru_cache(maxsize=4)
def _kinds(_stamp_value: float, root: str) -> dict[str, dict]:
    p = Path(root) / "Finance.cod"
    if not p.is_file():
        return {}
    out, section = {}, ""
    for line in _read(p).split("\n"):
        line = line.strip()
        if line.startswith("["):
            section = line.strip("[]")
            continue
        if section != "종류코드" or "=" not in line:
            continue
        cls, _, rest = line.partition("=")
        parts = rest.split(":")
        if len(parts) >= 2 and parts[0]:
            out[cls.strip()] = {"cod": parts[0], "title": parts[1]}
    return out


def finance_kinds() -> dict[str, dict]:
    return dict(_kinds(_stamp(), str(store.codes_dir())))


@lru_cache(maxsize=64)
def _table(_stamp_value: float, root: str, cod: str) -> tuple[tuple[dict, ...], tuple[str, ...]]:
    p = next((q for q in (Path(root) / "A" / f"{cod}.cod", Path(root) / "K" / f"{cod}.cod") if q.is_file()), None)
    if p is None:
        return (), ()
    text = _read(p)
    fm = re.search(r"<FORMULA>\n(.*?)\n</FORMULA>", text, re.S)
    formulas = tuple(x.strip() for x in (fm.group(1).split("\n") if fm else []) if x.strip())
    body = text[text.find("<CODE>") + 6:] if "<CODE>" in text else ""
    body = body.split("</CODE>")[0]
    rows = []
    for line in body.split("\n"):
        m = re.search(r"(\d{14})\s*$", line)
        if not m or not line.strip():
            continue
        depth = len(line) - len(line.lstrip("\t"))
        cells = line.strip().split("\t")
        rows.append({"name": cells[0].strip(), "code": m.group(1), "depth": depth,
                     "flags": [c.strip() for c in cells[1:-1] if c.strip()]})
    return tuple(rows), formulas


def accounts(cls: str) -> list[dict]:
    kind = finance_kinds().get(table_class(cls))
    if not kind:
        return []
    return [dict(r) for r in _table(_stamp(), str(store.codes_dir()), kind["cod"])[0]]


def formulas(cls: str) -> list[str]:
    kind = finance_kinds().get(table_class(cls))
    return list(_table(_stamp(), str(store.codes_dir()), kind["cod"])[1]) if kind else []


def code_for(cls: str, name: str, after: str | None = None) -> str | None:
    key = account_key(name)
    if not key:
        return None
    rows = accounts(cls)

    def hit(r: dict) -> bool:
        return account_key(r["name"]) == key or any(account_key(f) == key for f in r["flags"] if f not in ("신설불가", "부속항목"))

    if after:
        owner = account_key(after)
        for i, r in enumerate(rows):
            if account_key(r["name"]) == owner and "부속항목" not in r["flags"]:
                for s in rows[i + 1:]:
                    if "부속항목" not in s["flags"]:
                        break
                    if hit(s):
                        return s["code"]
    plain = next((r for r in rows if hit(r) and "부속항목" not in r["flags"]), None)
    if plain:
        return plain["code"]
    sub = next((r for r in rows if hit(r)), None)
    return sub["code"] if sub else None

from __future__ import annotations

def _kd_home():
    from core.runtime import home as _h
    return _h()


import html as _html
import json
import os
import re
from pathlib import Path

_COLS_WITH_BIZ, _COLS_WITHOUT_BIZ = 4, 3

ROOT = Path(__file__).resolve().parent.parent.parent
BUNDLED = ROOT / "data" / "reference" / "krx_taxonomy.json"


def path() -> Path:
    home = _kd_home()
    return home / "catalog" / "krx_taxonomy.json"


def meta_path() -> Path:
    return path().with_name("krx_taxonomy.meta.json")


def excel_created(raw: bytes) -> str:
    try:
        import io
        import zipfile
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            core = z.read("docProps/core.xml").decode("utf-8", "replace")
        m = re.search(r"<dcterms:created[^>]*>(\d{4}-\d{2}-\d{2})", core)
        return m.group(1) if m else ""
    except Exception:
        return ""


def dated() -> str:
    if source() != "user":
        return ""
    try:
        d = json.loads(meta_path().read_text(encoding="utf-8"))
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(d.get("excel_date") or "")):
            return d["excel_date"]
    except Exception:
        pass
    try:
        import time
        return time.strftime("%Y-%m-%d", time.localtime(path().stat().st_mtime))
    except OSError:
        return ""


def set_dated(day: str) -> None:
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(day or "")):
        meta_path().parent.mkdir(parents=True, exist_ok=True)
        meta_path().write_text(json.dumps({"excel_date": day}, ensure_ascii=False), encoding="utf-8")


def source() -> str:
    if path().exists():
        return "user"
    return "bundled" if BUNDLED.exists() else ""


def _decode(raw: bytes) -> str:
    for enc in ("euc-kr", "cp949", "utf-8"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def _cells(row_html: str) -> list[tuple[str, int]]:
    out = []
    for m in re.finditer(r"<t[dh]([^>]*)>(.*?)</t[dh]>", row_html, re.S | re.I):
        span = re.search(r'rowspan="?(\d+)', m.group(1) or "", re.I)
        text = _html.unescape(re.sub(r"<[^>]+>", "", m.group(2))).strip()
        out.append((text, int(span.group(1)) if span else 1))
    return out


def parse(raw: bytes) -> list[dict]:
    text = _decode(raw)
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", text, re.S | re.I)
    items: list[dict] = []
    category = business = ""
    for row in rows:
        cells = _cells(row)
        if not cells:
            continue
        if len(cells) == 1:
            category, business = cells[0][0], ""
            continue
        if len(cells) == _COLS_WITH_BIZ:
            business = cells[0][0]
            name, eng, dest = cells[1][0], cells[2][0], cells[3][0]
        elif len(cells) == _COLS_WITHOUT_BIZ:
            name, eng, dest = cells[0][0], cells[1][0], cells[2][0]
        else:
            continue
        if not name or name in ("서식명", "편집기 분류"):
            continue
        items.append({"category": category, "business": business, "name": name,
                      "english": eng, "dest": dest})
    return items


def save(items: list[dict], excel_date: str = "") -> dict:
    from core.forms import store
    idx = store.krx_index()
    by_name = {}
    for code, meta in idx.items():
        key = re.sub(r"[\s()·ㆍ]", "", meta.get("name") or "")
        if key:
            by_name.setdefault(key, code)
    linked = 0
    for it in items:
        code = by_name.get(re.sub(r"[\s()·ㆍ]", "", it["name"]))
        it["code"] = code or ""
        if code:
            linked += 1
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    if excel_date:
        set_dated(excel_date)
    else:
        meta_path().unlink(missing_ok=True)
    return {"ok": True, "count": len(items), "linked": linked, "dated": dated(),
            "categories": len({i["category"] for i in items}),
            "businesses": len({i["business"] for i in items if i["business"]}),
            "path": str(p)}


def load() -> list[dict]:
    for p in (path(), BUNDLED):
        if not p.exists():
            continue
        try:
            got = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(got, list) and got:
                return got
        except Exception:
            continue
    return []


def tree() -> list[dict]:
    out: dict = {}
    for it in load():
        cat = out.setdefault(it["category"] or "(분류 없음)",
                             {"name": it["category"] or "(분류 없음)", "businesses": {}})
        biz = cat["businesses"].setdefault(it["business"] or "(업무 없음)",
                                           {"name": it["business"] or "(업무 없음)",
                                            "forms": []})
        biz["forms"].append({"name": it["name"], "code": it.get("code") or "",
                             "dest": it.get("dest") or "",
                             "english": it.get("english") or ""})
    return [{"name": c["name"],
             "businesses": [{"name": b["name"], "forms": b["forms"]}
                            for b in c["businesses"].values()]}
            for c in out.values()]


def business_of(code: str) -> dict | None:
    code = str(code).strip()
    for it in load():
        if it.get("code") == code:
            return {"category": it["category"], "business": it["business"],
                    "name": it["name"], "dest": it.get("dest") or ""}
    return None

from __future__ import annotations

def _kd_home():
    from core.runtime import home as _h
    return _h()


import io
import json
import os
import re
import ssl
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

SOURCE_URL = "https://filer.fss.or.kr/dartedit/Resource/Code/Document.xml.zip"
UA = "Mozilla/5.0 (compatible; kindart/1.0)"


def catalog_dir() -> Path:
    return _kd_home() / "catalog"


def _paths() -> tuple[Path, Path, Path]:
    d = catalog_dir()
    return d / "Document.xml", d / "catalog.json", d / "codes.json"


def is_available() -> bool:
    return _paths()[2].exists()


def parse_catalog(raw: bytes) -> tuple[list, dict]:
    text = raw.decode("euc-kr", "replace")
    text = re.sub(r"<\?xml[^>]*\?>", "", text, count=1)
    root = ET.fromstring(text)

    tree: list[dict] = []
    codes: dict[str, dict] = {}
    order = {"report": 3, "appendix": 2, "business": 1}

    def note(code: str, name: str, kind: str, cats: list[str]):
        if not code:
            return
        e = codes.setdefault(code, {"code": code, "name": name, "kind": kind,
                                    "categories": []})
        if name and not e.get("name"):
            e["name"] = name
        if order.get(kind, 0) > order.get(e["kind"], 0):
            e["kind"] = kind
        path = " > ".join([c for c in cats if c])
        if path and path not in e["categories"]:
            e["categories"].append(path)

    for main in root.iter("MAIN"):
        mname = main.get("name", "")
        mnode = {"name": mname, "businesses": []}
        for biz in main.findall("BUSINESS"):
            bid, bname = biz.get("id", ""), biz.get("name", "")
            note(bid, bname, "business", [mname, bname])
            bnode = {"code": bid, "name": bname, "reports": []}
            for rpt in biz.findall("REPORT"):
                rid, rname = rpt.get("id", ""), rpt.get("name", "")
                note(rid, rname, "report", [mname, bname])
                rnode = {"code": rid, "name": rname, "appendix": []}
                for apx in rpt.findall("APPENDIX"):
                    aid = apx.get("id", "")
                    note(aid, "", "appendix", [mname, bname, rname])
                    rnode["appendix"].append({"code": aid, "type": apx.get("type", ""),
                                              "invisible": apx.get("invisible") == "Y"})
                bnode["reports"].append(rnode)
            mnode["businesses"].append(bnode)
        tree.append(mnode)
    return tree, codes


def fetch(timeout: int = 60) -> dict:
    doc_p, tree_p, codes_p = _paths()
    doc_p.parent.mkdir(parents=True, exist_ok=True)
    try:
        import certifi
        ctx = ssl.create_default_context(cafile=certifi.where())
    except Exception:
        ctx = ssl.create_default_context()
    req = urllib.request.Request(SOURCE_URL, headers={"User-Agent": UA})
    raw_zip = urllib.request.urlopen(req, timeout=timeout, context=ctx).read()
    if not zipfile.is_zipfile(io.BytesIO(raw_zip)):
        raise RuntimeError("배포처 응답이 zip 이 아닙니다 — 주소가 바뀌었을 수 있습니다.")
    with zipfile.ZipFile(io.BytesIO(raw_zip)) as z:
        name = next(n for n in z.namelist() if n.lower().endswith("document.xml"))
        raw = z.read(name)
    tree, codes = parse_catalog(raw)
    doc_p.write_bytes(raw)
    tree_p.write_text(json.dumps(tree, ensure_ascii=False, indent=1), encoding="utf-8")
    codes_p.write_text(json.dumps(codes, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"categories": len(tree), "codes": len(codes), "dir": str(doc_p.parent)}


def _load_codes() -> dict:
    p = _paths()[2]
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def form_info(code: str) -> dict | None:
    c = _load_codes().get(str(code).strip())
    return dict(c) if c else None


def appendix_of(code: str) -> list[dict]:
    tree_p = _paths()[1]
    if not tree_p.exists():
        return []
    try:
        tree = json.loads(tree_p.read_text(encoding="utf-8"))
    except Exception:
        return []
    codes = _load_codes()
    want = str(code).strip()
    for main in tree:
        for biz in main.get("businesses", []):
            for rpt in biz.get("reports", []):
                if str(rpt.get("code")) != want:
                    continue
                out = []
                for a in rpt.get("appendix", []):
                    if a.get("invisible"):
                        continue
                    meta = codes.get(str(a.get("code")), {})
                    out.append({"code": a.get("code"),
                                "name": meta.get("name") or f"서식 {a.get('code')}",
                                "type": a.get("type", "")})
                return out
    return []

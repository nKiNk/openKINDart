from __future__ import annotations

def _kd_home():
    from core.runtime import home as _h
    return _h()


import html as _html
import json
import os
import re
from pathlib import Path

CUES = ("신고한다", "신고하여야", "제출한다", "제출하여야", "공시한다",
        "당일", "익일", "다음 날", "다음날", "이내", "지체없이", "지체 없이",
        "까지 신고", "영업일")

NOT_DEADLINE = ("기재한다", "기재하되", "적는다", "표시한다", "산정한다")

MAX_PER_CODE = 3
SNIPPET = 240


def path() -> Path:
    home = _kd_home()
    return home / "deadlines.json"


def _clean(raw: str) -> str:
    t = _html.unescape(str(raw or ""))
    t = re.sub(r"<br\s*/?>", "\n", t, flags=re.I)
    t = re.sub(r"&cr;", "\n", t)
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"[ \t]+", " ", t).strip()


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.。])\s+|\n+", text)
    return [p.strip() for p in parts if p.strip()]


def _pick(text: str) -> list[str]:
    out = []
    for s in _sentences(text):
        if len(s) < 12 or len(s) > SNIPPET:
            continue
        if not any(c in s for c in CUES):
            continue
        if any(n in s for n in NOT_DEADLINE):
            continue
        out.append(s)
        if len(out) >= MAX_PER_CODE:
            break
    return out


def build() -> dict:
    from core.forms import store as fs
    table: dict = {}

    idx = fs.krx_index()
    d = fs.forms_dir() / "krx"
    if d.is_dir():
        for sub in sorted(x for x in d.iterdir() if x.is_dir()):
            code = sub.name
            for f in sorted(sub.glob("*.txt")):
                m = re.search(r"\(([^)]+)\)", f.name)
                ver = m.group(1) if m else ""
                try:
                    raw = f.read_text(encoding="utf-8", errors="replace")
                except Exception:
                    continue
                hits = _pick(_clean(raw))
                if hits:
                    name = (idx.get(code) or {}).get("name") or code
                    table[code] = [{"text": h,
                                    "source": f"{name} {code}({ver}) 기재요령"}
                                   for h in hits]
                break

    dd = fs.forms_dir() / "dart"
    if dd.is_dir():
        try:
            from lxml import etree
            from core.codec import dsd_form
        except Exception:
            etree = None
        if etree is not None:
            for sub in sorted(x for x in dd.iterdir() if x.is_dir()):
                for f in sorted(sub.glob("*.dst")):
                    code = f.name.split("@", 1)[0]
                    if code in table:
                        continue
                    try:
                        notes = dsd_form.parse_notes(etree.fromstring(f.read_bytes()))
                    except Exception:
                        continue
                    body = _clean("\n".join(p["text"] for n in notes
                                            for p in n.get("paras", [])))
                    hits = _pick(body)
                    if hits:
                        nm = fs.dart_doc_name(code) or code
                        table[code] = [{"text": h, "source": f"{nm} {code} 작성지침"}
                                       for h in hits]

    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(table, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"ok": True, "codes": len(table),
            "phrases": sum(len(v) for v in table.values()), "path": str(p)}


def load() -> dict:
    p = path()
    if not p.exists():
        return {}
    try:
        got = json.loads(p.read_text(encoding="utf-8"))
        return got if isinstance(got, dict) else {}
    except Exception:
        return {}


def for_code(code: str) -> list[dict]:
    return load().get(str(code).strip()) or []

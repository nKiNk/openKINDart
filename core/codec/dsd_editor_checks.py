from __future__ import annotations

import re
from collections import Counter

_A_RE = re.compile(r'<A\s+REFNO="([^"|]*)\|([A-Z]+-\d+)\|([A-Z]+-\d+)\|[^"]*"[^>]*>(.*?)</A>', re.S)
_LIB_RE = re.compile(r"<LIBRARY\b.*?</LIBRARY>", re.S)
_TAG_RE = re.compile(r"<[^>]+>")


def anchors(text: str) -> list[dict]:
    libs = [(m.start(), m.end()) for m in _LIB_RE.finditer(text)]
    out = []
    for m in _A_RE.finditer(text):
        out.append({"id": m.group(2), "target": m.group(3), "section": m.group(1).strip(),
                    "text": _TAG_RE.sub("", m.group(4)).strip()[:80],
                    "line": text.count("\n", 0, m.start()) + 1, "pos": m.start(),
                    "in_library": any(a <= m.start() < b for a, b in libs)})
    return out


def problems(text: str) -> list[dict]:
    rows = anchors(text)
    count = Counter(r["id"] for r in rows)
    pairs = {(r["id"], r["target"]) for r in rows}
    out = []
    for aid, n in sorted(count.items()):
        if n > 1:
            where = [r for r in rows if r["id"] == aid]
            out.append({"code": "ANCHOR_DUP", "id": aid, "count": n,
                        "lines": [r["line"] for r in where],
                        "message": f"상호참조 {aid} 가 {n}번 있습니다(한 번만 있어야 함). "
                                   f"같은 참조 표가 두 벌 들어간 경우가 많습니다: "
                                   + ", ".join(f"{r['line']}행{'(LIBRARY)' if r['in_library'] else ''}" for r in where)})
    for r in rows:
        if (r["target"], r["id"]) not in pairs:
            out.append({"code": "ANCHOR_ORPHAN", "id": r["id"], "target": r["target"], "lines": [r["line"]],
                        "message": f"상호참조 {r['id']}→{r['target']} 의 짝({r['target']}→{r['id']})이 없습니다({r['line']}행)."})
    return out


def summary(found: list[dict]) -> str:
    if not found:
        return ""
    dup = sum(1 for p in found if p["code"] == "ANCHOR_DUP")
    orph = sum(1 for p in found if p["code"] == "ANCHOR_ORPHAN")
    parts = ([f"중복 {dup}건"] if dup else []) + ([f"짝 없음 {orph}건"] if orph else [])
    return "DART 편집기에서 열리지 않을 상호참조 문제: " + ", ".join(parts)

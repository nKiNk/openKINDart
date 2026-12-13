from __future__ import annotations

import json
import re
import time
from pathlib import Path

_TOK_RE = re.compile(r"<(/?)(SECTION-\d|TABLE-GROUP|LIBRARY|INSERTION)\b([^>]*)>|<TITLE\b[^>]*>(.*?)</TITLE>", re.S)
_ACLASS_RE = re.compile(r'\bACLASS="([^"]*)"')
_FILENAME_RE = re.compile(r"<FILENAME\b[^>]*>(.*?)</FILENAME>", re.S)
_COMMENT_RE = re.compile(r"<COMMENT\b[^>]*>(.*?)</COMMENT>", re.S)
_LIBLIST_RE = re.compile(r"<LIBRARYLIST\b[^>]*>(.*?)</LIBRARYLIST>", re.S)
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def _plain(s: str) -> str:
    return _WS_RE.sub(" ", _TAG_RE.sub("", s or "").replace("&amp;cr;", " ").replace("&cr;", " ")).strip()


def _scopes(text: str) -> list[tuple[int, dict]]:
    stack: list[tuple[str, str]] = []
    marks: list[tuple[int, dict]] = []
    title_of: dict[int, str] = {}

    def snap(pos):
        sec = [title_of[d] for d in sorted(title_of)]
        grp = next((v for t, v in reversed(stack) if t == "TABLE-GROUP"), "")
        lib = next((v for t, v in reversed(stack) if t == "LIBRARY"), None)
        marks.append((pos, {"section": sec, "group": grp, "library": lib}))

    for m in _TOK_RE.finditer(text):
        if m.group(4) is not None:
            depth = sum(1 for t, _ in stack if t.startswith("SECTION-"))
            if depth:
                title_of = {d: v for d, v in title_of.items() if d < depth}
                title_of[depth] = _plain(m.group(4))[:60]
                snap(m.end())
            continue
        close, tag, attrs = m.group(1), m.group(2), m.group(3)
        if not close:
            val = ""
            if tag == "TABLE-GROUP":
                a = _ACLASS_RE.search(attrs or "")
                val = a.group(1) if a else ""
            elif tag == "LIBRARY":
                f = _FILENAME_RE.search(text, m.end(), m.end() + 400)
                val = _plain(f.group(1)) if f else ""
            stack.append((tag, val))
        else:
            for i in range(len(stack) - 1, -1, -1):
                if stack[i][0] == tag:
                    if tag.startswith("SECTION-"):
                        depth = sum(1 for t, _ in stack[:i + 1] if t.startswith("SECTION-"))
                        title_of = {d: v for d, v in title_of.items() if d < depth}
                    del stack[i:]
                    break
        snap(m.end())
    return marks


def _scope_at(marks: list[tuple[int, dict]], pos: int) -> dict:
    lo, hi, best = 0, len(marks) - 1, {"section": [], "group": "", "library": None}
    while lo <= hi:
        mid = (lo + hi) // 2
        if marks[mid][0] <= pos:
            best, lo = marks[mid][1], mid + 1
        else:
            hi = mid - 1
    return best


def build(text: str) -> dict:
    try:
        from core.codec import dsd_codec as dc, dsd_rollover as ro
    except ImportError:
        import dsd_codec as dc, dsd_rollover as ro
    marks = _scopes(text)
    tables = ro.scan_tables(text)
    fields = dc.scan_fields(text)
    by_start = {f["inner_start"]: f for f in fields}
    comments = [(m.start(), m.end(), _plain(m.group(1))) for m in _COMMENT_RE.finditer(text)]
    out_tables = []
    prev_end = 0
    for t in tables:
        sc = _scope_at(marks, t["start"] + 1)
        note = next((c for s, e, c in reversed(comments) if prev_end <= s and e <= t["start"] and c), "")
        prev_end = t["end"]
        rows = t["rows"]
        head = []
        for r in rows[:2]:
            head += [c["text"] for c in r["cells"] if c["text"] and c["tag"] in ("TH", "TD")]
        tf = []
        for r in rows:
            label_left = ""
            for c in r["cells"]:
                f = by_start.get(c["start"])
                if c["tag"] in ("TH", "TD") and c["text"]:
                    label_left = c["text"]
                if not f:
                    continue
                top = next((x["text"] for rr in rows[:2] for x in rr["cells"]
                            if x["col"] <= c["col"] < x["col"] + x["colspan"] and x["tag"] == "TH" and x["text"]), "")
                tf.append({"code": f["code"], "occ": f["occ"], "tag": f["tag"],
                           "label": " / ".join(x for x in (label_left, top) if x)[:80],
                           "cell": f"t{t['index']}-r{r['index']}-c{r['cells'].index(c)}",
                           "value": (f["value"] or "")[:40]})
        out_tables.append({"table": t["index"], "section": sc["section"], "group": sc["group"],
                           "library": sc["library"], "rows": len(rows),
                           "head": [h[:30] for h in head[:12]], "fields": tf,
                           **({"note": note[:300]} if note else {})})
    inserts = []
    for m in re.finditer(r"<INSERTION\b[^>]*>(.*?)(?=<LIBRARY\b|</INSERTION>)", text, re.S):
        c, l = _COMMENT_RE.search(m.group(1)), _LIBLIST_RE.search(m.group(1))
        if l and _plain(l.group(1)):
            inserts.append({"section": _scope_at(marks, m.start())["section"],
                            "comment": _plain(c.group(1))[:80] if c else "", "unit": _plain(l.group(1))[:80]})
    sections = []
    for pos, sc in marks:
        if sc["section"] and (not sections or sections[-1] != sc["section"]):
            sections.append(sc["section"])
    return {"doc_code": dc.doc_code(text), "sections": sections, "tables": out_tables, "inserts": inserts}


def attach_form_notes(doc_map: dict, form_text: str) -> int:
    try:
        fmap = build(form_text)
    except Exception:
        return 0
    def key(t):
        return (_norm(" > ".join(t.get("section") or [])[-60:]), _norm(" ".join((t.get("head") or [])[:4])))
    by_key: dict = {}
    for t in fmap.get("tables", []):
        if t.get("note"):
            by_key.setdefault(key(t), t["note"])
    by_head: dict = {}
    for t in fmap.get("tables", []):
        if t.get("note"):
            by_head.setdefault(_norm(" ".join((t.get("head") or [])[:4])), t["note"])
    n = 0
    for t in doc_map.get("tables", []):
        if t.get("note"):
            continue
        note = by_key.get(key(t)) or (by_head.get(_norm(" ".join((t.get("head") or [])[:4]))) if t.get("head") else None)
        if note:
            t["note"] = note
            t["note_from"] = "form"
            n += 1
    return n


def text_of_bytes(data: bytes) -> str:
    import io
    import zipfile
    if zipfile.is_zipfile(io.BytesIO(data)):
        z = zipfile.ZipFile(io.BytesIO(data))
        name = next((n for n in z.namelist() if n.lower().endswith("contents.xml")), None)
        data = z.read(name) if name else b""
    return data.decode("utf-8", errors="replace").lstrip("\ufeff")


def _norm(s: str) -> str:
    return _WS_RE.sub("", str(s or "")).lower()


def _hit(q: str, hay: str) -> float:
    if not q:
        return 0.0
    if q in hay:
        return 1.0
    if len(q) >= 4:
        grams = {q[i:i + 2] for i in range(len(q) - 1)}
        if sum(1 for g in grams if g in hay) / len(grams) >= 0.75:
            return 0.5
    return 0.0


def find(fmap: dict, query: str, notes: list[dict] | None = None, limit: int = 8) -> list[dict]:
    terms = [t for t in re.split(r"[^0-9A-Za-z가-힣_]+", str(query or "")) if t]
    nterms = [_norm(t) for t in terms]
    out = []
    for n in notes or []:
        hay = _norm(" ".join([n.get("item", ""), n.get("where", ""), n.get("note", "")]))
        hit = sum(_hit(t, hay) for t in nterms)
        if hit >= 1:
            out.append({"kind": "note", "score": 100 + hit, **{k: n.get(k) for k in ("item", "where", "note", "count")}})
    for t in fmap.get("tables", []):
        sec = " > ".join(t["section"])
        hay_title = _norm(sec + " " + t["group"] + " " + (t["library"] or ""))
        hay_head = _norm(" ".join(t["head"]))
        score, hit_fields = 0, []
        for q in nterms:
            if not q:
                continue
            score += 3 * _hit(q, hay_title) + 2 * _hit(q, hay_head)
        for f in t["fields"]:
            fh = _norm(f["label"] + " " + f["code"])
            k = sum(_hit(q, fh) for q in nterms)
            if k:
                hit_fields.append((k, f))
        if hit_fields:
            score += max(k for k, _ in hit_fields) * 2
        if score:
            hit_fields.sort(key=lambda x: -x[0])
            out.append({"kind": "table", "score": score, "table": t["table"], "section": sec,
                        "group": t["group"], "library": t["library"], "head": t["head"][:6],
                        "fields": [f for _, f in hit_fields[:6]] or t["fields"][:3],
                        **({"note": t["note"]} if t.get("note") else {})})
    out.sort(key=lambda x: -x["score"])
    return out[:limit]


def notes_path(doc_code: str) -> Path:
    from core.runtime import home
    return home() / "forms" / "notes" / f"{re.sub(r'[^0-9A-Za-z_-]', '_', doc_code or 'unknown')}.json"


def load_notes(doc_code: str) -> list[dict]:
    p = notes_path(doc_code)
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else []
    except Exception:
        return []


def add_note(doc_code: str, item: str, where: str, note: str = "", tid: str = "") -> dict:
    item, where = str(item or "").strip()[:120], str(where or "").strip()[:200]
    if not item or not where:
        raise ValueError("item 과 where 가 필요합니다")
    rows = load_notes(doc_code)
    hit = next((r for r in rows if _norm(r.get("item")) == _norm(item)), None)
    if hit:
        hit.update(where=where, note=str(note or hit.get("note") or "")[:300],
                   count=int(hit.get("count") or 1) + 1, ts=time.strftime("%Y-%m-%dT%H:%M:%S"))
    else:
        hit = {"item": item, "where": where, "note": str(note or "")[:300], "count": 1,
               "tid": tid, "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}
        rows.append(hit)
    p = notes_path(doc_code)
    p.parent.mkdir(parents=True, exist_ok=True)
    from core import fsatomic
    fsatomic.write_text(p, json.dumps(rows, ensure_ascii=False, indent=1))
    return hit


_CACHE: dict[str, dict] = {}


def text_of(path) -> str:
    import zipfile
    p = Path(path)
    if zipfile.is_zipfile(p):
        z = zipfile.ZipFile(p)
        name = next((n for n in z.namelist() if n.lower().endswith("contents.xml")), None)
        raw = z.read(name) if name else b""
    else:
        raw = p.read_bytes()
    for enc in ("utf-8", "cp949"):
        try:
            return raw.decode(enc).lstrip("﻿")
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace").lstrip("﻿")


def doc_code_of(text: str) -> str:
    try:
        from core.codec import dsd_codec as dc
        return dc.doc_code(text) or "unknown"
    except Exception:
        return "unknown"


def lookup(text: str, query: str, limit: int = 8, form_text: str | None = None) -> dict:
    import hashlib
    key = hashlib.sha256(text.encode("utf-8", "replace")).hexdigest() + ("+form" if form_text else "")
    fmap = _CACHE.get(key)
    if fmap is None:
        fmap = build(text)
        if form_text:
            attach_form_notes(fmap, form_text)
        if len(_CACHE) > 8:
            _CACHE.clear()
        _CACHE[key] = fmap
    code = fmap.get("doc_code") or "unknown"
    found = find(fmap, query, load_notes(code), limit)
    out = {"form": code, "query": query, "matches": found,
           "tables_total": len(fmap["tables"])}
    if not found:
        out["sections"] = [" > ".join(s) for s in fmap["sections"][:60]]
        out["hint"] = "맞는 표가 없다. 절 목록에서 고른 절 이름으로 다시 찾거나, 찾은 뒤 form_note 로 남겨라."
    return out

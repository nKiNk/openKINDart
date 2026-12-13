from __future__ import annotations

def _kd_home():
    from core.runtime import home as _h
    return _h()


import html as _html
import os
import re
import sqlite3
import json
import hashlib
import threading
from pathlib import Path

CHUNK_MAX = 1200
SNIPPET_MAX = 700
_REBUILD_LOCK = threading.Lock()


def _cached_sources(paths, parser):
    con = _connect()
    out = []
    try:
        con.execute("CREATE TABLE IF NOT EXISTS source_cache(path TEXT PRIMARY KEY, stamp TEXT, body TEXT)")
        for path in sorted(paths):
            stat = path.stat()
            stamp = f"v1:{stat.st_mtime_ns}:{stat.st_ctime_ns}:{stat.st_size}"
            key = str(path.resolve())
            cached = con.execute("SELECT stamp,body FROM source_cache WHERE path=?", (key,)).fetchone()
            if cached and cached["stamp"] == stamp:
                rows = json.loads(cached["body"])
            else:
                failures = len(_FAILED)
                rows = parser(path)
                if len(_FAILED) == failures:
                    con.execute("INSERT OR REPLACE INTO source_cache VALUES(?,?,?)",
                                (key, stamp, json.dumps(rows, ensure_ascii=False)))
            out.extend(rows)
        con.commit()
    finally:
        con.close()
    return out


def db_path() -> Path:
    home = _kd_home()
    return home / "knowledge.db"


def _connect() -> sqlite3.Connection:
    p = db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(p, timeout=30)
    con.execute("PRAGMA journal_mode=WAL")
    con.row_factory = sqlite3.Row
    return con


def _has_fts(con: sqlite3.Connection) -> bool:
    try:
        con.execute("CREATE VIRTUAL TABLE IF NOT EXISTS _fts_probe "
                    "USING fts5(x, tokenize='trigram')")
        con.execute("DROP TABLE IF EXISTS _fts_probe")
        return True
    except sqlite3.Error:
        return False


def _create(con: sqlite3.Connection) -> bool:
    fts = _has_fts(con)
    if fts:
        con.execute("CREATE VIRTUAL TABLE IF NOT EXISTS chunks USING fts5("
                    "text, source, code, version, kind, anchor, "
                    "tokenize='trigram')")
    else:
        con.execute("CREATE TABLE IF NOT EXISTS chunks (text TEXT, source TEXT, code TEXT, "
                    "version TEXT, kind TEXT, anchor TEXT)")
    return fts


def _clean(raw: str) -> str:
    t = _html.unescape(str(raw or ""))
    t = re.sub(r"<br\s*/?>", "\n", t, flags=re.I)
    t = re.sub(r"&cr;", "\n", t)
    t = re.sub(r"<[^>]+>", " ", t)
    t = re.sub(r"[ \t]+", " ", t)
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def _split_notes(text: str) -> list[str]:
    parts = re.split(r"(?m)(?=^\s*주\s*\d+\s*\))", text)
    out = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        while len(p) > CHUNK_MAX:
            cut = p.rfind("\n", 0, CHUNK_MAX)
            cut = cut if cut > CHUNK_MAX // 2 else CHUNK_MAX
            out.append(p[:cut].strip())
            p = p[cut:].strip()
        if p:
            out.append(p)
    return out


def _krx_chunks(path=None) -> list[dict]:
    from core.forms import store as fs
    out = []
    idx = fs.krx_index()
    d = fs.forms_dir() / "krx"
    if path is None:
        return _cached_sources(d.glob("*/*.txt"), _krx_chunks)
    if not d.is_dir():
        return out
    for sub in [path.parent]:
        code = sub.name
        name = (idx.get(code) or {}).get("name") or ""
        for f in sorted(sub.glob("*.txt")):
            if f != path:
                continue
            m = re.search(r"\(([^)]+)\)", f.name)
            ver = m.group(1) if m else ""
            try:
                raw = f.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue
            for memo in re.finditer(r'<ax:memo[^>]*id="([^"]*)"[^>]*>(.*?)</ax:memo>',
                                    raw, re.S):
                anchor, body = memo.group(1), _clean(memo.group(2))
                for chunk in _split_notes(body):
                    out.append({"text": chunk, "code": code, "version": ver,
                                "kind": "krx",
                                "anchor": "" if anchor == "ALL" else anchor,
                                "source": f"{name or code} {code}({ver}) 기재요령"})
    return out


def _dart_chunks(path=None) -> list[dict]:
    from core.forms import store as fs
    out = []
    d = fs.forms_dir() / "dart"
    if path is None:
        return _cached_sources(d.glob("*/*.dst"), _dart_chunks)
    if not d.is_dir():
        return out
    try:
        from lxml import etree
        from core.codec import dsd_form
    except Exception:
        return out
    for sub in [path.parent]:
        for f in sorted(sub.glob("*.dst")):
            if f != path:
                continue
            code = f.name.split("@", 1)[0]
            m = re.search(r"@([0-9_]+)\.dst$", f.name)
            ver = m.group(1).replace("_", ".") if m else ""
            try:
                root = etree.fromstring(f.read_bytes())
                notes = dsd_form.parse_notes(root)
            except Exception:
                continue
            name = fs.dart_doc_name(code) or code
            for n in notes:
                body = _clean("\n".join(p["text"] for p in n.get("paras", [])))
                if len(body) < 10:
                    continue
                for chunk in _split_notes(body):
                    out.append({"text": chunk, "code": code, "version": ver,
                                "kind": "dart", "anchor": n.get("aid") or "",
                                "source": f"{name} {code}({ver}) 작성지침"})
    return out


_FAILED: list = []


def _ref_chunks(selected=None) -> list[dict]:
    from core.knowledge import refs
    if selected is None:
        return _cached_sources([refs.guide_dir() / d["name"] for d in refs.current()], _ref_chunks)
    out = []
    for doc in refs.held():
        path = refs.guide_dir() / doc["name"]
        if path != selected:
            continue
        stem = re.sub(r"\.[A-Za-z0-9]+$", "", doc["name"])
        try:
            pages = refs.extract_text(path)
        except Exception as e:
            _FAILED.append({"name": doc["name"], "reason": str(e)[:120]})
            continue
        for page, text in pages:
            body = _clean(text)
            if len(body) < 40:
                continue
            for i in range(0, len(body), CHUNK_MAX):
                chunk = body[i:i + CHUNK_MAX].strip()
                if len(chunk) < 40:
                    continue
                where = f" p.{page}" if page else ""
                out.append({"text": chunk, "code": "", "version": "",
                            "kind": "ref", "anchor": str(page or ""),
                            "source": f"{stem}{where}"})
    return out


def _law_chunks(path=None) -> list[dict]:
    from core.dart.listed import ROOT
    d = ROOT / "data" / "reference" / "law"
    if path is None:
        return _cached_sources([p for p in d.glob("*.json") if p.name != "index.json"], _law_chunks) if d.is_dir() else []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        _FAILED.append({"name": path.name, "reason": str(e)[:120]})
        return []
    law, eff = data.get("law") or "", str(data.get("effective") or "")
    eff_s = f"{eff[:4]}-{eff[4:6]}-{eff[6:]}" if len(eff) == 8 else eff
    out = []
    for a in data.get("articles") or []:
        head = f"{law} {a['article']}({a.get('title') or ''})"
        body = _clean(a.get("text") or "")
        if len(body) < 10:
            continue
        for i in range(0, len(body), CHUNK_MAX):
            piece = body[i:i + CHUNK_MAX].strip()
            if len(piece) < 10:
                continue
            out.append({"text": (head + " " + piece) if i == 0 else piece, "code": data.get("law_id") or "",
                        "version": eff, "kind": "law", "anchor": a["article"],
                        "source": f"{law} {a['article']} (시행 {eff_s})"})
    return out


def rebuild() -> dict:
    with _REBUILD_LOCK:
        return _rebuild()


def _rebuild() -> dict:
    _FAILED.clear()
    rows = _krx_chunks() + _dart_chunks() + _ref_chunks() + _law_chunks()
    con = _connect()
    try:
        fts = _create(con)
        fields = ("text", "source", "code", "version", "kind", "anchor")
        def identity(row):
            return tuple(row[k] for k in fields)
        existing = {identity(r): r["rowid"] for r in con.execute("SELECT rowid,* FROM chunks")}
        wanted = {identity(r) for r in rows}
        con.executemany("DELETE FROM chunks WHERE rowid=?",
                        [(rid,) for row, rid in existing.items() if row not in wanted])
        con.executemany("INSERT INTO chunks (text, source, code, version, kind, anchor) VALUES (?,?,?,?,?,?)",
                        sorted(wanted - existing.keys()))
        con.commit()
    finally:
        con.close()
    try:
        from core.knowledge import deadlines as _dl
        dl_stat = _dl.build()
    except Exception as e:
        dl_stat = {"ok": False, "reason": type(e).__name__}
    return {"ok": True, "chunks": len(rows), "fts": fts,
            "deadlines": dl_stat,
            "krx": sum(1 for r in rows if r["kind"] == "krx"),
            "dart": sum(1 for r in rows if r["kind"] == "dart"),
            "ref": sum(1 for r in rows if r["kind"] == "ref"),
            "law": sum(1 for r in rows if r["kind"] == "law"),
            "failed": list(_FAILED),
            "db": str(db_path())}


def stats() -> dict:
    if not db_path().exists():
        return {"chunks": 0, "krx": 0, "dart": 0, "ref": 0, "db": str(db_path())}
    con = _connect()
    try:
        n = con.execute("SELECT count(*) FROM chunks").fetchone()[0]
        by = dict(con.execute("SELECT kind, count(*) FROM chunks GROUP BY kind").fetchall())
    except sqlite3.Error:
        return {"chunks": 0, "krx": 0, "dart": 0, "ref": 0, "db": str(db_path())}
    finally:
        con.close()
    return {"chunks": n, "krx": by.get("krx", 0), "dart": by.get("dart", 0),
            "ref": by.get("ref", 0), "db": str(db_path())}


def _terms(q: str) -> list[str]:
    return [t for t in re.split(r"[^0-9A-Za-z가-힣]+", str(q or "")) if t][:6]


def _spacing_candidates(con, terms, code, source_contains, limit, exact):
    folded = "replace(replace(replace(replace(text,' ',''),char(9),''),char(10),''),char(13),'')"
    where = [f"instr(lower({folded}), lower(?)) > 0" for _ in terms]
    args = list(terms)
    if code:
        where.append("code = ?")
        args.append(str(code))
    if source_contains:
        where.append("instr(source, ?) > 0")
        args.append(source_contains)
    candidates = [dict(r) for r in con.execute(
        "SELECT rowid,text,source,code,version,kind,anchor FROM chunks WHERE "
        + " AND ".join(where) + " ORDER BY rowid LIMIT 256", args)]
    candidates = list({r['rowid']: dict(r) for r in [*candidates, *exact]}.values())
    if not candidates:
        return []
    long_terms = [t for t in terms if len(t) >= 3]
    if not long_terms:
        return [{**r, "score": 0} for r in candidates[:limit]]
    try:
        con.execute("CREATE VIRTUAL TABLE temp.spacing_rank USING fts5(text,source,tokenize='trigram')")
        con.executemany("INSERT INTO spacing_rank(rowid,text,source) VALUES(?,?,?)", [
            (r['rowid'], re.sub(r'\s+', '', r['text']), re.sub(r'\s+', '', r['source'])) for r in candidates])
        indexed = {r['rowid']: r for r in candidates}
        ranked = con.execute("SELECT rowid,bm25(spacing_rank,1,3) AS score FROM spacing_rank "
                             "WHERE spacing_rank MATCH ? ORDER BY score,rowid LIMIT ?",
                             (' AND '.join('"' + t + '"' for t in long_terms), limit)).fetchall()
        return [{**indexed[r['rowid']], "score": r['score']} for r in ranked]
    except sqlite3.OperationalError:
        return [{**r, "score": 0} for r in candidates[:limit]]
    finally:
        con.execute("DROP TABLE IF EXISTS temp.spacing_rank")


def _old_stems() -> list[str]:
    try:
        from core.knowledge import refs
        return [re.sub(r"\.[A-Za-z0-9]+$", "", n) for n in refs.superseded()]
    except Exception:
        return []


def search_chunks(query: str, limit: int = 5, code: str = "", source_contains: str = "") -> list[dict]:
    old = _old_stems()
    if not old:
        return _search_all(query, limit, code, source_contains)
    rows = _search_all(query, int(limit) * 4 + 8, code, source_contains)
    keep = [r for r in rows if not any(r["source"] == s or str(r["source"]).startswith(s + " p.") for s in old)]
    return keep[:int(limit)]


def _search_all(query: str, limit: int = 5, code: str = "", source_contains: str = "") -> list[dict]:
    if not db_path().exists():
        return []
    terms = _terms(query)
    if not terms:
        return []
    con = _connect()
    try:
        where, args = [], []
        try:
            con.execute("SELECT 1 FROM chunks LIMIT 1")
        except sqlite3.Error:
            return []
        is_fts = bool(con.execute(
            "SELECT count(*) FROM sqlite_master WHERE name='chunks' AND sql LIKE '%fts5%'"
        ).fetchone()[0])
        if is_fts and all(len(t) >= 3 for t in terms):
            expr = " AND ".join(f'"{t}"' for t in terms)
            sql = ("SELECT rowid, text, source, code, version, kind, anchor, "
                   "bm25(chunks) AS score FROM chunks WHERE chunks MATCH ?")
            args = [expr]
            if code:
                sql += " AND code = ?"
                args.append(str(code))
            if source_contains:
                sql += " AND instr(source, ?) > 0"
                args.append(source_contains)
            sql += " ORDER BY score LIMIT ?"
            args.append(int(limit))
        else:
            for t in terms:
                where.append("instr(lower(text), lower(?)) > 0")
                args.append(t)
            sql = ("SELECT rowid, text, source, code, version, kind, anchor, 0 AS score "
                   "FROM chunks WHERE (" + " AND ".join(where) + ")")
            if code:
                sql += " AND code = ?"
                args.append(str(code))
            if source_contains:
                sql += " AND instr(source, ?) > 0"
                args.append(source_contains)
            sql += " LIMIT ?"
            args.append(int(limit))
        rows = con.execute(sql, args).fetchall()
        if any(re.search(r'[가-힣]{3}', t) for t in terms):
            spaced = _spacing_candidates(con, terms, code, source_contains, int(limit), rows)
            if spaced:
                rows = spaced
        rows = [{**dict(r), "match": "all"} for r in rows]
        if is_fts and len(rows) < int(limit):
            rows += _partial(con, terms, code, source_contains, int(limit) - len(rows),
                             {r["rowid"] for r in rows})
    except sqlite3.Error:
        return []
    finally:
        con.close()
    return rows


def _partial(con, terms, code, source_contains, limit, seen) -> list[dict]:
    long_terms = [t for t in terms if len(t) >= 3]
    if not long_terms or limit <= 0:
        return []
    sql = ("SELECT rowid, text, source, code, version, kind, anchor, bm25(chunks) AS score "
           "FROM chunks WHERE chunks MATCH ?")
    args: list = [" OR ".join(f'"{t}"' for t in long_terms)]
    if code:
        sql += " AND code = ?"
        args.append(str(code))
    if source_contains:
        sql += " AND instr(source, ?) > 0"
        args.append(source_contains)
    sql += " ORDER BY score LIMIT ?"
    args.append(limit + len(seen))
    out = []
    for r in con.execute(sql, args):
        if r["rowid"] not in seen:
            out.append({**dict(r), "match": "partial"})
        if len(out) >= limit:
            break
    return out


def search(query: str, limit: int = 5, code: str = "") -> list[dict]:
    terms = _terms(query)
    return [{"text": _snippet(r["text"], terms), "source": r["source"],
             "code": r["code"], "version": r["version"], "kind": r["kind"],
             "anchor": r["anchor"], "score": round(float(r["score"] or 0), 3),
             "match": r.get("match", "all")}
            for r in search_chunks(query, limit, code)]


def _snippet(text: str, terms: list[str]) -> str:
    hits = [text.lower().find(t.lower()) for t in terms]
    start = max(0, min((i for i in hits if i >= 0), default=0) - 150)
    return ("…" if start else "") + text[start:start + SNIPPET_MAX] + (
        "…" if start + SNIPPET_MAX < len(text) else "")

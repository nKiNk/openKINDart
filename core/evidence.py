from contextlib import contextmanager
import hashlib
import json
import sqlite3
import time


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


@contextmanager
def connect():
    from core.research_store import db_path
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=30)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA journal_mode=WAL")
        con.executescript("""
          CREATE TABLE IF NOT EXISTS evidence_sources(
            id TEXT PRIMARY KEY, source_key TEXT NOT NULL, body TEXT NOT NULL,
            observed REAL NOT NULL, previous TEXT);
          CREATE TABLE IF NOT EXISTS evidence_heads(source_key TEXT PRIMARY KEY, id TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS evidence_facts(
            id TEXT PRIMARY KEY, source_id TEXT NOT NULL, extractor TEXT NOT NULL,
            issuer TEXT, receipt TEXT, field TEXT, value TEXT, unit TEXT, period TEXT,
            locator TEXT, status TEXT);
          CREATE INDEX IF NOT EXISTS evidence_source ON evidence_facts(source_id,extractor);
          CREATE INDEX IF NOT EXISTS evidence_lookup ON evidence_facts(issuer,field,receipt);
          CREATE INDEX IF NOT EXISTS evidence_receipt ON evidence_facts(receipt,source_id);
          CREATE INDEX IF NOT EXISTS evidence_current ON evidence_heads(id);
          CREATE TABLE IF NOT EXISTS research_requests(
            key TEXT PRIMARY KEY, source_id TEXT NOT NULL, expires REAL NOT NULL);
          CREATE TABLE IF NOT EXISTS evidence_extractions(
            key TEXT PRIMARY KEY, body TEXT NOT NULL);
        """)
        with con:
            yield con
    finally:
        con.close()


def put_source(source_key, body):
    raw = canonical(body)
    sid = digest(source_key + "\0" + raw)
    with connect() as con:
        con.execute("BEGIN IMMEDIATE")
        previous = con.execute("SELECT id FROM evidence_heads WHERE source_key=?", (source_key,)).fetchone()
        con.execute("INSERT OR IGNORE INTO evidence_sources VALUES(?,?,?,?,?)",
                    (sid, source_key, raw, time.time(), previous[0] if previous else None))
        con.execute("INSERT INTO evidence_heads VALUES(?,?) ON CONFLICT(source_key) DO UPDATE SET id=excluded.id",
                    (source_key, sid))
    return sid


def source(sid):
    with connect() as con:
        row = con.execute("SELECT * FROM evidence_sources WHERE id=?", (sid,)).fetchone()
    if row is None:
        raise ValueError("근거 원문을 찾을 수 없습니다")
    out = dict(row)
    out["body"] = json.loads(out["body"])
    return out


def task_request_key(workspace, task_id, version, key):
    """Reuse validated responses only within the same task and workspace."""
    if not task_id:
        return None
    from pathlib import Path
    return "task:" + digest(canonical([str(Path(workspace).resolve()), task_id, version, key]))


def cached_request(key, now=None):
    from core import execution
    review = execution.review()
    if review and review.requires_refresh(key):
        return None
    with connect() as con:
        # A correction observed by another task invalidates older task-local hits.
        row = con.execute("""SELECT s.* FROM research_requests r
            JOIN evidence_sources s ON s.id=r.source_id
            JOIN evidence_heads h ON h.source_key=s.source_key AND h.id=s.id
            WHERE r.key=? AND r.expires>?""", (key, time.time() if now is None else now)).fetchone()
    if not row:
        return None
    return {**dict(row), "body": json.loads(row["body"])}


def cache_request(key, sid, expires):
    with connect() as con:
        con.execute("INSERT INTO research_requests VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET source_id=excluded.source_id,expires=excluded.expires",
                    (key, sid, expires))
    from core import execution
    review = execution.review()
    if review:
        review.mark_current(key)


def extraction(key, value=None):
    with connect() as con:
        if value is not None:
            con.execute("INSERT OR REPLACE INTO evidence_extractions VALUES(?,?)", (key, canonical(value)))
            return value
        row = con.execute("SELECT body FROM evidence_extractions WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else None


def put_facts(sid, extractor, rows):
    facts = []
    with connect() as con:
        if not con.execute("SELECT 1 FROM evidence_sources WHERE id=?", (sid,)).fetchone():
            raise ValueError("등록하지 않은 원문입니다")
        for row in rows:
            fid = digest(sid + "\0" + extractor + "\0" + canonical(row))
            con.execute("INSERT OR IGNORE INTO evidence_facts VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (fid, sid, extractor, row.get("issuer", ""), row.get("receipt", ""),
                         row["field"], canonical(row["value"]), row.get("unit", ""),
                         row.get("period", ""), row["locator"], row["status"]))
            facts.append(fid)
    return facts


def query(issuer="", field="", receipt="", limit=50, offset=0, source_id="", include_history=False):
    clauses, args = [], []
    for column, value in (("issuer", issuer), ("field", field), ("receipt", receipt), ("source_id", source_id)):
        if value:
            clauses.append(f"f.{column}=?")
            args.append(value)
    if not include_history:
        clauses.append("EXISTS(SELECT 1 FROM evidence_heads h WHERE h.id=f.source_id)")
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    with connect() as con:
        rows = con.execute("SELECT f.*,s.observed,s.source_key FROM evidence_facts f JOIN evidence_sources s ON s.id=f.source_id" + where + " ORDER BY f.id LIMIT ? OFFSET ?",
                           (*args, min(200, max(1, int(limit))), max(0, int(offset)))).fetchall()
    return [{**dict(r), "value": json.loads(r["value"])} for r in rows]

from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3

from core.runtime import home


@contextmanager
def connect(root=None):
    root = Path(root) if root is not None else home()
    root.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(root / "metadata.db", timeout=30)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, stamp TEXT, body TEXT)")
        con.execute("CREATE TABLE IF NOT EXISTS usage(id INTEGER PRIMARY KEY, tid TEXT, engine TEXT, model TEXT, input INTEGER, output INTEGER, ts TEXT)")
        con.execute("CREATE INDEX IF NOT EXISTS usage_tid ON usage(tid)")
        con.execute("CREATE TABLE IF NOT EXISTS usage_cache(usage_id INTEGER PRIMARY KEY, cache_read INTEGER, cache_write INTEGER)")
        con.execute("CREATE TABLE IF NOT EXISTS executions(id TEXT PRIMARY KEY, target TEXT, kind TEXT, state TEXT, started REAL, ended REAL, error TEXT)")
        con.execute("CREATE TABLE IF NOT EXISTS execution_events(id INTEGER PRIMARY KEY, run_id TEXT, ts REAL, kind TEXT, text TEXT)")
        con.execute("CREATE INDEX IF NOT EXISTS execution_events_run ON execution_events(run_id,id)")
        con.commit()
        yield con
        con.commit()
    finally:
        con.close()


def _stamp(path):
    st = path.stat()
    return f"{st.st_mtime_ns}:{st.st_ctime_ns}:{st.st_size}:{st.st_ino}"


def read_json(con, path):
    key = str(Path(path).resolve())
    path = Path(key)
    stamp = _stamp(path)
    cached = con.execute("SELECT stamp,body FROM files WHERE path=?", (key,)).fetchone()
    if cached and cached["stamp"] == stamp:
        return json.loads(cached["body"])
    from core.fsatomic import read_bytes
    raw = read_bytes(path).decode("utf-8")
    value = json.loads(raw)
    con.execute("INSERT OR REPLACE INTO files VALUES(?,?,?)", (key, stamp, raw))
    return value


def documents(root):
    root = Path(root)
    out = []
    with connect(root) as con:
        for path in sorted((root / "data" / "works").glob("*.json")):
            out.append(read_json(con, path))
    return out


class Document(dict):
    def __init__(self, value):
        super().__init__(value)
        self.original = json.loads(json.dumps(value))


def load(tid, root=None):
    root = Path(root) if root is not None else home()
    path = _work_path(root, tid)
    with connect(root) as con:
        return Document(read_json(con, path))


def _work_path(root, tid):
    base = (root / "data" / "works").resolve()
    path = (base / f"{tid}.json").resolve()
    if path.parent != base:
        raise ValueError("작업 경로 탈출 금지")
    return path


def save(value, root=None):
    from core.fsatomic import write_text
    root = Path(root) if root is not None else home()
    path = _work_path(root, value["tid"])
    with connect(root) as con:
        con.execute("BEGIN IMMEDIATE")
        current = read_json(con, path) if path.exists() else {}
        original = getattr(value, "original", None)
        if original is None:
            merged = dict(value)
        else:
            merged = dict(current)
            for key in original.keys() | value.keys():
                if key in value and key in original and value[key] == original[key]:
                    continue
                if key not in value:
                    if current.get(key) == original.get(key):
                        merged.pop(key, None)
                    continue
                if key in {"activity", "steps"} and isinstance(value[key], list):
                    prior = original.get(key) or []
                    if value[key][:len(prior)] == prior:
                        merged[key] = list(current.get(key) or []) + value[key][len(prior):]
                        continue
                if current.get(key) != original.get(key) and current.get(key) != value[key]:
                    raise ValueError(f"작업이 그 사이 바뀌었습니다: {key}")
                merged[key] = value[key]
        raw = json.dumps(merged, ensure_ascii=False, indent=1)
        write_text(path, raw)
        con.execute("INSERT OR REPLACE INTO files VALUES(?,?,?)", (str(path), _stamp(path), raw))
    value.clear()
    value.update(merged)
    if isinstance(value, Document):
        value.original = json.loads(raw)

from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

WINDOW_SECONDS = 75
LIMIT = 999
PER_SECOND = 13
MAX_CONCURRENCY = 24
_SEM = threading.BoundedSemaphore(MAX_CONCURRENCY)


def path() -> Path:
    from .client import home
    return home() / "opendart_window.db"


def _conn() -> sqlite3.Connection:
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + 30
    while True:
        c = sqlite3.connect(p, timeout=30, isolation_level=None)
        try:
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("CREATE TABLE IF NOT EXISTS calls(t REAL NOT NULL)")
            c.execute("CREATE INDEX IF NOT EXISTS calls_t ON calls(t)")
            c.execute("CREATE TABLE IF NOT EXISTS total(id INTEGER PRIMARY KEY CHECK (id = 1), n INTEGER NOT NULL)")
            c.execute("INSERT OR IGNORE INTO total VALUES (1, 0)")
            return c
        except sqlite3.OperationalError as exc:
            c.close()
            if (getattr(exc, 'sqlite_errorcode', 0) & 255) != sqlite3.SQLITE_BUSY or time.monotonic() >= deadline:
                raise
            time.sleep(.05)
        except BaseException:
            c.close()
            raise


def snapshot(clock=time.time) -> dict:
    c = _conn()
    try:
        now = clock()
        return {"window_seconds": WINDOW_SECONDS,
                "limit": LIMIT,
                "per_second": PER_SECOND,
                "calls_in_window": c.execute("SELECT COUNT(*) FROM calls WHERE t >= ?", (now-WINDOW_SECONDS,)).fetchone()[0],
                "total": c.execute("SELECT n FROM total WHERE id=1").fetchone()[0]}
    finally:
        c.close()


def acquire(clock=time.time, sleep=time.sleep, limit: int = LIMIT, window: float = WINDOW_SECONDS,
            per_second: int = PER_SECOND) -> float:
    waited = 0.0
    while True:
        now = clock()
        c = _conn()
        try:
            c.execute("BEGIN IMMEDIATE")
            c.execute("DELETE FROM calls WHERE t <= ?", (now - window,))
            n, oldest, latest = c.execute("SELECT COUNT(*),MIN(t),MAX(t) FROM calls").fetchone()
            gap = max(0.0, latest + 1.0 / per_second - now) if latest is not None else 0.0
            if n >= limit:
                gap = max(gap, oldest + window - now + 0.001)
            if gap <= 1e-8:
                c.execute("INSERT INTO calls VALUES (?)", (now,))
                c.execute("UPDATE total SET n=n+1 WHERE id=1")
                c.execute("COMMIT")
                return waited
            c.execute("COMMIT")
        finally:
            c.close()
        sleep(gap)
        waited += gap


def usage(clock=time.time, window: float = WINDOW_SECONDS) -> int:
    try:
        c = _conn()
        try:
            return c.execute("SELECT COUNT(*) FROM calls WHERE t >= ?", (clock() - window,)).fetchone()[0]
        finally:
            c.close()
    except sqlite3.Error:
        return 0


class slot:

    def __enter__(self):
        _SEM.acquire()
        try:
            self.waited = acquire()
        except BaseException:
            _SEM.release()
            raise
        return self

    def __exit__(self, *exc):
        _SEM.release()
        return False


def total() -> int:
    try:
        c = _conn()
        try:
            return int(c.execute("SELECT n FROM total WHERE id = 1").fetchone()[0])
        finally:
            c.close()
    except Exception:
        return -1

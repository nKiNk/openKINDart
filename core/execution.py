import threading
import time
import uuid
import json
from pathlib import Path
from contextlib import nullcontext, contextmanager
from contextvars import copy_context, ContextVar

from core.runtime import home, using_home
from core.metadata import connect

_LOCK = threading.RLock()
_ACTIVE = {}
_UPDATING = False
_SLOTS = threading.BoundedSemaphore(4)
_REQUEST_LOCKS = {}
_RUN_ID = ContextVar("kindart_run_id", default="")


def current_id():
    return _RUN_ID.get()


@contextmanager
def for_target(target):
    with _LOCK:
        rec = _ACTIVE.get((str(home()), str(target)))
        run_id = rec['id'] if rec and not rec['stop'].is_set() else ''
    token = _RUN_ID.set(run_id)
    try:
        yield
    finally:
        _RUN_ID.reset(token)


def set_review(value):
    with _LOCK:
        for rec in _ACTIVE.values():
            if rec["id"] == current_id():
                rec["review"] = value
                return


def review():
    # The CLI bridge and parallel API tools share the execution id, not a thread.
    with _LOCK:
        return next((rec.get("review") for rec in _ACTIVE.values() if rec["id"] == current_id()), None)


def record(text, kind="progress", root=None):
    if not current_id():
        return
    with connect(root) as con:
        con.execute("INSERT INTO execution_events(run_id,ts,kind,text) VALUES(?,?,?,?)",
                    (current_id(), time.time(), kind, str(text)))


def record_gate(stage, status, started, *, corrected=0, attempt=1):
    ended = time.time()
    seconds = max(0, time.perf_counter() - started)
    record(json.dumps({'type': 'gate_check', 'stage': stage, 'status': status,
                       'seconds': seconds, 'started_at': ended - seconds,
                       'corrected': corrected, 'attempt': attempt}, ensure_ascii=False), 'gate')


def attach_log(path):
    if current_id():
        try:
            relative = Path(path).resolve().relative_to(home().resolve()).as_posix()
        except ValueError:
            return
        record(relative, 'log_file')


def log_checks(relative, root=None):
    with connect(root) as con:
        rows = con.execute("SELECT e.* FROM execution_events e WHERE e.kind='gate' AND "
                           "e.run_id IN (SELECT run_id FROM execution_events WHERE kind='log_file' AND text=?) "
                           "ORDER BY e.id", (relative,)).fetchall()
    return [{**json.loads(r['text']), 'event_id': r['id'], 'run_id': r['run_id']} for r in rows]


def log_check_marks(root=None):
    with connect(root) as con:
        return {r[0]: r[1] for r in con.execute(
            "SELECT l.text,MAX(g.id) FROM execution_events l JOIN execution_events g ON l.run_id=g.run_id "
            "WHERE l.kind='log_file' AND g.kind='gate' GROUP BY l.text")}


def _save_check_only_log(run_id, root):
    with connect(root) as con:
        if con.execute("SELECT 1 FROM execution_events WHERE run_id=? AND kind='log_file'", (run_id,)).fetchone():
            return
        run = con.execute("SELECT * FROM executions WHERE id=?", (run_id,)).fetchone()
        rows = con.execute("SELECT * FROM execution_events WHERE run_id=? AND kind='gate' ORDER BY id", (run_id,)).fetchall()
    if not rows:
        return
    from core.fsatomic import write_text
    path = Path(root) / 'logs' / 'ask' / ('checks-' + run_id + '.jsonl')
    body = [f'[실행] KINDart 관문 계측 · 실행 {run_id}', f'[시작_epoch] {run["started"]}',
            f'[종료] {run["state"]} · {run["ended"] - run["started"]:.3f}초']
    body += [json.dumps({**json.loads(r['text']), 'event_id': r['id'], 'run_id': run_id}, ensure_ascii=False) for r in rows]
    write_text(path, '\n'.join(body) + '\n')


def _history_event(row):
    event = dict(row)
    if event['kind'] == 'gate':
        metric = json.loads(event['text'])
        labels = {'answer_citations': '답변 인용', 'evidence_values': '추출 인용',
                  'plan_machine': '계획 형식', 'plan_review': '계획 감리', 'expert_plan': '전문가 계획'}
        statuses = {'passed': '통과', 'rejected': '보완 필요', 'error': '검사 오류',
                    'corrected': '교정 후 통과', 'skipped': '미실행'}
        event['text'] = (f"{labels.get(metric['stage'], metric['stage'])} 검사 · "
                         f"{statuses.get(metric['status'], metric['status'])} · {metric['seconds']:.3f}초")
    return event


def outcome(state, error="", root=None):
    if current_id():
        with connect(root) as con:
            con.execute("UPDATE executions SET state=?,error=? WHERE id=?",
                        (state, str(error), current_id()))


def history(target, root=None, before=0, run_id="", before_event=0):
    with connect(root) as con:
        if run_id:
            runs = con.execute("SELECT * FROM executions WHERE target=? AND id=?", (target, run_id)).fetchall()
        else:
            runs = con.execute("SELECT * FROM executions WHERE target=? AND started<? ORDER BY started DESC LIMIT 30",
                               (target, before or time.time() + 1)).fetchall()
        rows = []
        for run in runs:
            events = con.execute("SELECT * FROM execution_events WHERE run_id=? AND kind!='log_file' AND id<? ORDER BY id DESC LIMIT 80",
                                 (run["id"], before_event or 9223372036854775807)).fetchall()
            first = events[-1]["id"] if events else 0
            more = first and con.execute("SELECT 1 FROM execution_events WHERE run_id=? AND kind!='log_file' AND id<? LIMIT 1", (run["id"], first)).fetchone()
            rows.append({**dict(run), "events": [_history_event(e) for e in reversed(events)],
                         "before_event": first if more else 0})
        return {"runs": rows, "before": runs[-1]["started"] if len(runs) == 30 and not run_id else 0}


class BusyError(RuntimeError):
    pass


def serialized(fn):
    import functools
    import inspect
    sig = inspect.signature(fn, eval_str=True)
    def lock_for(args, kwargs):
        tid = sig.bind(*args, **kwargs).arguments["tid"]
        with _LOCK:
            lock = _REQUEST_LOCKS.setdefault((str(home()), tid), threading.Lock())
        if not lock.acquire(blocking=False):
            raise BusyError("이미 실행 중입니다.")
        return lock
    if inspect.iscoroutinefunction(fn):
        @functools.wraps(fn)
        async def wrapped(*args, **kwargs):
            lock = lock_for(args, kwargs)
            try:
                return await fn(*args, **kwargs)
            finally:
                lock.release()
    else:
        @functools.wraps(fn)
        def wrapped(*args, **kwargs):
            lock = lock_for(args, kwargs)
            try:
                return fn(*args, **kwargs)
            finally:
                lock.release()
    wrapped.__signature__ = sig
    return wrapped


def active(target, root=None):
    with _LOCK:
        return (str(root or home()), str(target)) in _ACTIVE


def begin_update():
    global _UPDATING
    with _LOCK:
        if _ACTIVE or _UPDATING:
            raise BusyError('실행 중인 작업이 있습니다. 작업이 끝난 뒤 업데이트하세요.')
        _UPDATING = True


def end_update():
    global _UPDATING
    with _LOCK:
        _UPDATING = False


def busy():
    with _LOCK:
        return bool(_ACTIVE)


def updating():
    with _LOCK:
        return _UPDATING


def cancelled():
    with _LOCK:
        return any(rec['id'] == current_id() and rec['stop'].is_set() for rec in _ACTIVE.values())


def start(target, kind, fn, *, args=(), root=None, cancel=None, child=False, parent_target=""):
    root = root or home()
    key = (str(root), str(target))
    run_id = uuid.uuid4().hex
    ctx = copy_context()
    stop = threading.Event()
    with _LOCK:
        if _UPDATING:
            raise BusyError('업데이트 중입니다. 프로그램이 다시 연결되면 실행하세요.')
        parent = next((rec for k, rec in _ACTIVE.items()
                       if child and k[0] == str(root) and
                       (k[1] == parent_target if parent_target else rec['id'] == current_id())), None)
        if parent and parent['stop'].is_set():
            return None
        if key in _ACTIVE:
            return None
        _ACTIVE[key] = {"id": run_id, "stop": stop, "cancel": cancel,
                        "parent": parent['id'] if parent else None}
    try:
        with connect(root) as con:
            con.execute("INSERT INTO executions VALUES(?,?,?,?,?,?,?)",
                        (run_id, str(target), kind, "queued", time.time(), None, ""))
    except Exception:
        with _LOCK:
            _ACTIVE.pop(key, None)
        raise

    def run():
        _RUN_ID.set(run_id)
        error = ""
        state = "cancelled"
        try:
            with (nullcontext() if parent else _SLOTS), using_home(root):
                if stop.is_set():
                    return
                with connect(root) as con:
                    con.execute("UPDATE executions SET state='running' WHERE id=?", (run_id,))
                record("실행 시작", "started", root)
                fn(*args)
                with connect(root) as con:
                    result = con.execute("SELECT state,error FROM executions WHERE id=?", (run_id,)).fetchone()
                state = "cancelled" if stop.is_set() else (result["state"] if result["state"] != "running" else "finished")
                error = result["error"]
        except Exception as exc:
            error, state = f"{type(exc).__name__}: {exc}"[:500], "failed"
            import logging
            logging.getLogger(__name__).exception("작업 실행 실패: %s", target)
        finally:
            try:
                with connect(root) as con:
                    con.execute("UPDATE executions SET state=?,ended=?,error=? WHERE id=?",
                                (state, time.time(), error, run_id))
                    con.execute("INSERT INTO execution_events(run_id,ts,kind,text) VALUES(?,?,?,?)",
                                (run_id, time.time(), state, error or {"finished": "실행 완료", "cancelled": "사용자 중단", "failed": "실행 실패"}.get(state, state)))
                _save_check_only_log(run_id, root)
            finally:
                with _LOCK:
                    _ACTIVE.pop(key, None)
    thread = threading.Thread(target=lambda: ctx.run(run), daemon=True,
                              name=f"kindart-{kind}-{run_id[:8]}")
    with _LOCK:
        _ACTIVE[key]["thread"] = thread
    thread.start()
    return run_id


def cancel(target, root=None):
    with _LOCK:
        rec = _ACTIVE.get((str(root or home()), str(target)))
        if not rec:
            return False
        if rec["stop"].is_set():
            return False
        rec["stop"].set()
        callback = rec["cancel"]
        rec["cancel"] = None
        children = [key for key, child in _ACTIVE.items() if child.get('parent') == rec['id']]
    for child_root, child_target in children:
        cancel(child_target, child_root)
    if callback:
        with using_home(root or home()):
            callback()
    return True


def recover(root=None):
    with connect(root) as con:
        con.execute("UPDATE executions SET state='interrupted',ended=? WHERE state IN ('queued','running')",
                    (time.time(),))


def shutdown(root=None):
    root = root or home()
    with _LOCK:
        targets = [key[1] for key in _ACTIVE if key[0] == str(root)]
    for target in targets:
        cancel(target, root)
    with _LOCK:
        threads = [rec.get("thread") for key, rec in _ACTIVE.items() if key[0] == str(root)]
    deadline = time.monotonic() + 5
    for thread in threads:
        if thread and thread is not threading.current_thread():
            thread.join(max(0, deadline - time.monotonic()))

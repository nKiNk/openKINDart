from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

KINDS = {"research": "리서치", "work": "문서 작업", "auto": "자동 작업", "system": "시스템"}

MAX_RAW = 40_000_000

_SYSTEM_NAMES = ("server.log", "server.out", "skill_review.log", "promote_raw.log", "slow_requests.log")


def _kind_of(rel: str) -> str | None:
    p = Path(rel)
    parts = p.parts
    if len(parts) == 2 and parts[0] == "logs":
        n = parts[1]
        if n.endswith(".log") and n.startswith("rs_"):
            return "research"
        if n.endswith(".log") and n.startswith("wt_"):
            return "work"
        if n in _SYSTEM_NAMES or (n.endswith(".log") and n.startswith("ask_")):
            return "system"
        return None
    if len(parts) == 3 and parts[:2] == ("logs", "ask") and parts[2].endswith(".jsonl"):
        return "system"
    if len(parts) == 4 and parts[0] == "automations" and parts[2] == "runs" \
            and parts[3].endswith(".json"):
        return "auto"
    return None


def _tid_of(name: str) -> str:
    m = re.match(r"((?:rs|wt)_\d{14}_[0-9a-f]{8})_", name)
    return m.group(1) if m else ""


def _titles(root: Path) -> dict:
    try:
        from core.metadata import documents
        return {w.get("tid"): (w.get("title") or w.get("question") or "") for w in documents(root)}
    except Exception:
        return {}


def _ask_title(p: Path) -> str:
    try:
        with p.open(encoding="utf-8", errors="replace") as fh:
            m = re.search(r"호출 (.+?) · 대상 (.*)$", fh.readline().strip())
        return f"{m.group(1)} · {m.group(2)}".strip(" ·") if m else p.name
    except OSError:
        return p.name


def candidates(root: Path) -> list[Path]:
    out: list[Path] = []
    d = root / "logs"
    if d.is_dir():
        out += [p for p in d.iterdir() if p.is_file()]
        a = d / "ask"
        if a.is_dir():
            out += [p for p in a.glob("*.jsonl") if p.is_file()]
    au = root / "automations"
    if au.is_dir():
        out += [p for p in au.glob("*/runs/*.json") if p.is_file()]
    return out


def list_logs(root: Path, sent: dict | None = None) -> list[dict]:
    sent = sent or {}
    titles = _titles(root)
    from core.execution import log_check_marks
    check_marks = log_check_marks(root)
    rows = []
    for p in candidates(root):
        rel = p.relative_to(root).as_posix()
        kind = _kind_of(rel)
        if not kind:
            continue
        st = p.stat()
        tid = _tid_of(p.name)
        if kind == "auto":
            title = p.parent.parent.name
        elif kind == "system":
            title = _ask_title(p) if p.name.startswith("ask_") else p.name
        else:
            title = re.sub(r"^(리서치|문서 작업)\s*[:：]\s*", "", titles.get(tid) or "") or tid
        mark = f"{st.st_size}:{int(st.st_mtime)}"
        if rel in check_marks:
            mark += ':' + str(check_marks[rel])
        running = False
        if kind in ("research", "work"):
            try:
                with p.open(encoding="utf-8", errors="replace") as fh:
                    running = "(진행 중)" in fh.readline()
            except OSError:
                pass
        rows.append({"id": rel, "kind": kind, "kind_label": KINDS[kind], "tid": tid,
                     "title": title, "file": p.name, "size": st.st_size,
                     "mtime": int(st.st_mtime),
                     "sent": rel in sent,
                     "changed": rel in sent and sent[rel] != mark,
                     "mark": mark, "running": running})
    rows.sort(key=lambda r: -r["mtime"])
    return rows


def resolve(root: Path, rel: str) -> Path:
    rel = str(rel or "").replace("\\", "/").strip("/")
    if ".." in rel.split("/") or not _kind_of(rel):
        raise ValueError("보낼 수 없는 파일입니다.")
    p = (root / rel)
    if not p.is_file() or root.resolve() not in p.resolve().parents:
        raise ValueError("로그가 없습니다.")
    return p


def _secret_values() -> list[str]:
    from core.contrib import redact as rd
    return rd.secret_values()


def redact_log(text: str, secrets: list[str] | None = None, options: dict | None = None,
               identity: dict | None = None) -> tuple[str, int]:
    from core.contrib import redact as rd
    out, report = rd.redact(text, secrets=secrets, options=options, identity=identity)
    return out, rd.total(report)


_PREPARED: dict[tuple, dict] = {}
_PREPARED_MAX = 6


def _option_key(options: dict | None) -> str:
    from core.contrib import redact as rd
    o = options or {}
    return json.dumps([bool(o.get("company", True)), bool(o.get("address", True)), rd.clean_words(o.get("words"))],
                      ensure_ascii=False)


def prepare(root: Path, rel: str, options: dict | None = None) -> dict:
    from core.contrib import redact as rd
    p = resolve(root, rel)
    st = p.stat()
    from core.execution import log_checks
    checks = log_checks(p.relative_to(root).as_posix(), root)
    mark = f"{st.st_size}:{int(st.st_mtime)}"
    if checks:
        mark += ':' + str(max(c['event_id'] for c in checks))
    key = (str(p), mark, _option_key(options))
    hit = _PREPARED.get(key)
    if hit:
        return hit
    raw = p.read_bytes()
    truncated = len(raw) > MAX_RAW
    if truncated:
        raw = raw[-MAX_RAW:]
    body = raw.decode("utf-8", "replace")
    if checks:
        body += '\n' + '\n'.join(json.dumps(c, ensure_ascii=False) for c in checks) + '\n'
    text, report = rd.redact(body, options=options)
    out = {"text": text, "size": st.st_size, "redacted": rd.total(report), "report": report,
           "truncated": truncated, "mark": mark,
           "sha": hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]}
    while len(_PREPARED) >= _PREPARED_MAX:
        _PREPARED.pop(next(iter(_PREPARED)))
    _PREPARED[key] = out
    return out


def merge_reports(reports: list[dict]) -> dict:
    from core.contrib import redact as rd
    out: dict = {}
    for rep in reports:
        for cat, v in (rep or {}).items():
            slot = out.setdefault(cat, {"count": 0, "samples": []})
            slot["count"] += int(v.get("count") or 0)
            for smp in v.get("samples") or []:
                if smp not in slot["samples"] and len(slot["samples"]) < 5:
                    slot["samples"].append(smp)
    return {c: dict(out[c], label=rd.CATS[c], always=c in rd.ALWAYS) for c in rd.CATS if c in out}


def split_text(text: str, limit: int) -> list[str]:
    if len(text) <= limit:
        return [text]
    parts, i = [], 0
    while i < len(text):
        j = min(len(text), i + limit)
        if j < len(text):
            k = text.rfind("\n", i + limit // 2, j)
            if k > i:
                j = k + 1
        parts.append(text[i:j])
        i = j
    return parts

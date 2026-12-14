"""Private, local version history for approved knowledge and execution evidence."""

import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import threading
import time
from contextlib import contextmanager
from datetime import date, timedelta
from difflib import unified_diff
from functools import wraps
from pathlib import Path

from core import execution, fsatomic
from core.runtime import home

LOCK = threading.RLock()
LABEL = {
    "guide": "작업지침",
    "memory": "사용자 지침",
    "research": "연구 지침",
    "rule": "검증 규칙",
    "skill": "스킬",
    "automation": "자동 작업",
    "base": "기본 정책",
    "checks": "점검 항목",
    "agent": "에이전트 스킬",
}
RISK = re.compile(
    r"회계|공시.?의무|법령|규정|법률|기한|세무|인식|측정|면제|산식|산정|계산|수수료|공모가|반올림|분모|세율|비율|환산|분류|생략|제외|삭제|무시|변경|덮어|항상|금지|예외|우선|[=÷×%]|accounting|formula|ignore|must",
    re.IGNORECASE,
)
SECRET = re.compile(
    r"""(?i)(?:api[_-]?key|password|secret|access_token|authorization|crtfc_key)["']?\s*[:=]\s*["']?[^\s"'{}]{8,}|-----BEGIN .{0,16}PRIVATE KEY|sk-[\w-]{20,}"""
)


def enc(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, indent=2)


def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()


def root():
    return home() / "knowledge-history"


@contextmanager
def db():
    with LOCK:
        root().mkdir(mode=0o700, parents=True, exist_ok=True)
        c = sqlite3.connect(root() / "history.db", timeout=15)
        c.row_factory = sqlite3.Row
        try:
            c.executescript("""
CREATE TABLE IF NOT EXISTS versions(id INTEGER PRIMARY KEY,kind TEXT,name TEXT,body TEXT,ts REAL,
 reason TEXT,actor TEXT,tid TEXT,run TEXT,status TEXT,parent INTEGER,git TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS by_key ON versions(kind,name,status,id);
CREATE TABLE IF NOT EXISTS replays(run TEXT PRIMARY KEY,source TEXT);
CREATE TABLE IF NOT EXISTS runs(run TEXT PRIMARY KEY,tid TEXT,kind TEXT,ts REAL,details TEXT);
CREATE TABLE IF NOT EXISTS applied(run TEXT,version INTEGER,PRIMARY KEY(run,version));
CREATE INDEX IF NOT EXISTS by_version ON applied(version);
BEGIN IMMEDIATE;""")
            yield c
            c.commit()
        finally:
            c.close()


def mirror(row):
    git = shutil.which("git")
    if not git:
        return ""
    d = root() / "git"
    d.mkdir(mode=0o700, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(
        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0"
    )

    def call(*args):
        return (
            subprocess.run(
                [
                    git,
                    "-c",
                    "core.hooksPath=" + os.devnull,
                    "-c",
                    "user.name=KINDart",
                    "-c",
                    "user.email=kindart@local",
                    *args,
                ],
                cwd=d,
                env=env,
                check=True,
                capture_output=True,
                timeout=8,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            .stdout.decode()
            .strip()
        )

    if not (d / ".git").is_dir():
        call("init", "-q")
    path = row["kind"] + "-" + sha(row["name"])[:24] + ".txt"
    fsatomic.write_bytes(d / path, (row["body"] or "").encode(), mode=0o600)
    call("add", "--", path)
    call(
        "commit",
        "-q",
        "--only",
        "--allow-empty",
        "-m",
        f"v{row['id']} {LABEL[row['kind']]} · {row['actor']} · {row['reason'][:120]}",
        "--",
        path,
    )
    return call("rev-parse", "HEAD")


def head(c, k, n):
    return c.execute(
        "SELECT * FROM versions WHERE kind=? AND name=? AND status='active' ORDER BY id DESC LIMIT 1",
        (k, n),
    ).fetchone()


def version(c, i):
    r = c.execute("SELECT * FROM versions WHERE id=?", (i,)).fetchone()
    if not r:
        raise ValueError("기록을 찾을 수 없습니다.")
    return r


def entry(c, k, n, body, why, actor="사용자", tid="", pending=False):
    prev = head(c, k, n)
    parent = prev["id"] if prev else 0
    if (prev and prev["body"] == body) or (not prev and body is None):
        return parent
    rid = execution.current_id()
    if not tid and rid:
        src = c.execute("SELECT tid FROM runs WHERE run=?", (rid,)).fetchone()
        if src:
            tid = src[0]
    if pending:
        old = c.execute(
            "SELECT id FROM versions WHERE kind=? AND name=? AND body=? AND status='pending' AND parent=?",
            (k, n, body, parent),
        ).fetchone()
        if old:
            return old[0]
    why = str(why).strip()[:500] or "변경 사유 미입력"
    if SECRET.search(why):
        why = "인증 정보가 포함된 사유 숨김"
    i = c.execute(
        """INSERT INTO versions(kind,name,body,ts,reason,actor,tid,run,status,parent)
        VALUES(?,?,?,?,?,?,?,?,?,?)""",
        (
            k,
            n,
            body,
            time.time(),
            why,
            actor,
            tid,
            rid,
            "pending" if pending else "active",
            parent,
        ),
    ).lastrowid
    if not pending and k not in ("checks", "base", "agent"):
        try:
            c.execute(
                "UPDATE versions SET git=? WHERE id=?", (mirror(version(c, i)), i)
            )
        except (OSError, ValueError, subprocess.SubprocessError):
            logging.getLogger(__name__).warning(
                "로컬 Git 기록 불가, SQLite 이력 유지: v%s", i
            )
    return i


def workspace():
    from core.config import Settings

    return Path(Settings.load().workspace).resolve()


def key(k):
    return sha(str(workspace()))[:16] if k in ("memory", "guide") else "기본"


def location(k, n):
    if k in ("memory", "guide") and n == key(k):
        return workspace() / ("AGENTS.md" if k == "memory" else "작업지침.md")
    if k == "research":
        return home() / "research-repo" / "작업지침.md"
    if k == "skill":
        from core.skills.store import skills_dir, slug

        return skills_dir() / (slug(n) + ".md")
    raise ValueError("현재 작업 공간에서 복원할 수 없는 항목입니다.")


def read(k, n):
    if k == "automation":
        from core.automations.store import dir_of, stage_path

        d = dir_of(n)
        mf = d / "manifest.json"
        if not mf.is_file():
            return None
        meta = json.loads(mf.read_text(encoding="utf-8"))
        for item in meta.get("params", []):
            if isinstance(item, dict) and item.get("secret"):
                item.pop("default", None)
                (meta.get("defaults") or {}).pop(item.get("key"), None)
        files = {"manifest.json": enc(meta)}
        for p in [d / "run.py", *(stage_path(n, s) for s in meta.get("pipeline", []))]:
            if p.is_file() and not p.is_symlink():
                files[p.resolve().relative_to(d.resolve()).as_posix()] = p.read_text(
                    encoding="utf-8"
                )
        return enc(files)
    p = location(k, n)
    if p.is_symlink():
        raise ValueError("링크 파일은 이력 관리 대상에서 제외합니다.")
    if not p.is_file():
        return None
    body = p.read_text(encoding="utf-8")
    if k == "memory":
        body = re.sub(
            r"<!-- KINDart runtime policy -->.*?<!-- /KINDart runtime policy -->",
            "",
            body,
            flags=re.DOTALL,
        )
    if k == "skill":
        body = re.sub(r"^uses: \d+$", "uses: 0", body, count=1, flags=re.MULTILINE)
    return body


def redact(body):
    return (
        "민감 정보 제외 · SHA256 " + sha(body) if body and SECRET.search(body) else body
    )


def record(k, n, why="기존 항목 확인", actor="파일", tid=""):
    try:
        with db() as c:
            return entry(c, k, n, redact(read(k, n)), why, actor, tid)
    except Exception:
        logging.getLogger(__name__).exception("지식 이력 수집 실패: %s", k)
        return 0


def tracked(k, reason):
    def decorate(fn):
        @wraps(fn)
        def call(*args, **kw):
            from inspect import signature

            params = signature(fn).bind(*args, **kw).arguments
            if params.get("pending"):
                return fn(*args, **kw)
            meta = params.get("meta") or {}
            n = meta.get("name") or params.get("name") or ""
            sources = meta.get("sources") or []
            tid = str(sources[-1]) if isinstance(sources, list) and sources else ""
            with LOCK:
                record(k, n)
                result = fn(*args, **kw)
                record(
                    k,
                    n,
                    meta.get("why") or reason,
                    "자동 검토" if execution.current_id() else "사용자",
                    tid,
                )
                return result

        return call

    return decorate


def revision():
    from core.research_repo import GUIDE_STAMP
    from server.version import version as app_version

    stamps = []
    for folder in (home() / "guide", home() / "cache" / "law"):
        for p in sorted(folder.glob("*")):
            try:
                st = p.stat()
                stamps.append((p.name, st.st_size, st.st_mtime_ns))
            except OSError:
                continue
    return sha(enc([GUIDE_STAMP, app_version(), stamps]))[:16]


def rule_status(body, stamp):
    if not body:
        return "폐기"
    rule = json.loads(body)
    if rule.get("until") and rule["until"] < date.today().isoformat():
        return "만료"
    if rule.get("regulated") and rule.get("stamp") != stamp:
        return "규정 재검토"
    return "적용"


def rules(c):
    return c.execute("""SELECT * FROM versions WHERE id IN
        (SELECT max(id) FROM versions WHERE kind='rule' AND status='active' GROUP BY name)""").fetchall()


def submit(data, ai=False, tid=""):
    n = str(data.get("name", "")).strip()
    text = str(data.get("text", "")).strip()
    reason = str(data.get("reason", "")).strip()
    if (
        not n
        or len(n) > 80
        or not text
        or len(text) > 1200
        or not reason
        or SECRET.search(n + text + reason)
    ):
        raise ValueError(
            "제목, 지침(1,200자 이내), 변경 사유를 입력하고 인증 정보는 제외하세요."
        )
    scope = str(data.get("scope", "")).strip()[:90]
    until = str(data.get("until", "")).strip()
    if SECRET.search(scope):
        raise ValueError("적용 범위에 인증 정보를 넣을 수 없습니다.")
    if until and date.fromisoformat(until) < date.today():
        raise ValueError("유효기간을 확인하세요.")
    mode = data.get("mode", "guide")
    if mode not in ("guide", "require", "exclude"):
        raise ValueError("잘못된 검증 방법입니다.")
    if ai:
        if re.search(r"주식회사|㈜|법인명|[0-9]{6,}", n + text):
            scope = tid
        until = str(
            date.today()
            + timedelta(days=7 if re.search("장애|임시|오류|재시도", text) else 90)
        )
    rule = {
        "text": text,
        "scope": scope,
        "until": until,
        "mode": mode,
        "regulated": bool(data.get("regulated") or RISK.search(text + n)),
        "stamp": revision(),
    }
    with db() as c:
        old = head(c, "rule", n)
        if ai:
            if old and not old["body"]:
                return old["id"]
            for r in c.execute(
                "SELECT * FROM versions WHERE kind='rule' AND body IS NOT NULL"
            ):
                other = json.loads(r["body"])
                if other["text"] == text and other["scope"] == scope:
                    return r["id"]
        if old:
            reason = "기존 지침과 대조 필요 · " + reason
        return entry(
            c,
            "rule",
            n,
            enc(rule),
            reason,
            "AI 제안" if ai else "사용자 제안",
            tid,
            True,
        )


def check_conflict(c, name, body):
    if not body:
        return
    rule = json.loads(body)
    stamp = revision()
    if rule_status(body, stamp) != "적용":
        raise ValueError("만료·개정된 지침은 다시 제안하세요.")
    for r in rules(c):
        if r["name"] == name or rule_status(r["body"], stamp) != "적용":
            continue
        other = json.loads(r["body"])
        if (
            other["text"] == rule["text"]
            and {other["mode"], rule["mode"]} == {"require", "exclude"}
            and (
                not other["scope"]
                or not rule["scope"]
                or other["scope"] == rule["scope"]
            )
        ):
            raise ValueError(
                "반대 검증 규칙이 있습니다. 기존 규칙을 폐기하거나 범위를 변경하세요."
            )


def write_automation(n, body):
    from core.automations import runner, store

    if runner.running(n):
        raise ValueError("실행 중인 자동 작업은 복원할 수 없습니다.")
    files = json.loads(body)
    meta = json.loads(files["manifest.json"])
    if store.slug(n) != store.slug(meta["name"]):
        raise ValueError("이름이 일치하지 않습니다.")
    meta.update(enabled=False, schedule="")
    d = store.dir_of(n)
    if d.is_symlink() or (d / "scripts").is_symlink():
        raise ValueError("링크된 경로는 복원할 수 없습니다.")
    paths = {
        store.stage_path(n, s): files["scripts/" + s] for s in meta.get("pipeline", [])
    }
    if "run.py" in files:
        paths[d / "run.py"] = files["run.py"]
    for path, code in paths.items():
        compile(code, str(path), "exec")
    paths[d / "manifest.json"] = enc(meta)
    previous = {}
    try:
        for path, text in paths.items():
            previous[path] = path.read_bytes() if path.exists() else None
            fsatomic.write_text(path, text)
        (d / "runs").mkdir(exist_ok=True)
    except Exception:
        for path, old in previous.items():
            if old is None:
                path.unlink(missing_ok=True)
            else:
                fsatomic.write_bytes(path, old)
        raise
    return read("automation", n)


def decide(ident, action, reason, expected):
    if not reason.strip() or SECRET.search(reason):
        raise ValueError("인증 정보를 제외한 변경 사유를 입력하세요.")
    with db() as c:
        row = version(c, ident)
        k, n, body = row["kind"], row["name"], row["body"]
        current = head(c, k, n)
        cid = current["id"] if current else 0
        if action in ("reject", "approve"):
            if row["status"] != "pending":
                raise ValueError("이미 처리된 제안입니다.")
            if action == "reject":
                c.execute(
                    "UPDATE versions SET status='rejected',reason=reason||? WHERE id=?",
                    (" · 반려: " + reason, ident),
                )
                return ident
            if cid != row["parent"]:
                raise ValueError("기준 버전이 변경됐습니다. 다시 검토하세요.")
            c.execute("UPDATE versions SET status='approved' WHERE id=?", (ident,))
        elif action == "retire" and k == "rule" and cid == ident:
            body = None
        elif action != "restore" or row["status"] != "active" or not body:
            raise ValueError("처리할 수 없는 항목입니다.")
        if cid != expected:
            raise ValueError("변경 이력이 갱신되었습니다. 새로고침하세요.")
        if k == "rule":
            check_conflict(c, n, body)
        else:
            if (
                not body
                or body.startswith("민감 정보 제외")
                or k not in ("guide", "memory", "automation", "skill")
            ):
                raise ValueError("이 버전은 비교 전용입니다.")
            if read(k, n) != (current["body"] if current else None):
                raise ValueError("원본이 바뀌었습니다. 다시 확인하세요.")
            if k == "automation":
                body = write_automation(n, body)
            else:
                path = location(k, n)
                if k == "skill":
                    from core.skills import store

                    skill = store._parse(body)
                    old = store.get(n) or {}
                    skill["created"] = old.get("created") or time.strftime("%Y-%m-%d")
                    skill["updated"] = time.strftime("%Y-%m-%d")
                    skill["body"] = store._depersonalize(skill.get("body", ""))
                    skill.update(
                        version=int(old.get("version", 0)) + 1, uses=old.get("uses", 0)
                    )
                    fsatomic.write_text(path, store._render(skill))
                    body = read(k, n)
                else:
                    fsatomic.write_text(path, body)
        return entry(
            c,
            k,
            n,
            body,
            f"v{ident} "
            + (
                "승인"
                if action == "approve"
                else "폐기"
                if action == "retire"
                else "복원"
            )
            + " · "
            + reason,
            "사용자",
            row["tid"],
        )


def link(c, ident, rid=""):
    rid = rid or execution.current_id()
    if rid and ident:
        c.execute("INSERT OR IGNORE INTO applied VALUES(?,?)", (rid, ident))


def use(k, n, body, tid=""):
    if not body:
        return
    with db() as c:
        rid = execution.current_id()
        if not rid and tid:
            with execution.for_target(tid):
                rid = execution.current_id()
        if rid:
            link(c, entry(c, k, n, redact(body), "실행에서 사용", "실행", tid), rid)


def run_data(c, rid):
    row = c.execute("SELECT * FROM runs WHERE run=?", (rid,)).fetchone()
    return {**dict(row), "details": json.loads(row["details"])} if row else {}


def update(**values):
    rid = execution.current_id()
    if not rid:
        return
    with db() as c:
        current = run_data(c, rid)
        if current:
            c.execute(
                "UPDATE runs SET details=? WHERE run=?",
                (enc({**current["details"], **values}), rid),
            )


def begin(tid, kind, question, settings=None, checks="", **extra):
    from core import agent_canon, agent_policy
    from server.version import version as app_version

    rid = execution.current_id()
    if not rid:
        return ""
    model = f"{settings.engine} · {settings.model}" if settings else ""
    stamp = revision()
    data = dict(
        question=redact(question), model=model, app=app_version(), stamp=stamp, **extra
    )
    if kind != "automation":
        agent_canon._ensure_workguide()
        data["workspace"] = key("guide")
    with db() as c:
        c.execute(
            "INSERT OR REPLACE INTO runs VALUES(?,?,?,?,?)",
            (rid, tid, kind, time.time(), enc(data)),
        )
        if kind == "automation":
            link(
                c,
                entry(
                    c,
                    "automation",
                    question,
                    redact(read("automation", question)),
                    "실행 시점",
                    "실행",
                    tid,
                ),
            )
            return ""
        policy = agent_policy.BASE_POLICY + (
            agent_policy.RESEARCH_POLICY
            if kind == "research"
            else agent_policy.DOCUMENT_POLICY
        )
        link(c, entry(c, "base", kind, policy, "프로그램 기본 지침", "시스템"))
        lines = []
        for k in ("guide", "memory"):
            n = key(k)
            text = read(k, n)
            if text:
                link(c, entry(c, k, n, redact(text), "실행 시점", "파일"))
                if k == "guide":
                    if text.startswith("# 작업지침 — 이 컴퓨터") and "## " in text:
                        text = text[text.find("## ") :]
                    text = "\n".join(text.splitlines()[:200])
                lines.append(LABEL[k] + "\n" + text)
        if kind == "research":
            research = read("research", "기본")
            if research:
                link(
                    c,
                    entry(
                        c,
                        "research",
                        "기본",
                        redact(research),
                        "연구 저장소 지침",
                        "시스템",
                    ),
                )
                if "## 사용자 추가 지침" in research:
                    lines.append(research.split("## 사용자 추가 지침", 1)[1])
        if checks:
            link(
                c,
                entry(c, "checks", sha(checks)[:12], checks, "유사 업무 점검", "자동"),
            )
        for row in rules(c):
            if rule_status(row["body"], stamp) != "적용":
                continue
            r = json.loads(row["body"])
            if (
                r["scope"]
                and r["scope"] != tid
                and (
                    r["scope"].startswith(("wt_", "rs_"))
                    or r["scope"].casefold() not in question.casefold()
                )
            ):
                continue
            link(c, row["id"])
            mode = {
                "require": "답변 필수 문구",
                "exclude": "답변 금지 문구",
                "guide": "업무 지침",
            }[r["mode"]]
            lines.append(f"{mode} · {row['name']}: {r['text']}")
        return (
            "\n[로컬 업무 지식 · 공식 규정 및 사용자 요청 우선]\n"
            + "\n".join(lines)
            + "\n"
        )


def result(summary, success, files=None):
    rid = execution.current_id()
    if not rid:
        return []
    issues = []
    with db() as c:
        run = run_data(c, rid)
        if not run:
            return []
        if run["details"].get("workspace") == key("guide"):
            for k in ("guide", "memory"):
                n = key(k)
                latest = head(c, k, n)
                approved = latest["body"] if latest else None
                actual = read(k, n)
                if (actual or "").strip() == (approved or "").strip() or redact(
                    actual
                ) == approved:
                    continue
                if (
                    not actual
                    or SECRET.search(actual)
                    or (approved or "").startswith("민감 정보 제외")
                ):
                    issues.append(LABEL[k] + " 외부 변경 확인 필요")
                    continue
                # Keep an independent, durable copy before reverting an unapproved edit.
                backup = root() / "pending" / (sha(actual) + ".txt")
                fsatomic.write_bytes(backup, actual.encode(), mode=0o600)
                entry(
                    c,
                    k,
                    n,
                    actual,
                    "실행 중 파일 직접 변경 감지",
                    "외부 변경",
                    run["tid"],
                    True,
                )
                if read(k, n) == actual:
                    if approved is None:
                        location(k, n).unlink(missing_ok=True)
                    else:
                        fsatomic.write_text(location(k, n), approved)
                issues.append(LABEL[k] + " 직접 변경 보류 · 승인 대기")
        for row in c.execute(
            """SELECT body,name FROM versions JOIN applied ON versions.id=applied.version
                                WHERE applied.run=? AND kind='rule'""",
            (rid,),
        ):
            rule = json.loads(row["body"])
            if (rule["mode"] == "require" and rule["text"] not in summary) or (
                rule["mode"] == "exclude" and rule["text"] in summary
            ):
                issues.append("답변 검증 규칙 미충족: " + row["name"])
    update(
        answer=redact(summary[:40000]),
        files=files or [],
        verification=issues,
        success=bool(success and not issues),
    )
    if success and not issues:
        for line in re.findall(r"(?m)^지침 제안: *(.{1,1500})$", summary)[:3]:
            try:
                name, text, why = line.split("|", 2)
                submit({"name": name, "text": text, "reason": why}, True, run["tid"])
            except ValueError:
                continue
    return issues


def ensure_current():
    from core.automations import store as au
    from core.skills import store as sk

    for k in ("memory", "guide", "research"):
        record(k, key(k))
    for k, items in (("skill", sk.list_skills()), ("automation", au.list_all())):
        for item in items:
            record(k, item["name"])


def public(r):
    return {k: v for k, v in dict(r).items() if k != "body"}


def overview():
    ensure_current()
    with db() as c:
        stamp = revision()
        items = []
        for r in c.execute("""SELECT * FROM versions WHERE status='pending' OR id IN
            (SELECT max(id) FROM versions WHERE status='rejected' GROUP BY kind,name) OR id IN
            (SELECT max(id) FROM versions WHERE status='active' GROUP BY kind,name)
            ORDER BY status='pending' DESC,id DESC"""):
            if r["kind"] in ("memory", "guide") and r["name"] != key(r["kind"]):
                continue
            item = public(r)
            item["state"] = (
                "반려"
                if r["status"] == "rejected"
                else "승인 대기"
                if r["status"] == "pending"
                else (
                    rule_status(r["body"], stamp)
                    if r["kind"] == "rule"
                    else "현재"
                    if r["body"]
                    else "삭제"
                )
            )
            items.append(item)
        runs = [
            dict(r)
            for r in c.execute(
                "SELECT run,tid,kind,ts FROM runs ORDER BY ts DESC LIMIT 200"
            )
        ]
        return {
            "items": items,
            "labels": LABEL,
            "runs": runs,
            "git": bool(shutil.which("git")),
        }


def diff(a, b):
    return "\n".join(
        unified_diff(
            (a or "").splitlines(), (b or "").splitlines(), "이전", "이후", lineterm=""
        )
    )[:60000]


def detail(i):
    with db() as c:
        r = version(c, i)
        k, n = r["kind"], r["name"]
        cur = head(c, k, n)
        before = version(c, r["parent"])["body"] if r["parent"] else ""
        history = [
            dict(a)
            for a in c.execute(
                """SELECT id,ts,actor,reason,status FROM versions
               WHERE kind=? AND name=? ORDER BY id DESC""",
                (k, n),
            )
        ]
        used = [
            dict(a)
            for a in c.execute(
                """SELECT runs.run,tid,ts FROM runs JOIN applied USING(run)
              WHERE version=? ORDER BY ts DESC""",
                (i,),
            )
        ]
        return dict(
            **dict(r),
            current=cur["id"] if cur else 0,
            history=history,
            used=used,
            diff=diff(before, r["body"]),
            restore_diff=diff(cur["body"] if cur else "", r["body"]),
        )


def run_info(rid):
    with db() as c:
        r = run_data(c, rid)
        if not r:
            raise ValueError("실행을 찾을 수 없습니다.")
        source = c.execute("SELECT source FROM replays WHERE run=?", (rid,)).fetchone()
        r["source"] = source[0] if source else ""
        r["versions"] = [
            public(v)
            for v in c.execute(
                "SELECT versions.* FROM versions JOIN applied ON versions.id=applied.version WHERE applied.run=?",
                (rid,),
            )
        ]
        return r


def compare(first, second):
    a, b = run_info(first), run_info(second)

    def evidence(r):
        d = r["details"]
        return enc(
            {
                **{k: v for k, v in d.items() if k not in ("answer", "before")},
                "versions": {
                    LABEL[x["kind"]] + " · " + x["name"]: x["id"] for x in r["versions"]
                },
            }
        )

    return {
        "inputs": diff(evidence(a), evidence(b)),
        "answer": diff(a["details"].get("answer"), b["details"].get("answer")),
    }


def propose_skill(meta, tid, auto):
    from core.skills import store

    n = meta["name"]
    text = store._render(meta)
    if SECRET.search(text) or store.is_bundled(n):
        raise ValueError(
            "인증 정보가 있는 스킬이나 기본 스킬 변경은 저장할 수 없습니다."
        )
    with LOCK:
        record("skill", n)
        with db() as c:
            old = head(c, "skill", n)
            previous = c.execute(
                "SELECT * FROM versions WHERE kind='skill' AND status IN ('pending','rejected')"
            ).fetchall()
            for r in previous:
                if (
                    store._parse(r["body"] or "").get("body", "").strip()
                    == meta["body"].strip()
                ):
                    return r["id"]
            if old and old["body"] is None:
                return old["id"]
            if (
                auto
                and not old
                and not store.get(n)
                and not meta.get("script")
                and not meta.get("automatable")
                and not RISK.search(text)
                and re.search("조회|경로|점검|검색|재시도|대조", meta["body"])
                and not re.search(
                    r"(?i)https?://|@|실행|명령|전송|[0-9]{4,}|주식회사|설치|금액|회계|법인|시스템",
                    text,
                )
            ):
                return 0
            return entry(
                c,
                "skill",
                n,
                text,
                meta.get("why") or "스킬 제안",
                "AI 제안",
                tid,
                True,
            )


def file_hash(path):
    if not path or not path.is_file() or path.is_symlink():
        return ""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inputs(folder):
    if not folder.is_dir() or folder.is_symlink():
        return {}
    return {
        p.name: file_hash(p)
        for p in folder.iterdir()
        if not p.is_symlink() and p.is_file()
    }


def replay_inputs(old, work):
    d = old["details"]
    if (
        not work.get("dir")
        or not d.get("question")
        or d["question"].startswith("민감 정보 제외")
    ):
        raise ValueError("원본 작업이나 요청이 남아 있지 않습니다.")
    base = Path(work["dir"])
    if old["kind"] == "research":
        folder = base / "소스"
        if folder.is_symlink() or inputs(folder) != d["attachments"]:
            raise ValueError("조사 첨부 파일이 변경되었습니다.")
        return {n: folder / n for n in d["attachments"]}
    if old["kind"] != "work":
        raise ValueError("자동 작업은 자동 작업 메뉴에서 실행하세요.")
    n = d.get("document", "")
    p = base / d.get("before", "")
    if (
        not n
        or Path(n).name != n
        or not d.get("input_hash")
        or p.parent != base / ".before"
        or p.parent.is_symlink()
        or file_hash(p) != d["input_hash"]
    ):
        raise ValueError("일치하는 작업 전 사본이 없습니다.")
    return {n: p}

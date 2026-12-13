from __future__ import annotations

import re
from pathlib import Path

MIN_NAME = 3

MAX_HITS = 40


_A_RULES = [
    ("키",   re.compile(r"\b[A-Za-z0-9_\-]{32,}\b"),                 "<키>"),
    ("키",   re.compile(r"\b(sk-[A-Za-z0-9\-_]{16,}|AIza[A-Za-z0-9\-_]{20,}"
                        r"|up_[A-Za-z0-9]{16,})\b"),                 "<키>"),
    ("경로", re.compile(r"/(?:Users|home)/[^/\s\"']+"),               "<홈>"),
    ("경로", re.compile(r"[A-Za-z]:\\\\Users\\\\[^\\\\\s\"']+"),      "<홈>"),
    ("이메일", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b"),            "<이메일>"),
    ("전화", re.compile(r"\b01[016-9][-. ]?\d{3,4}[-. ]?\d{4}\b"),    "<전화>"),
]


def redact(text: str) -> tuple[str, list[dict]]:
    out = str(text or "")
    done: list[dict] = []
    for kind, rx, repl in _A_RULES:
        for m in rx.finditer(out):
            done.append({"kind": kind, "text": m.group(0)[:60]})
        out = rx.sub(repl, out)
    return out, done[:MAX_HITS]


_B_PATTERNS = [
    ("고유번호",   re.compile(r"(?<!\d)\d{8}(?!\d)")),
    ("접수번호",   re.compile(r"(?<!\d)\d{14}(?!\d)")),
    ("사업자번호", re.compile(r"(?<!\d)\d{3}-\d{2}-\d{5}(?!\d)")),
    ("종목코드",   re.compile(r"(?<![A-Za-z0-9])[0-9]{5}[0-9A-Z](?![A-Za-z0-9])")),
    ("사설 IP",   re.compile(r"\b(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))"
                             r"\.\d{1,3}\.\d{1,3}\b")),
]


def _company_names() -> tuple[set[str], set[str]]:
    mine: set[str] = set()
    try:
        from core.runtime import home
        import yaml
        p = home() / "company.yaml"
        if p.is_file():
            c = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            for k in ("name", "short_name", "eng_name"):
                v = str(c.get(k) or "").strip()
                if v:
                    mine.add(v)
    except Exception:
        pass
    listed: set[str] = set()
    try:
        from core.dart import listed as _ls
        for c in _ls.load():
            n = str(c.get("name") or "").strip()
            if len(n) >= MIN_NAME:
                listed.add(n)
    except Exception:
        pass
    return mine, listed


def findings(text: str) -> list[dict]:
    s = str(text or "")
    lines = s.split("\n")
    hits: list[dict] = []
    seen: set[tuple] = set()

    def add(kind, value, pos):
        key = (kind, value)
        if key in seen:
            return
        seen.add(key)
        ln = s.count("\n", 0, pos) + 1
        ctx = lines[ln - 1] if ln - 1 < len(lines) else ""
        hits.append({"kind": kind, "text": value[:60], "line": ln,
                     "context": " ".join(ctx.split())[:90]})

    for kind, rx in _B_PATTERNS:
        for m in rx.finditer(s):
            add(kind, m.group(0), m.start())

    mine, listed = _company_names()
    for n in sorted(mine, key=len, reverse=True):
        i = s.find(n)
        if i >= 0:
            add("우리 회사", n, i)
    for n in sorted(listed, key=len, reverse=True):
        if len(hits) >= MAX_HITS:
            break
        i = s.find(n)
        if i >= 0:
            add("상장사", n, i)
    return hits[:MAX_HITS]


def mask(text: str, hits: list[dict]) -> str:
    out = str(text or "")
    label = {"우리 회사": "<회사>", "상장사": "<회사>", "고유번호": "<고유번호>",
             "종목코드": "<종목코드>", "접수번호": "<접수번호>",
             "사업자번호": "<사업자번호>", "사설 IP": "<주소>"}
    for h in sorted(hits, key=lambda x: len(x.get("text") or ""), reverse=True):
        t = h.get("text") or ""
        if t:
            out = out.replace(t, label.get(h.get("kind"), "<가림>"))
    return out


def inspect(text: str) -> dict:
    red, auto = redact(text)
    warn = findings(red)
    return {"redacted": red, "auto": auto, "warn": warn,
            "masked": mask(red, warn) if warn else red}

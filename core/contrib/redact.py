from __future__ import annotations

import json
import os
import re
from collections import Counter
from pathlib import Path

CATS = {
    "key": "키·토큰",
    "user": "사용자·PC 이름",
    "contact": "이메일·전화",
    "idno": "주민·법인·사업자 번호",
    "card": "카드·계좌 번호",
    "company": "회사 이름",
    "address": "주소",
    "word": "직접 넣은 낱말",
}
ALWAYS = ("key", "user", "contact", "idno", "card")
OPTIONAL = ("company", "address", "word")

GENERIC = {"user", "users", "admin", "administrator", "owner", "public", "default", "guest", "home", "test",
           "root", "pc", "desktop", "kindart", "runner", "ubuntu", "docker", "system", "local", "localhost",
           "사용자", "관리자"}

_SEP = r"(?:\\+|/+)"
_NAME = r"(?:\\+u[0-9a-fA-F]{4}|[^\\/\s\"'<>|:*?])+"
_EDGE_L = r"(?<![0-9A-Za-z_-])"
_EDGE_R = r"(?![0-9A-Za-z_-])"
_REGION = ("서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|전북|전남|경북|경남|제주|충청|전라|경상")


def _luhn(m: re.Match):
    digits = [int(c) for c in m.group(0) if c.isdigit()]
    total = 0
    for i, x in enumerate(reversed(digits)):
        if i % 2:
            x = x * 2 - (9 if x > 4 else 0)
        total += x
    return "<카드>" if total % 10 == 0 and digits[0] in (3, 4, 5, 6, 9) else None


_RULES: list[tuple[str, re.Pattern, object]] = [
    ("key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S), "<키>"),
    ("key", re.compile(r"\b(sk-[A-Za-z0-9\-_]{16,}|AIza[A-Za-z0-9\-_]{20,}|up_[A-Za-z0-9]{16,}"
                       r"|gh[pousr]_[A-Za-z0-9]{20,}|xox[abprs]-[A-Za-z0-9\-]{10,})"), "<키>"),
    ("key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), "<키>"),
    ("key", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}"), "<키>"),
    ("key", re.compile(r"(?<![0-9a-fA-F])[0-9a-f]{40}(?![0-9a-fA-F])"), "<키>"),
    ("key", re.compile(r"(crtfc_key=)[^&\s\"'\\]+"), r"\1<키>"),
    ("key", re.compile(r"(?i)([?&](?:OC|serviceKey|service_key|api[_-]?key|apikey|access_token|refresh_token|token"
                       r"|client_secret|secret|password|passwd|pwd|auth[_-]?key|signature)=)(?!<키>)[^&\s\"'\\<]{4,}"),
     r"\1<키>"),
    ("key", re.compile(r"(?i)(\\*\"(?:password|passwd|client_secret|api[_-]?key|apikey|access_token|refresh_token"
                       r"|authorization)\\*\"\s*:\s*\\*\")(?!<키>)[^\"\\]{4,}"), r"\1<키>"),
    ("key", re.compile(r"(?i)\b(Bearer\s+)[A-Za-z0-9._\-+/=]{16,}"), r"\1<키>"),
    ("user", re.compile(r"(?:(?<![\w.:-])|(?<=/[A-Za-z]))/(Users|home)/(?!<사용자>)[^/\s\"'\\<>:|]+"), r"/\1/<사용자>"),
    ("user", re.compile(r"([A-Za-z]?:" + _SEP + r"Users" + _SEP + r")(?!<사용자>)" + _NAME), r"\1<사용자>"),
    ("user", re.compile(r"((?<![0-9A-Za-z_/\\.-])Users" + _SEP + r")(?!<사용자>)" + _NAME + r"(?=[\\/\"])"),
     r"\1<사용자>"),
    ("user", re.compile(r"(?i)((?:%5C|%2F)+Users(?:%5C|%2F)+)(?!<)[^%\s\"'\\/&]+"), r"\1<사용자>"),
    ("user", re.compile(r"(?<![0-9A-Za-z])([A-Za-z]--Users-|-Users-|-home-)(?!<)[^-\s\"'\\/]+"), r"\1<사용자>"),
    ("user", re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b"), "<PC>"),
    ("contact", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b"), "<이메일>"),
    ("contact", re.compile(_EDGE_L + r"01[016-9][-. ]?\d{3,4}[-. ]?\d{4}" + _EDGE_R), "<전화>"),
    ("contact", re.compile(r"(?<![0-9A-Za-z_.-])0(?:2|[3-6]\d|70|50\d)[-.)]\s?\d{3,4}[-.]\d{4}" + _EDGE_R), "<전화>"),
    ("idno", re.compile(_EDGE_L + r"\d{6}\s?-\s?(?:\d{7}|[1-8]\*{6})" + _EDGE_R), "<번호>"),
    ("idno", re.compile(_EDGE_L + r"\d{3}-\d{2}-\d{5}" + _EDGE_R), "<번호>"),
    ("idno", re.compile(_EDGE_L + r"\d{2}-\d{2}-\d{6}-\d{2}" + _EDGE_R), "<번호>"),
    ("card", re.compile(_EDGE_L + r"\d{4}[- ]\d{4}[- ]\d{4}[- ]\d{4}" + _EDGE_R), _luhn),
    ("card", re.compile(r"((?:계좌|[Aa]ccount)[^\n\d]{0,12})\d{2,6}-\d{2,6}-\d{2,8}(?:-\d{1,4})?" + _EDGE_R),
     r"\1<계좌>"),
]

_ADDRESS = ("address", re.compile(r"((?:주소|소재지|거주지)[^\n\d가-힣]{0,8})(?:" + _REGION + r")[^\n\"\\|<]{3,59}[^\s\"\\|<]"),
            r"\1<주소>")


def _literal(values, edge: bool = True, flags: int = re.I) -> re.Pattern | None:
    alts = []
    for v in sorted({str(v) for v in values if v}, key=len, reverse=True):
        forms = {v}
        if not v.isascii():
            forms.add(json.dumps(v)[1:-1])
        for f in sorted(forms, key=len, reverse=True):
            e = re.escape(f)
            if edge and re.fullmatch(r"[A-Za-z0-9_.\-]+", f):
                e = r"(?<![A-Za-z0-9_])" + e + r"(?![A-Za-z0-9_])"
            alts.append(e)
    return re.compile("|".join(alts), flags) if alts else None


def _named(v) -> str:
    v = str(v or "").strip()
    return v if len(v) >= 3 and v.lower() not in GENERIC else ""


def machine_identity() -> dict:
    users, hosts, company = set(), set(), set()
    try:
        users.add(Path.home().name)
    except Exception:
        pass
    for k in ("USERNAME", "USER", "LOGNAME"):
        users.add(os.environ.get(k) or "")
    try:
        import getpass
        users.add(getpass.getuser())
    except Exception:
        pass
    try:
        import socket
        h = socket.gethostname() or ""
        hosts.update({h, h.split(".")[0]})
    except Exception:
        pass
    for k in ("COMPUTERNAME", "USERDOMAIN"):
        hosts.add(os.environ.get(k) or "")
    try:
        from core import settings_store as ss
        comp = (ss.load_company() if hasattr(ss, "load_company") else None) or {}
        if not comp:
            import yaml
            p = ss.home() / "company.yaml"
            comp = (yaml.safe_load(p.read_text(encoding="utf-8")) if p.is_file() else {}) or {}
        company.update(company_forms(comp.get("name"), comp.get("corp_code")))
    except Exception:
        pass
    return {"user": sorted(filter(None, map(_named, users))),
            "host": sorted(filter(None, map(_named, hosts))),
            "company": sorted(company)}


def company_forms(name, corp_code="") -> set:
    out = set()
    name = str(name or "").strip()
    if len(name) >= 2:
        out.add(name)
        core = re.sub(r"\(주\)|㈜|주식회사|\(유\)|유한회사|Co\.?,?\s*Ltd\.?|Inc\.?|Corp(?:oration)?\.?", "", name,
                      flags=re.I).strip(" ,.")
        if len(core) >= 2:
            out.add(core)
    code = "".join(c for c in str(corp_code or "") if c.isdigit())
    if len(code) == 8:
        out.add(code)
    return out


def secret_values() -> list[str]:
    try:
        from core import settings_store as ss
        sec = ss.load_secrets() or {}
    except Exception:
        return []
    vals = []
    for v in sec.values():
        if isinstance(v, (list, tuple)):
            vals += [str(x) for x in v]
        elif isinstance(v, dict):
            vals += [str(x) for x in v.values()]
        else:
            vals.append(str(v))
    return sorted({v.strip() for v in vals if v and len(v.strip()) >= 8}, key=len, reverse=True)


def clean_words(words) -> list[str]:
    if isinstance(words, str):
        words = re.split(r"[,\n]", words)
    out = []
    for w in words or []:
        w = str(w or "").strip()
        if len(w) >= 2 and w not in out:
            out.append(w[:80])
    return out[:50]


def plan(secrets: list[str] | None = None, options: dict | None = None,
         identity: dict | None = None) -> list[tuple[str, re.Pattern, object]]:
    options = options or {}
    ident = identity if identity is not None else machine_identity()
    rules: list[tuple[str, re.Pattern, object]] = []
    sec = _literal(secrets if secrets is not None else secret_values(), edge=False, flags=0)
    if sec:
        rules.append(("key", sec, "<키>"))
    rules += _RULES
    for cat, key, token in (("user", "user", "<사용자>"), ("user", "host", "<PC>")):
        rx = _literal(ident.get(key) or [])
        if rx:
            rules.append((cat, rx, token))
    if options.get("company", True):
        rx = _literal(ident.get("company") or [])
        if rx:
            rules.append(("company", rx, "<회사>"))
    if options.get("address", True):
        rules.append(_ADDRESS)
    rx = _literal(clean_words(options.get("words")))
    if rx:
        rules.append(("word", rx, "<가림>"))
    return rules


_DELTA = re.compile(r'"content_block_delta","index":(\d+),"delta":\{"type":"\w+","(partial_json|text|thinking)":"')
_STR = re.compile(r'(?:[^"\\]|\\.)*')


def fold(text: str) -> tuple[str, list[tuple[int, str]]]:
    if "content_block_delta" not in text:
        return text, []
    parts: list[str] = []
    glue: list[tuple[int, str]] = []
    at = 0
    prev = None
    for line in text.splitlines(keepends=True):
        m = _DELTA.search(line)
        if not m:
            if prev:
                parts.append(prev[1])
                at += len(prev[1])
                prev = None
            parts.append(line)
            at += len(line)
            continue
        end = _STR.match(line, m.end()).end()
        key = m.group(1) + m.group(2)
        if prev and prev[0] == key:
            glue.append((at, prev[1] + line[:m.end()]))
            frag = line[m.end():end]
        else:
            if prev:
                parts.append(prev[1])
                at += len(prev[1])
            frag = line[:end]
        parts.append(frag)
        at += len(frag)
        prev = (key, line[end:])
    if prev:
        parts.append(prev[1])
    return "".join(parts), glue


def unfold(text: str, bounds: list[int], glue: list[tuple[int, str]]) -> str:
    if not glue:
        return text
    out, pos = [], 0
    for b, (_, g) in zip(bounds, glue):
        out.append(text[pos:b])
        out.append(g)
        pos = b
    out.append(text[pos:])
    return "".join(out)


def _sub(rx: re.Pattern, repl, text: str, bounds: list[int], note) -> tuple[str, list[int]]:
    out: list[str] = []
    moved: list[int] = []
    pos = delta = bi = 0
    nb = len(bounds)
    for m in rx.finditer(text):
        r = repl(m) if callable(repl) else m.expand(repl)
        whole = m.group(0)
        if r is None or r == whole:
            continue
        s, e = m.span()
        k, lim = 0, min(len(whole), len(r))
        while k < lim and whole[k] == r[k]:
            k += 1
        full = r
        s, r = s + k, r[k:]
        while bi < nb and bounds[bi] <= s:
            moved.append(bounds[bi] + delta)
            bi += 1
        out.append(text[pos:s])
        out.append(r)
        after = s + delta + len(r)
        while bi < nb and bounds[bi] < e:
            moved.append(after)
            bi += 1
        delta += len(r) - (e - s)
        pos = e
        note(whole, full)
    if not out:
        return text, bounds
    while bi < nb:
        moved.append(bounds[bi] + delta)
        bi += 1
    out.append(text[pos:])
    return "".join(out), moved


def _peek(cat: str, whole: str, repl: str) -> str:
    if cat == "key":
        return ""
    m = re.search(r"<[^<>]{1,6}>", repl)
    head = repl[:m.start()] if m else ""
    v = whole[len(head):] if head and whole.startswith(head) else whole
    v = v.replace("\n", " ").strip()
    if cat in ("company", "word", "address"):
        return v[:40]
    if len(v) <= 4:
        return v[:1] + "*" * max(1, len(v) - 1)
    return v[:2] + "*" * min(6, len(v) - 3) + v[-1:]


def redact(text: str, secrets: list[str] | None = None, options: dict | None = None,
           identity: dict | None = None) -> tuple[str, dict]:
    body, glue = fold(str(text or ""))
    bounds = [p for p, _ in glue]
    counts: Counter = Counter()
    samples: dict[str, Counter] = {}
    for cat, rx, repl in plan(secrets, options, identity):
        bag = samples.setdefault(cat, Counter())

        def note(whole, r, cat=cat, bag=bag):
            counts[cat] += 1
            if len(bag) < 200:
                s = _peek(cat, whole, r)
                if s:
                    bag[s] += 1
        body, bounds = _sub(rx, repl, body, bounds, note)
    report = {c: {"count": counts[c], "samples": [s for s, _ in samples.get(c, Counter()).most_common(5)]}
              for c in CATS if counts[c]}
    return unfold(body, bounds, glue), report


def total(report: dict) -> int:
    return sum(int(v.get("count") or 0) for v in (report or {}).values())

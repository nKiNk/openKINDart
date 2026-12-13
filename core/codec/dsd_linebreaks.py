from __future__ import annotations

import difflib
import html
import re
import urllib.request

MAIN_URL = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo="
VIEW_URL = "https://dart.fss.or.kr/report/viewer.do"
CR = "&amp;cr;"

_NODE_RE = re.compile(r"var node1 = \{\};(.*?)cnt\+\+;", re.S)
_FIELD_RE = re.compile(r"node1\['(\w+)'\]\s*=\s*\"([^\"]*)\"")
_MARKUP_RE = re.compile(r"<(/?)([A-Za-z][\w-]*)[^>]*?(/?)>|<[^>]*>")
_SEG_RE = re.compile(r">([^<]+)<")
_TOKEN_RE = re.compile(r"&[#\w]+;|.", re.S)
_BR = "\x00"
LEAF = {"P", "TD", "TH", "TE", "TU"}
BLOCK = LEAF | {"TABLE", "TR", "TBODY", "THEAD", "TFOOT", "COLGROUP", "COL", "DIV", "LI", "UL", "OL",
                "TITLE", "BODY", "HTML", "HEAD", "PGBRK", "H1", "H2", "H3", "H4", "SECTION-1", "SECTION-2",
                "SECTION-3", "LIBRARY", "COVER", "DOCUMENT", "TABLE-GROUP", "IMAGE", "IMG"}
LOOKAHEAD = 40


def _get(url: str, timeout: int = 30) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
        m = re.search(r"charset=([\w-]+)", r.headers.get("Content-Type", ""), re.I)
    return raw.decode(m.group(1) if m else "utf-8", "replace")


def viewer_pages(rcpno: str, get=_get) -> list[str]:
    main = get(MAIN_URL + rcpno)
    pages = []
    for block in _NODE_RE.findall(main):
        f = dict(_FIELD_RE.findall(block))
        if not all(f.get(k) for k in ("dcmNo", "eleId", "offset", "length", "dtd")):
            continue
        pages.append(get(f"{VIEW_URL}?rcpNo={rcpno}&dcmNo={f['dcmNo']}&eleId={f['eleId']}"
                         f"&offset={f['offset']}&length={f['length']}&dtd={f['dtd']}"))
    return pages


def _key(s: str) -> str:
    return re.sub(r"\s+", "", html.unescape(s).replace("\xa0", " "))


def _blocks(markup: str):
    markup = re.sub(r"<(script|style)\b.*?</\1>", "", markup, flags=re.S | re.I)
    out, cur, name, pos, begin = [], None, "", 0, 0

    def flush(end):
        nonlocal cur
        if cur is not None:
            out.append((name, cur, begin, end))
        cur = None

    for m in _MARKUP_RE.finditer(markup):
        text = markup[pos:m.start()]
        pos = m.end()
        if cur is not None and text:
            cur.append(text)
        tag = (m.group(2) or "").upper()
        if tag == "BR":
            if cur is not None:
                cur.append(_BR)
            continue
        if tag not in BLOCK:
            if cur is not None:
                cur.append(None)
            continue
        flush(m.start())
        if tag in LEAF and not m.group(1):
            name, cur, begin = tag, [], m.end()
            if m.group(3):
                flush(m.end())
    flush(len(markup))
    return out


def _chunks(parts: list) -> list[str]:
    chunks, cur = [], ""
    for p in parts:
        if p is None:
            chunks.append(cur)
            cur = ""
        else:
            cur += p
    chunks.append(cur)
    return chunks


def viewer_breaks(page: str) -> list[tuple[str, list[int]]]:
    out = []
    for _, parts, _a, _b in _blocks(page):
        chunks = _chunks(parts)
        keyed = [("".join(_key(x) for x in c.split(_BR)), c) for c in chunks]
        if not any(k for k, _ in keyed):
            continue
        for i in range(len(keyed) - 1, -1, -1):
            k, c = keyed[i]
            tail = c.rstrip(" \t\r\n\xa0").replace("&nbsp;", "")
            if tail.rstrip().endswith(_BR):
                j = c.rindex(_BR)
                keyed[i] = (k, c[:j] + c[j + 1:])
                break
            if k or _BR in c:
                break
        res, lead = [], 0
        for k, c in keyed:
            if not k:
                lead += c.count(_BR)
                continue
            at, n = [0] * lead, 0
            lead = 0
            pieces = c.split(_BR)
            for p in pieces[:-1]:
                n += len(_key(p))
                at.append(n)
            res.append((k, at))
        if lead and res:
            k, at = res[-1]
            res[-1] = (k, at + [len(k)] * lead)
        out.extend(res)
    return out


def _insert(seg: str, at: list[int]) -> str:
    out, n, todo = [], 0, sorted(at)
    for m in _TOKEN_RE.finditer(seg):
        tok = m.group(0)
        counts = bool(_key(tok))
        while todo and todo[0] == n and counts:
            out.append(CR)
            todo.pop(0)
        out.append(tok)
        if counts:
            n += 1
    lead = len(seg) - len(seg.rstrip())
    tail = "".join(out)
    if todo:
        cut = len(tail) - lead
        tail = tail[:cut] + CR * len(todo) + tail[cut:]
    return tail


_TITLE_P_RE = re.compile(r"<P class='[^']*'[^>]*>.*?</P>", re.S)


def _lines(markup: str, browser: bool) -> list[tuple[str, str, int, int]]:
    if browser:
        markup = _TITLE_P_RE.sub("", markup)
    out = []
    for name, parts, a, b in _blocks(markup):
        raw = "".join(p for p in parts if p is not None)
        if not browser:
            raw = raw.replace(CR, _BR).replace("&cr;", _BR)
        pieces = [_key(x) for x in raw.split(_BR)]
        if not any(pieces):
            if name != "P":
                continue
            n = raw.count(_BR)
            if browser:
                n = n or (1 if ("&nbsp;" in raw or "\xa0" in raw) else 0)
            else:
                n += 1
            out.extend([("", name, a, b)] * n)
            continue
        if browser and len(pieces) > 1 and not pieces[-1]:
            pieces.pop()
        out.extend((x, name, a, b) for x in pieces)
    return out


def _ops(text: str, pages: list[str]):
    want = [ln[0] for page in pages for ln in _lines(page, True)]
    have = _lines(text, False)
    ops = difflib.SequenceMatcher(None, want, [h[0] for h in have], autojunk=False).get_opcodes()
    return want, have, [op for op in ops if op[0] != "equal"]


def line_diffs(text: str, pages: list[str]) -> list[str]:
    want, have, ops = _ops(text, pages)
    return [f"뷰어 {want[a0:a1]!r} / 문서 {[h[0] for h in have[b0:b1]]!r}"[:200] for _, a0, a1, b0, b1 in ops]


def fill_blank_lines(text: str, pages: list[str]) -> tuple[str, int]:
    want, have, ops = _ops(text, pages)
    edits = set()
    for _, a0, a1, b0, b1 in ops:
        if any(want[a0:a1]) or any(h[0] for h in have[b0:b1]):
            continue
        k = (a1 - a0) - (b1 - b0)
        if k <= 0:
            continue
        nxt = have[b1] if b1 < len(have) else None
        prv = have[b0 - 1] if b0 > 0 else None
        if nxt and nxt[1] == "P":
            edits.add((nxt[2], k))
        elif prv and prv[1] == "P":
            edits.add((prv[3], k))
    n = 0
    for pos, k in sorted(edits, reverse=True):
        text = text[:pos] + CR * k + text[pos:]
        n += k
    return text, n


def restore(text: str, pages: list[str]) -> tuple[str, dict]:
    wants = [w for page in pages for w in viewer_breaks(page)]
    if not any(at for _, at in wants) or CR in text or "&cr;" in text:
        return text, {"breaks": 0, "missed": 0, "line_diffs": 0}
    segs = [(m.start(1), m.end(1), _key(m.group(1))) for m in _SEG_RE.finditer(text)]
    edits, cur, missed = [], 0, 0
    for key, at in wants:
        stop = len(segs) if at else min(len(segs), cur + LOOKAHEAD)
        hit = next((i for i in range(cur, stop) if segs[i][2] == key), None)
        if hit is None:
            missed += 1 if at else 0
            continue
        if not at:
            cur = hit + 1
            continue
        cur = hit + 1
        s, e, _ = segs[hit]
        edits.append((s, e, _insert(text[s:e], at), len(at)))
    n = 0
    for s, e, new, k in reversed(edits):
        text = text[:s] + new + text[e:]
        n += k
    text, blanks = fill_blank_lines(text, pages)
    return text, {"breaks": n + blanks, "missed": missed, "line_diffs": len(line_diffs(text, pages))}

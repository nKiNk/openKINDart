# -*- coding: utf-8 -*-
from __future__ import annotations

import hashlib
import re

__all__ = [
    "LocatorError", "LocatorNotFound", "LocatorAmbiguous",
    "resolve", "locator_for_cell", "list_cells", "scan",
]


class LocatorError(Exception):
    code = "LOCATOR_ERROR"

    def __init__(self, message: str, locator: dict | None = None):
        super().__init__(message)
        self.locator = locator


class LocatorNotFound(LocatorError):
    code = "LOCATOR_NOT_FOUND"


class LocatorAmbiguous(LocatorError):
    code = "LOCATOR_AMBIGUOUS"


_HIDDEN = {
    "COMPANY-NAME", "COMMENT", "WARNING", "SUMMARY",
    "FORMULA-VERSION", "FILENAME", "LIBRARYLIST",
}
_NO_DESCEND = _HIDDEN | {"IMG", "PGBRK", "COL"}
_CELL_TAGS = {"TD", "TU", "TE", "TH"}

_TOKEN_RE = re.compile(
    r"<!--.*?-->|<!\[CDATA\[.*?\]\]>|<\?.*?\?>|<![^>]*>"
    r"|<(/?)([A-Za-z][\w:.-]*)((?:[^>\"']|\"[^\"]*\"|'[^']*')*)(/?)>",
    re.S,
)
_ATTR_RE = re.compile(r'([A-Za-z][\w:.-]*)\s*=\s*(?:"([^"]*)"|\'([^\']*)\')')
_TAG_STRIP_RE = re.compile(r"<[^>]*>")
_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
_CDATA_RE = re.compile(r"<!\[CDATA\[(.*?)\]\]>", re.S)
_CHARREF_RE = re.compile(r"&(#x?[0-9A-Fa-f]+|lt|gt|amp|quot|apos);")

_NAMED = {"lt": "<", "gt": ">", "amp": "&", "quot": '"', "apos": "'"}


def _unescape(s: str) -> str:
    def rep(m):
        t = m.group(1)
        if t[0] == "#":
            return chr(int(t[2:], 16) if t[1] in "xX" else int(t[1:]))
        return _NAMED[t]
    return _CHARREF_RE.sub(rep, s)


def _clean_inner(raw: str) -> str:
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    raw = _COMMENT_RE.sub("", raw)
    raw = _CDATA_RE.sub(
        lambda m: m.group(1).replace("&", "&amp;").replace("<", "&lt;"), raw)
    raw = _TAG_STRIP_RE.sub("", raw)
    return _unescape(raw).strip()


class ScanResult:

    __slots__ = ("cells", "row_keys", "fingerprints", "by_cell_id")

    def __init__(self, cells, row_keys, fingerprints):
        self.cells = cells
        self.row_keys = row_keys
        self.fingerprints = fingerprints
        self.by_cell_id = {}
        for c in cells:
            self.by_cell_id[c["cell_id"]] = c


_CACHE: list = [None, None]


def scan(text: str) -> ScanResult:
    if _CACHE[0] is not None and (_CACHE[0] is text or _CACHE[0] == text):
        return _CACHE[1]

    cells: list[dict] = []
    tables: dict[int, dict] = {}
    stack: list[dict] = []
    hidden_depth = 0
    thead_depth = 0
    title_depth = 0
    section = ""
    occ: dict[str, int] = {}
    t_idx, r_idx, c_idx = -1, 0, 0

    for m in _TOKEN_RE.finditer(text):
        name_raw = m.group(2)
        if name_raw is None:
            continue
        name = name_raw.upper()
        closing = m.group(1) == "/"
        selfclose = m.group(4) == "/"

        if closing:
            while stack:
                fr = stack.pop()
                if fr["hidden"]:
                    hidden_depth -= 1
                if fr["thead"]:
                    thead_depth -= 1
                if fr["cell"] is not None:
                    fr["cell"]["inner_end"] = m.start()
                    fr["cell"]["element_end"] = m.end()
                if fr["title"]:
                    title_depth -= 1
                    if title_depth == 0:
                        section = _clean_inner(text[fr["inner_start"]:m.start()])
                if fr["name"] == name:
                    break
            continue

        in_hidden = hidden_depth > 0
        starts_hidden = (name in _NO_DESCEND) and not in_hidden
        is_title = (name == "TITLE") and not in_hidden and not starts_hidden
        cell = None

        if not in_hidden and not starts_hidden:
            if name == "TABLE":
                t_idx += 1
                r_idx = -1
                tables[t_idx] = {"codes": set(), "thead_rows": set()}
            elif name == "TR":
                r_idx += 1
                c_idx = -1
                if thead_depth > 0 and t_idx in tables:
                    tables[t_idx]["thead_rows"].add(r_idx)
            elif name in _CELL_TAGS:
                c_idx += 1
                attrs = {k.upper(): _unescape(v1 or v2)
                         for k, v1, v2 in _ATTR_RE.findall(m.group(3))}
                acode = attrs.get("ACODE", "")
                aunit = attrs.get("AUNIT", "")
                code = acode or aunit
                if code:
                    occ[code] = occ.get(code, 0) + 1
                if t_idx in tables and code:
                    tables[t_idx]["codes"].add(code)
                cell = {
                    "cell_id": f"t{t_idx}-r{r_idx}-c{c_idx}",
                    "tag": name,
                    "acode": acode,
                    "aunit": aunit,
                    "aunitvalue": attrs.get("AUNITVALUE", ""),
                    "code": code,
                    "occurrence": occ.get(code) if code else None,
                    "table": t_idx, "row": r_idx, "col": c_idx,
                    "inner_start": m.end(), "inner_end": m.end(),
                    "element_start": m.start(), "element_end": m.end(),
                    "self_closing": selfclose,
                    "open_tag": m.group(0),
                    "section": section,
                    "in_thead": thead_depth > 0,
                }
                cells.append(cell)

        if not selfclose:
            stack.append({
                "name": name, "inner_start": m.end(), "cell": cell,
                "hidden": starts_hidden,
                "thead": (name == "THEAD") and not in_hidden and not starts_hidden,
                "title": is_title,
            })
            if starts_hidden:
                hidden_depth += 1
            if stack[-1]["thead"]:
                thead_depth += 1
            if is_title:
                title_depth += 1

    for c in cells:
        c["value"] = _clean_inner(text[c["inner_start"]:c["inner_end"]])

    row_keys: dict[tuple, str] = {}
    row_first: dict[tuple, str] = {}
    for c in cells:
        key = (c["table"], c["row"])
        if key not in row_first:
            row_first[key] = c["value"]
        if key not in row_keys and c["tag"] in ("TE", "TH"):
            row_keys[key] = c["value"]
    for key, v in row_first.items():
        row_keys.setdefault(key, v)

    fingerprints: dict[int, str] = {}
    by_table: dict[int, list] = {}
    for c in cells:
        by_table.setdefault(c["table"], []).append(c)
    for t, tcells in by_table.items():
        meta = tables.get(t, {"codes": set(), "thead_rows": set()})
        hdr_rows = meta["thead_rows"]
        if not hdr_rows:
            hdr_rows = {min(c["row"] for c in tcells)}
        hdr_texts = [c["value"] for c in tcells if c["row"] in hdr_rows]
        payload = "\x1f".join(hdr_texts) + "\x1e" + ",".join(sorted(meta["codes"]))
        fingerprints[t] = hashlib.sha1(payload.encode("utf-8")).hexdigest()[:12]

    result = ScanResult(cells, row_keys, fingerprints)
    _CACHE[0], _CACHE[1] = text, result
    return result


def list_cells(text: str) -> list[dict]:
    return [
        {
            "cell_id": c["cell_id"], "tag": c["tag"],
            "acode": c["acode"], "aunit": c["aunit"],
            "aunitvalue": c["aunitvalue"],
            "occurrence": c["occurrence"], "value": c["value"],
            "table_idx": c["table"], "row": c["row"], "col": c["col"],
            "section": c["section"],
        }
        for c in scan(text).cells
    ]


def _result(sc: ScanResult, c: dict) -> dict:
    return {
        "start": c["inner_start"], "end": c["inner_end"],
        "current_value": c["value"], "tag": c["tag"],
        "acode": c["acode"], "aunit": c["aunit"],
        "cell_id": c["cell_id"], "occurrence": c["occurrence"],
        "self_closing": c["self_closing"],
        "element_start": c["element_start"], "element_end": c["element_end"],
        "open_tag": c["open_tag"],
        "row_key": sc.row_keys.get((c["table"], c["row"]), ""),
        "table_fingerprint": sc.fingerprints.get(c["table"], ""),
    }


def resolve(text: str, locator: dict) -> dict:
    sc = scan(text)
    matched = None
    key = locator.get("acode") or locator.get("aunit")

    if key:
        cand = [c for c in sc.cells if c["code"] == key]
        filtered = cand
        fp = locator.get("table_fingerprint")
        if fp:
            filtered = [c for c in filtered if sc.fingerprints.get(c["table"]) == fp]
        rk = locator.get("row_key")
        if rk:
            filtered = [c for c in filtered
                        if sc.row_keys.get((c["table"], c["row"])) == rk]
        sec = locator.get("section")
        if sec:
            narrowed = [c for c in filtered if c["section"] == sec]
            if narrowed:
                filtered = narrowed

        occ_n = locator.get("occurrence")
        if occ_n:
            hit = [c for c in filtered if c["occurrence"] == occ_n]
            if len(hit) == 1:
                matched = hit[0]
            elif not hit and len(filtered) == 1:
                matched = filtered[0]
        else:
            if len(filtered) == 1:
                matched = filtered[0]
            elif len(filtered) >= 2:
                cid = locator.get("cell_id")
                sub = [c for c in filtered if c["cell_id"] == cid] if cid else []
                if len(sub) == 1:
                    matched = sub[0]
                else:
                    raise LocatorAmbiguous(
                        "코드 %r 매칭 %d건 — occurrence 를 지정하세요"
                        % (key, len(filtered)), locator)

    if matched is None:
        cid = locator.get("cell_id")
        if cid:
            matched = sc.by_cell_id.get(cid)

    if matched is None:
        raise LocatorNotFound("locator 와 일치하는 셀 없음: %r" % (locator,), locator)
    return _result(sc, matched)


def locator_for_cell(text: str, cell_id: str | None = None,
                     acode: str | None = None,
                     occurrence: int | None = None) -> dict:
    sc = scan(text)
    matched = None
    if cell_id:
        matched = sc.by_cell_id.get(cell_id)
        if matched is None:
            raise LocatorNotFound("cell_id %r 없음" % cell_id,
                                  {"cell_id": cell_id})
        if acode and matched["code"] != acode:
            raise LocatorNotFound(
                "cell_id %r 의 코드(%r)가 acode %r 와 불일치"
                % (cell_id, matched["code"], acode), {"cell_id": cell_id})
    elif acode:
        cand = [c for c in sc.cells if c["code"] == acode]
        if not cand:
            raise LocatorNotFound("코드 %r 매칭 0건" % acode, {"acode": acode})
        if occurrence:
            hit = [c for c in cand if c["occurrence"] == occurrence]
            if not hit:
                raise LocatorNotFound(
                    "코드 %r occurrence %d 없음(총 %d건)"
                    % (acode, occurrence, len(cand)), {"acode": acode})
            matched = hit[0]
        elif len(cand) == 1:
            matched = cand[0]
        else:
            raise LocatorAmbiguous(
                "코드 %r 매칭 %d건 — occurrence 또는 cell_id 필요"
                % (acode, len(cand)), {"acode": acode})
    else:
        raise ValueError("cell_id 또는 acode 중 하나는 필요합니다")

    loc: dict = {}
    if matched["acode"]:
        loc["acode"] = matched["acode"]
    elif matched["aunit"]:
        loc["aunit"] = matched["aunit"]
    if matched["occurrence"]:
        loc["occurrence"] = matched["occurrence"]
    rk = sc.row_keys.get((matched["table"], matched["row"]), "")
    if rk:
        loc["row_key"] = rk
    fp = sc.fingerprints.get(matched["table"])
    if fp:
        loc["table_fingerprint"] = fp
    if matched["section"]:
        loc["section"] = matched["section"]
    loc["cell_id"] = matched["cell_id"]
    return loc

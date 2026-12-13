from __future__ import annotations

import re

BR = "&amp;cr;"
UNMAPPED = "9" * 14
_TABLE_OPEN_RE = re.compile(r"<TABLE\b([^>]*)>")
_TR_RE = re.compile(r"<TR\b([^>]*)>(.*?)</TR>", re.S)
_CELL_RE = re.compile(r"<(TE|TD|TH|TU)\b([^>]*)>(.*?)</\1>", re.S)
_COL_RE = re.compile(r'<COL\b[^>]*\bWIDTH="(\d+)"[^>]*>')
_NUM_RE = re.compile(r"^[\d,.\-()△▲\s%]*$")
_GROUP_RE = re.compile(r'<TABLE-GROUP\b[^>]*\bACLASS="([^"]*)"')
NAME_MAX, NUM_MAX = 360, 200


class FinanceError(ValueError):
    pass


def _attr(attrs: str, name: str) -> str | None:
    m = re.search(rf'\b{name}="([^"]*)"', attrs)
    return m.group(1) if m else None


def _set_attr(attrs: str, name: str, value: str | None) -> str:
    if re.search(rf'\b{name}="[^"]*"', attrs):
        if value is None:
            return re.sub(rf'\s*\b{name}="[^"]*"', "", attrs)
        return re.sub(rf'\b{name}="[^"]*"', f'{name}="{value}"', attrs)
    return attrs if value is None else f'{attrs} {name}="{value}"'


def has_break(value) -> bool:
    s = str(value or "")
    return "\n" in s or "&cr;" in s or BR in s


def tables(text: str) -> list[dict]:
    out = []
    for m in _TABLE_OPEN_RE.finditer(text):
        if _attr(m.group(1), "ACLASS") != "FINANCE":
            continue
        end = text.find("</TABLE>", m.end())
        if end < 0:
            continue
        g_at = text.rfind("<TABLE-GROUP", 0, m.start())
        group, g_start = "", -1
        if g_at >= 0 and text.find("</TABLE-GROUP>", g_at, m.start()) < 0:
            gm = _GROUP_RE.match(text, g_at)
            if gm:
                group, g_start = gm.group(1), g_at
        out.append({"start": m.start(), "open_end": m.end(), "end": end + len("</TABLE>"),
                    "group": group, "group_start": g_start})
    return out


def enclosing(text: str, pos: int) -> dict | None:
    return next((t for t in tables(text) if t["start"] <= pos < t["end"]), None)


def leaf_level(group: str) -> int:
    return 1 if re.search(r"IS", group.split(":")[0].split("-")[0]) else 2


def level_of(name: str, leaf: int = 2) -> int:
    n = str(name or "").replace("&amp;", "&")
    if re.match(r"^\s*(?:[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫ]+|[IVX]+)\s*\.", n):
        return 0
    if re.match(r"^\s*\(\d+\)", n) or re.match(r"^\s*\d+\s*\.", n):
        return 1
    return leaf


def _rows(whole: str) -> list[dict]:
    out = []
    for m in _TR_RE.finditer(whole):
        cells = [{"tag": c.group(1), "attrs": c.group(2), "inner": c.group(3),
                  "start": m.start(2) + c.start(), "end": m.start(2) + c.end()} for c in _CELL_RE.finditer(m.group(2))]
        out.append({"start": m.start(), "end": m.end(), "attrs": m.group(1), "cells": cells})
    return out


def _is_account_row(r: dict) -> bool:
    return bool(r["cells"]) and all(c["tag"] == "TE" for c in r["cells"])


def coded_kind(group: str) -> bool:
    return "EF" not in group.split(":")[0].split("-")[0]


def _lookup(group: str, name: str, after: str | None):
    if not coded_kind(group):
        return "", False
    try:
        from core.forms import codes
    except ImportError:
        return "", False
    if not codes.accounts(group):
        return "", False
    return codes.code_for(group, name, after=after) or UNMAPPED, True


def _make_row(tr_attrs: str, cells: list[dict], name: str, values: list[str], level: int, code: str, first: bool) -> str:
    out = []
    for i, c in enumerate(cells):
        a = _set_attr(c["attrs"], "ACODE", code) if "ACODE=" in c["attrs"] else c["attrs"]
        if i == 0:
            a = _set_attr(a, "ALEVEL", str(level)) if "ALEVEL=" in a else a
            a = _set_attr(_set_attr(a, "USERMARK", None), "USERMARK", f" P{16 * level}" if level else None)
        v = name if i == 0 else (values[i - 1] if i - 1 < len(values) else "")
        out.append(f"<TE{a}>{v}</TE>")
    attrs = tr_attrs if first else _set_attr(tr_attrs, "ADELETE", "Y")
    return f"<TR{attrs}>\n" + "\n".join(out) + "\n</TR>"


def _mark_group(text: str, t: dict) -> str:
    if t["group_start"] < 0 or ":" in t["group"]:
        return text
    head_end = text.find(">", t["group_start"])
    head = text[t["group_start"]:head_end].replace(f'ACLASS="{t["group"]}"', f'ACLASS="{t["group"]}:A"', 1)
    return text[:t["group_start"]] + head + text[head_end:]


def crammed(text: str) -> list[dict]:
    out = []
    for ti, t in enumerate(tables(text)):
        for ri, r in enumerate(_rows(text[t["start"]:t["end"]])):
            if _is_account_row(r) and any(BR in c["inner"] for c in r["cells"]):
                out.append({"finance_table": ti, "group": t["group"], "row": ri,
                            "lines": max(c["inner"].count(BR) + 1 for c in r["cells"])})
    return out


def split_crammed(text: str, only_start: int | None = None) -> tuple[str, dict]:
    report = {"tables": 0, "rows_added": 0, "coded": 0, "unmapped": [], "skipped": [], "codes_available": True}
    for t in reversed(tables(text)):
        if only_start is not None and t["start"] != only_start:
            continue
        whole = text[t["start"]:t["end"]]
        leaf, changed, pieces, prev_main = leaf_level(t["group"]), False, [], None
        rows = _rows(whole)
        for ri, r in enumerate(rows):
            if not _is_account_row(r) or not any(BR in c["inner"] for c in r["cells"]):
                continue
            lines = [c["inner"].split(BR) for c in r["cells"]]
            n = len(lines[0])
            if any(len(x) != n for x in lines) or any("<" in c["inner"] for c in r["cells"]):
                report["skipped"].append({"group": t["group"], "row": ri, "lines": [len(x) for x in lines]})
                continue
            trs = []
            for i in range(n):
                name = lines[0][i].strip()
                lv = level_of(name, leaf)
                code, have = _lookup(t["group"], name, prev_main)
                report["codes_available"] = report["codes_available"] and (have or not coded_kind(t["group"]))
                if have:
                    report["coded"] += 1
                    if code == UNMAPPED:
                        report["unmapped"].append(name)
                    elif not _is_sub(t["group"], name):
                        prev_main = name
                trs.append(_make_row(r["attrs"], r["cells"], name, [x[i].strip() for x in lines[1:]], lv, code, i == 0))
            pieces.append((r["start"], r["end"], "\n\n".join(trs)))
            report["rows_added"] += n - 1
            changed = True
        if not changed:
            continue
        for s, e, rep in reversed(pieces):
            whole = whole[:s] + rep + whole[e:]
        text = text[:t["start"]] + whole + text[t["end"]:]
        text = fit_widths(text, t["start"])
        if report["coded"]:
            text = _mark_group(text, t)
        report["tables"] += 1
    if report["tables"]:
        text = fit_all(text)
    return text, report


def fit_all(text: str) -> str:
    for t in reversed(tables(text)):
        text = fit_widths(text, t["start"])
    return text


def _is_sub(group: str, name: str) -> bool:
    try:
        from core.forms import codes
    except ImportError:
        return False
    key = codes.account_key(name)
    hits = [r for r in codes.accounts(group) if codes.account_key(r["name"]) == key]
    return bool(hits) and all("부속항목" in r["flags"] for r in hits)


def insert_rows(text: str, tstart: int, after_row: int, new_rows: list, drop_rows: list[int] | None = None) -> tuple[str, dict]:
    t = next((x for x in tables(text) if x["start"] == tstart), None)
    if t is None:
        raise FinanceError("표준 재무제표 표가 아닙니다")
    whole = text[t["start"]:t["end"]]
    rows = _rows(whole)
    if after_row < 0 or after_row >= len(rows):
        raise FinanceError(f"행 {after_row} 없음")
    tpl = next((r for r in rows[after_row:] + rows[:after_row] if _is_account_row(r) and _attr(r["attrs"], "ACOPY") == "Y"), None)
    if tpl is None:
        raise FinanceError("복제할 수 있는 계정 행(ACOPY=Y)이 없습니다")
    drops = sorted(set(int(x) for x in (drop_rows or [])))
    for d in drops:
        if d < 0 or d >= len(rows) or not _is_account_row(rows[d]) or _attr(rows[d]["attrs"], "ADELETE") != "Y":
            raise FinanceError(f"행 {d} 는 지울 수 없는 행입니다(고정 행이거나 계정 행이 아님)")
    if not new_rows:
        raise FinanceError("rows 가 비었습니다")
    leaf, n_val = leaf_level(t["group"]), len(tpl["cells"]) - 1
    report = {"rows_added": 0, "coded": 0, "unmapped": [], "codes_available": True}
    trs, prev_main = [], None
    for k, row in enumerate(new_rows):
        if isinstance(row, dict):
            name, values, lv = row.get("name"), list(row.get("values") or []), row.get("level")
        else:
            name, values, lv = (row[0] if row else ""), list(row[1:]), None
        name = str(name or "").strip()
        if not name:
            raise FinanceError(f"rows[{k}]: 계정 이름이 없습니다")
        if len(values) > n_val:
            raise FinanceError(f"rows[{k}]: 값이 {len(values)}개인데 금액 칸은 {n_val}개입니다")
        if has_break(name) or any(has_break(v) for v in values):
            raise FinanceError(f"rows[{k}]: 한 행에는 계정 하나만 넣습니다(줄바꿈 금지)")
        lv = level_of(name, leaf) if lv is None else max(0, min(2, int(lv)))
        code, have = _lookup(t["group"], name, prev_main)
        report["codes_available"] = report["codes_available"] and (have or not coded_kind(t["group"]))
        if have:
            report["coded"] += 1
            if code == UNMAPPED:
                report["unmapped"].append(name)
            elif not _is_sub(t["group"], name):
                prev_main = name
        esc = lambda v: str("" if v is None else v).strip().replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        trs.append(_make_row(tpl["attrs"], tpl["cells"], esc(name), [esc(v) for v in values], lv, code, False))
        report["rows_added"] += 1
    eol = "\r\n" if "\r\n" in text[:5000] else "\n"
    ins = "".join(eol + eol + x.replace("\n", eol) for x in trs)
    edits = [(rows[after_row]["end"], rows[after_row]["end"], ins)] + [(rows[d]["start"], rows[d]["end"], "") for d in drops]
    for s, e, rep in sorted(edits, key=lambda x: (-x[0], -x[1])):
        whole = whole[:s] + rep + whole[e:]
    text = text[:t["start"]] + whole + text[t["end"]:]
    text = fit_widths(text, t["start"])
    if report["coded"]:
        text = _mark_group(text, t)
    return text, report


def _need(inner: str, attrs: str) -> int:
    best = 0
    for line in inner.split(BR):
        s = re.sub(r"<[^>]+>", "", line).replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").strip()
        if _NUM_RE.match(s):
            w = 8 * len(s) + 14
        else:
            w = sum(12 if ord(ch) > 0x7F else 7 for ch in s) + 14
            m = re.search(r'USERMARK="\s*P(\d+)"', attrs)
            w += int(m.group(1)) if m else 0
        best = max(best, w)
    return best


def fit_widths(text: str, tstart: int) -> str:
    t = next((x for x in tables(text) if x["start"] == tstart), None)
    if t is None:
        return text
    whole = text[t["start"]:t["end"]]
    cols = [int(x) for x in _COL_RE.findall(whole)]
    rows = _rows(whole)
    if not cols or "ROWSPAN=" in whole:
        return text
    cellw: list[int | None] = [None] * len(cols)
    need = [0] * len(cols)
    grid = []
    for r in rows:
        j, line = 0, []
        for c in r["cells"]:
            span = int(_attr(c["attrs"], "COLSPAN") or 1)
            w = _attr(c["attrs"], "WIDTH")
            if w is None or j + span > len(cols):
                return text
            line.append((c, j, span, int(w)))
            if span == 1:
                cellw[j] = int(w) if cellw[j] is None else cellw[j]
                need[j] = max(need[j], _need(c["inner"], c["attrs"]))
            j += span
        grid.append(line)
    if any(w is None for w in cellw):
        return text
    new = [max(cellw[j], min(need[j], NAME_MAX if j == 0 else NUM_MAX)) for j in range(len(cols))]
    delta = [new[j] - cellw[j] for j in range(len(cols))]
    if not any(delta):
        return text
    edits = []
    for line in grid:
        for c, j, span, w in line:
            add = sum(delta[j:j + span])
            if add:
                a = _set_attr(c["attrs"], "WIDTH", str(w + add))
                edits.append((c["start"], c["end"], f'<{c["tag"]}{a}>{c["inner"]}</{c["tag"]}>'))
    for s, e, rep in sorted(edits, key=lambda x: -x[0]):
        whole = whole[:s] + rep + whole[e:]
    it = iter(delta)
    whole = _COL_RE.sub(lambda m: m.group(0).replace(f'WIDTH="{m.group(1)}"', f'WIDTH="{int(m.group(1)) + next(it)}"'), whole, count=len(cols))
    total = sum(delta)
    whole = _bump_total(whole, total)
    text = text[:t["start"]] + whole + text[t["end"]:]
    if t["group_start"] >= 0:
        for m in reversed(list(_TABLE_OPEN_RE.finditer(text, t["group_start"], t["start"]))):
            if _attr(m.group(1), "ACLASS") != "EXTRACTION":
                continue
            end = text.find("</TABLE>", m.end()) + len("</TABLE>")
            text = text[:m.start()] + _widen_plain(text[m.start():end], total) + text[end:]
    return text


def _bump_total(whole: str, add: int) -> str:
    def bump(m):
        return m.group(0).replace(f'WIDTH="{m.group(1)}"', f'WIDTH="{int(m.group(1)) + add}"')
    whole = re.sub(r'<TABLE\b[^>]*\bWIDTH="(\d+)"[^>]*>', bump, whole, count=1)
    return re.sub(r'<COLGROUP\b[^>]*\bWIDTH="(\d+)"[^>]*>', bump, whole, count=1)


def _widen_plain(whole: str, add: int) -> str:
    cols = [int(x) for x in _COL_RE.findall(whole)]
    if not cols or "ROWSPAN=" in whole:
        return whole
    share = [add // len(cols)] * len(cols)
    share[-1] += add - sum(share)
    edits = []
    for r in _rows(whole):
        j = 0
        for c in r["cells"]:
            span = int(_attr(c["attrs"], "COLSPAN") or 1)
            w = _attr(c["attrs"], "WIDTH")
            if w is None or j + span > len(cols):
                return whole
            a = _set_attr(c["attrs"], "WIDTH", str(int(w) + sum(share[j:j + span])))
            edits.append((c["start"], c["end"], f'<{c["tag"]}{a}>{c["inner"]}</{c["tag"]}>'))
            j += span
    for s, e, rep in sorted(edits, key=lambda x: -x[0]):
        whole = whole[:s] + rep + whole[e:]
    it = iter(share)
    whole = _COL_RE.sub(lambda m: m.group(0).replace(f'WIDTH="{m.group(1)}"', f'WIDTH="{int(m.group(1)) + next(it)}"'), whole, count=len(cols))
    return _bump_total(whole, add)


def nonstandard(text: str) -> list[dict]:
    try:
        from core.forms import codes
    except ImportError:
        return []
    out = []
    for t in tables(text):
        if not coded_kind(t["group"]) or not codes.accounts(t["group"]):
            continue
        for r in _rows(text[t["start"]:t["end"]]):
            if not _is_account_row(r):
                continue
            for name in r["cells"][0]["inner"].split(BR):
                name = re.sub(r"<[^>]+>", "", name).strip()
                if name and codes.code_for(t["group"], name) is None and codes.account_key(name):
                    out.append({"group": codes.table_class(t["group"]), "name": name})
    return out

from __future__ import annotations

from difflib import SequenceMatcher


def _tables(text: str) -> list[dict]:
    from core.codec import dsd_rollover as ro
    return ro.scan_tables(text)


def _paragraphs(text: str) -> list[str]:
    from core.codec import dsd_body_edit as be
    return [be.paragraph_plain(text[r["inner_start"]:r["inner_end"]]) for r in be.scan_paragraphs(text)]


def _sig(t: dict) -> str:
    rows = t["rows"]
    heads = [c["text"] for r in rows if r["section"] == "thead" for c in r["cells"]]
    if not heads and rows:
        heads = [c["text"] for c in rows[0]["cells"]]
    width = max((len(r["cells"]) for r in rows), default=0)
    return " | ".join(x.strip() for x in heads) + f" #{width}"


def _label(r: dict) -> str:
    return (r["cells"][0]["text"].strip() if r["cells"] else "")


def _pairs(a: list, b: list, key) -> tuple[list[tuple[int, int]], list[int], list[int]]:
    ka, kb = [key(x) for x in a], [key(x) for x in b]
    sm = SequenceMatcher(None, ka, kb, autojunk=False)
    pairs, only_a, only_b = [], [], []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            pairs.extend(zip(range(i1, i2), range(j1, j2)))
        elif op == "replace":
            n = min(i2 - i1, j2 - j1)
            pairs.extend(zip(range(i1, i1 + n), range(j1, j1 + n)))
            only_a.extend(range(i1 + n, i2))
            only_b.extend(range(j1 + n, j2))
        elif op == "delete":
            only_a.extend(range(i1, i2))
        elif op == "insert":
            only_b.extend(range(j1, j2))
    return pairs, only_a, only_b


def _kind(before: str, after: str) -> str:
    if before and not after:
        return "blank"
    if after and not before:
        return "filled"
    return "changed"


def compare(before_text: str, after_text: str) -> dict:
    cells: dict[str, dict] = {}
    paras: dict[str, dict] = {}
    removed_tables: list[dict] = []
    added_tables: list[int] = []
    removed_paras: list[str] = []
    ta, tb = _tables(before_text), _tables(after_text)
    tpairs, t_only_a, t_only_b = _pairs(ta, tb, _sig)
    for i, j in tpairs:
        ra, rb = ta[i]["rows"], tb[j]["rows"]
        if len(ra) == len(rb):
            rpairs = list(zip(range(len(ra)), range(len(rb))))
        else:
            rpairs, _, _ = _pairs(ra, rb, _label)
        for ri, rj in rpairs:
            ca, cb = ra[ri]["cells"], rb[rj]["cells"]
            for n in range(min(len(ca), len(cb))):
                x, y = ca[n]["text"].strip(), cb[n]["text"].strip()
                if x != y:
                    cells[f"t{j}-r{rj}-c{n}"] = {"before": x, "kind": _kind(x, y)}
            for n in range(len(ca), len(cb)):
                cells[f"t{j}-r{rj}-c{n}"] = {"before": "", "kind": "added"}
    for j in t_only_b:
        added_tables.append(j)
        for r in tb[j]["rows"]:
            for n, c in enumerate(r["cells"]):
                cells[f"t{j}-r{r['index']}-c{n}"] = {"before": "", "kind": "added"}
    for i in t_only_a:
        removed_tables.append({"table": i, "head": _sig(ta[i])[:80]})
    pa, pb = _paragraphs(before_text), _paragraphs(after_text)
    ppairs, p_only_a, p_only_b = _pairs(pa, pb, lambda s: s.strip())
    for i, j in ppairs:
        if pa[i].strip() != pb[j].strip():
            paras[f"p{j}"] = {"before": pa[i], "kind": _kind(pa[i].strip(), pb[j].strip())}
    for j in p_only_b:
        if pb[j].strip():
            paras[f"p{j}"] = {"before": "", "kind": "added"}
    for i in p_only_a:
        if pa[i].strip():
            removed_paras.append(pa[i][:200])
    summary = {"changed": 0, "blank": 0, "filled": 0, "added": 0}
    for v in list(cells.values()) + list(paras.values()):
        summary[v["kind"]] = summary.get(v["kind"], 0) + 1
    summary["removed"] = len(removed_paras) + len(removed_tables)
    return {"cells": cells, "paras": paras, "removed_paras": removed_paras,
            "removed_tables": removed_tables, "added_tables": added_tables, "summary": summary}

from __future__ import annotations

import csv
import json
import re
from pathlib import Path

KINDS = {
    "손익계산서": r"(?:포\s*괄\s*)?손\s*익\s*계\s*산\s*서",
    "재무상태표": r"재\s*무\s*상\s*태\s*표|대\s*차\s*대\s*조\s*표",
    "현금흐름표": r"현\s*금\s*흐\s*름\s*표",
    "자본변동표": r"자\s*본\s*변\s*동\s*표",
}
_TAG = re.compile(r"<[^>]+>")
_NUM = re.compile(r"^\(?-?[\d,]+(?:\.\d+)?\)?$")
_PERIOD = re.compile(r"제\s*(\d+)\s*\(?\s*(당|전)?\s*\)?\s*기")


def _plain(s: str) -> str:
    return re.sub(r"\s+", " ", _TAG.sub("", s or "").replace("&nbsp;", " ")).strip()


def _num(s: str):
    t = (s or "").replace(" ", "").replace("&nbsp;", "")
    if not t or t in ("-", "–"):
        return None
    if not _NUM.match(t):
        return None
    neg = t.startswith("(") or t.startswith("-")
    v = float(t.strip("()").replace(",", "").lstrip("-"))
    v = -v if neg else v
    return int(v) if v == int(v) else v


def _label(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def find_table(xml: str, kind: str = "손익계산서", consolidated: bool = False) -> tuple[int, int, str] | None:
    pat = re.compile(KINDS[kind])
    for m in pat.finditer(xml):
        before = _plain(xml[max(0, m.start() - 40):m.start()])
        if bool(re.search(r"연\s*결\s*$", before)) != consolidated:
            continue
        seen = 0
        for tm in re.finditer(r"<TABLE(?=[\s>]).*?</TABLE>", xml[m.end():m.end() + 300000], re.S):
            if tm.start() > 6000 or seen >= 2:
                break
            gap = _plain(xml[m.end():m.end() + tm.start()])
            if seen == 0 and len(gap) > 200:
                break
            seen += 1
            first = re.search(r"<TR\b.*?</TR>", tm.group(0), re.S)
            head_txt = _plain(first.group(0)) if first else ""
            if first and (re.search(r"과\s*목", head_txt) or len(_PERIOD.findall(head_txt)) >= 2):
                s, e = m.end() + tm.start(), m.end() + tm.end()
                return s, e, xml[m.start():s]
    return None


_NOTE = re.compile(r"\(\s*주(?:석)?\s*[\d,\s]*\)")


def account_key(label: str) -> str:
    return re.sub(r"\s+", "", _NOTE.sub("", label or ""))


def parse(xml: str, kind: str = "손익계산서", consolidated: bool = False) -> dict | None:
    from core.codec import dsd_rollover as ro
    hit = find_table(xml, kind, consolidated)
    if not hit:
        return None
    s, e, head = hit
    tables = ro.scan_tables(xml[s:e])
    if not tables:
        return None
    rows = tables[0]["rows"]
    hdr = rows[0]["cells"]
    periods = []
    for c in hdr[1:]:
        m = _PERIOD.search(c["text"])
        periods.append((c["text"], int(m.group(1)) if m else None, c["col"], c["col"] + c["colspan"]))
    years = {}
    ph = _plain(head)
    marks = list(re.finditer(r"제\s*(\d+)\s*\(?\s*(?:당|전)?\s*\)?\s*기", ph))
    for k, m in enumerate(marks):
        stop = marks[k + 1].start() if k + 1 < len(marks) else m.end() + 60
        ys = re.findall(r"(\d{4})\s*(?:년|\.\s*\d{1,2}\s*\.\s*\d{1,2})", ph[m.end():min(stop, m.end() + 60)])
        if ys:
            years[int(m.group(1))] = int(ys[-1])
    unit = (re.search(r"단위\s*[:：]\s*([^)\s]+)", _plain(head)) or [None, ""])[1]
    out = []
    for r in rows[1:]:
        cells = r["cells"]
        if not cells:
            continue
        label = account_key(cells[0]["text"])
        if not label:
            continue
        note_nos = [int(n) for n in re.findall(r"\d+", " ".join(_NOTE.findall(cells[0]["text"])))]
        parts = [_plain(c['text']) for c in cells]
        starts, pos = {}, 0
        for c, part in zip(cells, parts):
            starts[c['col']] = pos
            pos += len(part) + 3
        line = " | ".join(parts)
        vals, raw, spans = {}, {}, {}
        for plabel, gi, lo, hi in periods:
            nums = [c for c in cells[1:] if lo <= c["col"] < hi and _num(c["text"]) is not None]
            if nums:
                key = years.get(gi) or plabel
                cell = sorted(nums, key=lambda c: c["col"])[-1]
                vals[key] = _num(cell["text"])
                raw[key] = _plain(cell["text"])
                spans[key] = [starts[cell['col']], starts[cell['col']] + len(raw[key])]
        if vals:
            out.append({"account": label, "values": vals, "notes": note_nos, "raw": raw, "line": line, "spans": spans})
    return {"kind": kind, "consolidated": consolidated, "unit": unit,
            "periods": [years.get(gi) or pl for pl, gi, _, _ in periods], "rows": out, "table_xml_range": [s, e]}


UNIT_FACTOR = {"원": 1, "천원": 1_000, "백만원": 1_000_000, "십억원": 1_000_000_000, "억원": 100_000_000, "조원": 1_000_000_000_000}


def unit_factor(unit: str) -> int | None:
    return UNIT_FACTOR.get(re.sub(r"\s+", "", unit or ""))


def collect(rcpnos: list[str], workspace, env=None, kind: str = "손익계산서",
            consolidated: bool = False, out: str = "", only_years: list | None = None) -> dict:
    from core.dart import document as D
    ws = Path(workspace)
    docs, missing = [], []
    for rc in rcpnos:
        try:
            _, xml, _ = D.fetch_xml(rc, ws, env=env)
        except Exception as e:
            missing.append({"rcpno": rc, "reason": str(e)[:200]})
            continue
        p = parse(xml, kind, consolidated)
        if not p:
            missing.append({"rcpno": rc, "reason": f"{'연결 ' if consolidated else ''}{kind} 표를 찾지 못함"})
            continue
        docs.append((rc, p))
    if not docs:
        return {"ok": False, "missing": missing}
    factors = {rc: unit_factor(p['unit']) for rc, p in docs}
    unknown = [{'rcpno': rc, 'unit': p['unit']} for rc, p in docs if factors[rc] is None]
    if unknown:
        return {'ok': False, 'reason': '단위·통화를 확인할 수 없어 재무 수치를 합산하지 않았습니다.',
                'unsupported_units': unknown, 'missing': missing}
    for rc, p in docs:
        f = factors[rc]
        for row in p['rows']:
            row['values'] = {y: v * f for y, v in row['values'].items()}
        p['unit_src'], p['unit'] = p['unit'], '원'
    merged: dict[str, dict] = {}
    source: dict[tuple, str] = {}
    order: list[str] = []
    for prefer_current in (True, False):
        for rc, p in docs:
            cur = p["periods"][0] if p["periods"] else None
            for row in p["rows"]:
                a = row["account"]
                if a not in merged:
                    merged[a] = {}
                    order.append(a)
                for y, v in row["values"].items():
                    if (y == cur) != prefer_current or y in merged[a]:
                        continue
                    merged[a][y] = v
                    source[(a, y)] = rc
    restated = []
    seen_v: dict[tuple, tuple] = {}
    for rc, p in docs:
        for row in p["rows"]:
            for y, v in row["values"].items():
                k = (row["account"], y)
                if k in seen_v and seen_v[k][1] != v:
                    restated.append({"account": row["account"], "year": str(y), "values": {seen_v[k][0]: seen_v[k][1], rc: v}})
                seen_v.setdefault(k, (rc, v))
    years = sorted({y for v in merged.values() for y in v}, key=lambda y: str(y))
    if only_years:
        keep = {str(y) for y in only_years}
        years = [y for y in years if str(y) in keep]
        order = [a for a in order if any(y in merged[a] for y in years)]
    name = out or f"{'연결' if consolidated else '별도'}_{kind}_{len(years)}개년.csv"
    path = ws / Path(name).name
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["과목"] + [str(y) for y in years] + ["출처 접수번호"])
        for a in order:
            w.writerow([a] + [merged[a].get(y, "") for y in years]
                       + [",".join(sorted({source[(a, y)] for y in years if (a, y) in source}))])
    n_facts = 0
    try:
        from core import evidence
        for rc, p in docs:
            text, pos, facts = [], 0, []
            for row in p["rows"]:
                line = row.get("line") or row["account"]
                for y, v in row["values"].items():
                    cell = (row.get("raw") or {}).get(y, "")
                    start, end = row['spans'][y]
                    facts.append({"receipt": rc, "field": row["account"], "value": cell or str(v),
                                  "unit": p.get("unit_src") or p["unit"], "period": str(y),
                                  "locator": "chars:%d:%d" % (pos + start, pos + end),
                                  "status": "table_value"})
                text.append(line)
                pos += len(line) + 1
            sid = evidence.put_source(f"dart:{rc}:{kind}:{'연결' if consolidated else '별도'}",
                                      {"rcpno": rc, "kind": kind, "consolidated": consolidated,
                                       "unit": p.get("unit_src") or p["unit"], "text": "\n".join(text),
                                       "table_xml_range": p['table_xml_range']})
            n_facts += len(evidence.put_facts(sid, "dart_statements", facts))
    except Exception:
        pass
    preview = [["과목"] + [str(y) for y in years]] + [[a] + [str(merged[a].get(y, "")) for y in years] for a in order]
    changes = _changes(merged, order, years)
    return {"ok": True, "file": str(path.relative_to(ws)) if path.is_relative_to(ws) else str(path),
            "unit": docs[0][1]["unit"], "years": [str(y) for y in years],
            "sources": [{"rcpno": rc, "periods": [str(x) for x in p["periods"]]} for rc, p in docs],
            "missing": missing, "evidence_facts": n_facts, "changes": changes, "restated": restated[:20],
            "docs_years": {rc: [str(x) for x in p["periods"]] for rc, p in docs}, "table": "\n".join("\t".join(r) for r in preview),
            "next": ("CSV 와 근거(evidence)는 이미 저장됐다(접수번호·기간·원문 행 위치 포함). 같은 숫자를 extract_evidence 로 "
                     "다시 뽑거나 CSV 를 새로 만들지 말고 이 표와 파일을 그대로 써라. 근거 파일이 필요하면 "
                     "evidence_export(receipts=위 접수번호들) 한 번이면 된다. 전년 대비 증감률·매출 대비 비율은 "
                     "changes 에 이미 있으니 다시 계산하지 마라.")}


_REVENUE = re.compile(r"영업수익|매출액|^(?:[ⅠI1]\.?)?매출$|수익\(매출액\)")


def _changes(merged: dict, order: list, years: list) -> str:
    rev = next((a for a in order if _REVENUE.search(a)), None)
    head = ["과목"] + [f"{b}/{a}" for a, b in zip(years, years[1:])] + ([f"{y} 매출비" for y in years] if rev else [])
    lines = ["\t".join(head)]
    for a in order:
        row = merged[a]
        cells = [a]
        for y0, y1 in zip(years, years[1:]):
            v0, v1 = row.get(y0), row.get(y1)
            if not isinstance(v0, (int, float)) or not isinstance(v1, (int, float)):
                cells.append("")
            elif v0 == 0 or (v0 < 0) != (v1 < 0) or abs(v0) * 20 < abs(v1):
                cells.append("n/m")
            else:
                cells.append(f"{(abs(v1) - abs(v0)) / abs(v0) * 100:+.1f}")
        if rev:
            for y in years:
                r, v = merged[rev].get(y), row.get(y)
                cells.append(f"{v / r * 100:.1f}" if isinstance(v, (int, float)) and isinstance(r, (int, float)) and r else "")
        lines.append("\t".join(cells))
    return "\n".join(lines)

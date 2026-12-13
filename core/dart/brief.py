from __future__ import annotations

import json
import contextvars
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

_FY = re.compile(r"\((\d{4})\.(\d{2})\)")
_NEWS_MUST = ["매출", "영업", "손실", "이익", "적자", "흑자", "실적", "투자", "비용", "수익"]


def _reports(keys, corp_code: str, consolidated: bool, years: int) -> tuple[dict, list]:
    from core.dart import opendart
    today = date.today()
    bgn = f"{today.year - years - 1}0101"
    picks: dict[int, tuple[int, str, str, str]] = {}
    seen = []
    for kw in ("사업보고서", "연결감사보고서" if consolidated else "감사보고서"):
        st: dict = {}
        hits = opendart.query_disclosures(keys, keyword=kw, corp_code=corp_code, bgn=bgn,
                                          end=today.strftime("%Y%m%d"), days=3650, recent=200, status_out=st) or []
        for h in hits:
            name = h.get("reportNm") or ""
            if kw == "감사보고서" and "연결" in name:
                continue
            m = _FY.search(name)
            rc = (re.search(r"rcpNo=(\d{14})", h.get("url") or "") or [None, ""])[1]
            if not m or not rc or m.group(2) != "12":
                continue
            fy = int(m.group(1))
            rank = (1 if kw == "사업보고서" else 0, h.get("date") or "")
            seen.append({"fy": fy, "rcpno": rc, "report": name, "date": h.get("date")})
            if fy not in picks or rank > picks[fy][:2]:
                picks[fy] = (*rank, rc, name)
    return {fy: (v[2], v[3]) for fy, v in picks.items()}, seen


def build(company: str, workspace, env=None, years: int = 5, kind: str = "손익계산서",
          consolidated: bool = False, news: bool = True, news_queries: list[str] | None = None) -> dict:
    from core.dart import corpcode, statements
    from core.dart.tools import _get_api_key, _get_api_keys, _kd_home
    from core import news as _news
    ws = Path(workspace)
    years = max(1, min(10, int(years or 5)))
    q = str(company or "").strip()
    if re.fullmatch(r"\d{8}", q):
        corp = {"corp_code": q, "corp_name": q, "stock_code": ""}
        hits = corpcode.search(_kd_home() / "cache", q, api_key=_get_api_key(env), limit=1) or []
        corp = hits[0] if hits else corp
    else:
        hits = corpcode.search(_kd_home() / "cache", q, api_key=_get_api_key(env), limit=10) or []
        exact = [h for h in hits if h.get("corp_name") == q]
        if not hits:
            return {"ok": False, "reason": f"'{q}' 회사를 찾지 못함"}
        if not exact and len(hits) > 1:
            return {"ok": False, "reason": "회사 이름이 여럿과 맞는다 — corp_code 로 다시 부른다",
                    "candidates": [{k: h.get(k) for k in ("corp_code", "corp_name", "stock_code")} for h in hits]}
        corp = (exact or hits)[0]
    keys = _get_api_keys(env)
    if not keys:
        return {"ok": False, "reason": "DART API 키가 없다(환경설정)"}
    name, code = corp.get("corp_name") or q, corp["corp_code"]
    by_fy, _ = _reports(keys, code, consolidated, years)
    if not by_fy:
        return {"ok": False, "company": {"corp_code": code, "corp_name": name},
                "reason": f"최근 {years + 1}년 안에 12월 결산 사업보고서·{'연결' if consolidated else ''}감사보고서가 DART 에 없다"}
    want = list(range(max(by_fy) - years + 1, max(by_fy) + 1)) if by_fy else []
    docs = sorted({fy for fy in by_fy if want and fy >= want[0]}, reverse=True)
    rcpnos = [by_fy[fy][0] for fy in docs]
    with ThreadPoolExecutor(max(1, min(4, len(rcpnos)))) as ex:
        from core.dart import document as D
        list(ex.map(lambda rc: contextvars.copy_context().run(_quiet, D.fetch_xml, rc, ws, env), rcpnos))
    table = statements.collect(rcpnos, ws, env, kind=kind, consolidated=consolidated,
                               out=f"{name}_{'연결' if consolidated else '별도'}_{kind}_{years}개년.csv",
                               only_years=want) if rcpnos else {"ok": False, "missing": [], "years": []}
    got = [int(y) for y in table.get("years") or [] if str(y).isdigit()]
    if table.get('unsupported_units'):
        return {**table, 'company': {'corp_code': code, 'corp_name': name}}
    no_data = [y for y in want if y not in got]
    if table.get("ok") and no_data:
        _add_blank_years(ws / table["file"], no_data)
    evidence_file = ""
    if table.get("ok"):
        evidence_file = _export_evidence(ws, rcpnos)
    articles = {}
    if news:
        qs = news_queries or [f"{name} 매출", f"{name} 영업손실", f"{name} 실적", f"{name} 투자 유치"] + \
            [f"{name} {y} 매출" for y in (got or want)[-4:]]
        articles = _news.search(qs[:8], must=_NEWS_MUST, display=30, limit=40)
    out = {
        "ok": bool(table.get("ok")),
        "company": {"corp_code": code, "corp_name": name, "stock_code": corp.get("stock_code") or ""},
        "reports": [{"fy": fy, "rcpno": by_fy[fy][0], "report": by_fy[fy][1]} for fy in sorted(by_fy)],
        "years_requested": [str(y) for y in want] or None,
        "years_with_data": [str(y) for y in got],
        "years_no_data": [str(y) for y in no_data],
        "no_data_reason": (f"DART 공시 목록(고유번호 {code}, {date.today().year - years - 1}년~오늘, 사업보고서·"
                           f"{'연결' if consolidated else ''}감사보고서, 12월 결산)에 {', '.join(map(str, no_data))} 회계연도 보고서가 없다"
                           + (" — 비상장사는 외부감사 대상이 된 해부터 감사보고서가 공시된다" if not corp.get("stock_code") else "")
                           + f". 확인한 보고서: {', '.join(f'{fy}={by_fy[fy][0]}' for fy in sorted(by_fy))}") if no_data else "",
        "restated": table.get("restated") or [],
        "file": table.get("file", ""), "unit": table.get("unit", ""),
        "table": table.get("table", ""), "changes": table.get("changes", ""),
        "sources": table.get("sources", []), "missing": table.get("missing", []),
        "evidence_file": evidence_file,
        "summary_md": _summary_md(ws / table["file"], table.get("unit", ""), kind) if table.get("ok") else "",
        "top_changes": _top_changes_by_year(ws, table, by_fy, consolidated, kind, env) if table.get("ok") else [],
        "company_view": _company_view(ws, by_fy, kind, env) if table.get("ok") else [],
        "articles_md": _articles_md((articles or {}).get("items") or []),
        "news": {k: articles.get(k) for k in ("matched", "items", "errors")} if articles else None,
        "next": ("표·증감률·근거 파일·기사 목록이 모두 준비됐다. 다시 조회·계산·단위 변환·파일 작성을 하지 말고 바로 답변을 써라: "
                 "① summary_md 표를 그대로 싣는다(백만원·자료 없는 해 열·전년 대비 증감률 포함, 구조 메모가 있으면 함께) "
                 "② 세부 과목은 CSV·changes 에서 필요한 것만. 변동 원인은 해마다 top_changes(그해 원문의 주석 번호·위치·요지)와 "
                 "company_view(회사 설명)로 — 더 필요하면 그 위치를 dart_get_document(code, offset)로 바로 읽는다. "
                 "restated(재작성)·no_data_reason(자료 없는 해 근거)은 그대로 답변에 밝힌다 ③ 항목 변화마다 articles_md 의 기사를 제목·매체·날짜·링크째 연결"
                 "(요약은 사실로 단정하지 않음) ④ 출처 접수번호와 자료 없는 해의 근거. "
                 "원인 설명에 원문 주석이 꼭 필요할 때만 dart_get_document 를 find 로 한두 번 쓴다."),
    }
    return _fit(out, ws, name)


INLINE = 7600


def _fit(out: dict, ws: Path, name: str) -> dict:
    if out.get("changes"):
        (ws / f"{name}_증감률.tsv").write_text(out["changes"], encoding="utf-8")
        out["changes_file"] = f"{name}_증감률.tsv"
    if out.get("news") and out["news"].get("items"):
        import csv
        with (ws / f"{name}_기사목록.csv").open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["날짜", "언론사", "제목", "링크", "요약"])
            for i in out["news"]["items"]:
                w.writerow([i.get("date"), i.get("outlet"), i.get("title"), i.get("link"), i.get("summary")])
        out["news_file"] = f"{name}_기사목록.csv"
    out.pop("table", None)
    out["news"] = {"matched": (out.get("news") or {}).get("matched"), "errors": (out.get("news") or {}).get("errors")}
    lines = (out.get("changes") or "").splitlines()
    arts = (out.get("articles_md") or "").splitlines()
    keep_c, keep_a = min(len(lines), 30), min(len(arts), 20)
    while True:
        out["changes"] = "\n".join(lines[:keep_c]) + (f"\n… 전체는 {out.get('changes_file')}" if keep_c < len(lines) else "")
        out["articles_md"] = "\n".join(arts[:keep_a]) + (f"\n… 전체는 {out.get('news_file')}" if keep_a < len(arts) else "")
        if len(json.dumps(out, ensure_ascii=False)) <= INLINE:
            return out
        if keep_c <= 8 and keep_a <= 5:
            for c in out.get("company_view") or []:
                c["text"] = c["text"][:260]
            for t in out.get("top_changes") or []:
                for it in t.get("items") or []:
                    for n in it.get("notes") or []:
                        n["excerpt"] = n.get("excerpt", "")[:120]
            while len(json.dumps(out, ensure_ascii=False)) > INLINE and len(out.get("company_view") or []) > 1:
                out["company_view"].pop()
            return out
        if keep_c > 8:
            keep_c -= 4
        if keep_a > 5:
            keep_a -= 3


def _quiet(fn, *a):
    try:
        return fn(*a)
    except Exception:
        return None


def _add_blank_years(path: Path, years: list[int]) -> None:
    import csv
    with path.open(encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    if not rows:
        return
    head = rows[0]
    yrs = [c for c in head[1:-1]]
    allyrs = sorted(set(yrs) | {str(y) for y in years})
    idx = {y: head.index(y) for y in yrs}
    out = [["과목"] + allyrs + [head[-1]]]
    for r in rows[1:]:
        out.append([r[0]] + [r[idx[y]] if y in idx else "자료 없음" for y in allyrs] + [r[-1]])
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows(out)


def _export_evidence(ws: Path, rcpnos: list[str]) -> str:
    from core import evidence as ev
    from core.fsatomic import write_text
    rows, seen = [], set()
    for rc in rcpnos:
        for r in ev.query(receipt=rc, limit=200):
            if r["id"] in seen:
                continue
            seen.add(r["id"])
            rows.append({k: r.get(k, "") for k in ("receipt", "issuer", "field", "value", "unit", "period",
                                                    "locator", "status", "source_id", "observed")})
    write_text(ws / "근거.json", json.dumps({"facts": rows, "note": "재무제표 표에서 저장한 값과 원문 행 위치 그대로. 의미 검증은 별도."},
                                           ensure_ascii=False, indent=1))
    return "근거.json"


_P = r"^(?:[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩIVX0-9]+\.)?"
_KEY_ROWS = [("매출", _P + r"(?:매출액|영업수익|매출|수익\(매출액\))$"), ("매출원가", _P + r"매출원가$"),
             ("매출총이익", _P + r"매출총(?:이익|손실)(?:\(손실\))?$"), ("판매비와관리비", _P + r"판매비와관리비$"),
             ("영업비용", _P + r"영업비용$"), ("영업손익", _P + r"영업(?:이익|손실)(?:\(손실\))?$"),
             ("법인세비용차감전손익", _P + r"법인세비용차감전(?:순)?(?:이익|손실)(?:\(손실\))?$"),
             ("당기순손익", _P + r"당기순(?:이익|손실)(?:\(손실\))?$")]
_KEY_BY_KIND = {
    "손익계산서": _KEY_ROWS,
    "재무상태표": [("유동자산", _P + r"유동자산$"), ("비유동자산", _P + r"비유동자산$"), ("자산총계", _P + r"자산총계$"),
               ("유동부채", _P + r"유동부채$"), ("비유동부채", _P + r"비유동부채$"), ("부채총계", _P + r"부채총계$"),
               ("자본금", _P + r"자본금$"), ("이익잉여금(결손금)", _P + r"(?:이익잉여금|결손금|미처리결손금)(?:\(결손금\))?$"),
               ("자본총계", _P + r"자본총계$")],
    "현금흐름표": [("영업활동현금흐름", r"영업활동"), ("투자활동현금흐름", r"투자활동"), ("재무활동현금흐름", r"재무활동"),
               ("현금의 증감", r"현금및현금성자산의\s*(?:순)?(?:증가|감소|증감)"), ("기말 현금", r"기말(?:의)?\s*현금")],
}


def _summary_md(path: Path, unit: str, kind: str = "손익계산서") -> str:
    import csv
    with path.open(encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    if len(rows) < 2:
        return ""
    head, body = rows[0], rows[1:]
    years = head[1:-1]
    from core.dart.statements import unit_factor
    factor = unit_factor(unit)
    if factor is None:
        raise ValueError(f'단위·통화를 확인할 수 없습니다: {unit or "미표기"}')
    div = 1_000_000 / factor
    def num(v):
        try:
            return float(v)
        except ValueError:
            return None
    picked, used = [], set()
    for label, pat in _KEY_BY_KIND.get(kind, _KEY_ROWS):
        hits = [r for r in body if re.search(pat, r[0]) and id(r) not in used]
        if not hits:
            continue
        used.update(id(r) for r in hits)
        if kind == "손익계산서" and (label.endswith("손익") or label == "매출총이익"):
            merged = [hits[0][0] if len(hits) == 1 else " / ".join(r[0] for r in hits)]
            for k in range(1, len(head) - 1):
                v = None
                for r in hits:
                    x = num(r[k])
                    if x is not None:
                        loss_only = "손실" in r[0] and "이익" not in r[0]
                        v = -abs(x) if loss_only and x > 0 else x
                        break
                merged.append(v if v is not None else next((r[k] for r in hits if r[k]), ""))
            picked.append((label, merged + [""]))
        else:
            picked.append((label, hits[0]))
    lines = ["| 항목(백만원) | " + " | ".join(years) + " |", "|---" * (len(years) + 1) + "|"]
    for label, r in picked:
        cells = [(f"{num(v) / div:,.0f}" if num(v) is not None else str(v)) for v in r[1:-1]]
        lines.append(f"| {label} ({r[0]}) | " + " | ".join(cells) + " |")
    lines.append("| **전년 대비 증감률** | " + " | ".join([""] * len(years)) + " |")
    for label, r in picked:
        vals = [num(v) if not isinstance(v, (int, float)) else float(v) for v in r[1:-1]]
        out = [""]
        for a, b in zip(vals, vals[1:]):
            if a is None or b is None:
                out.append("")
            elif a == 0 or (a < 0) != (b < 0) or abs(a) * 20 < abs(b):
                out.append("n/m")
            else:
                out.append(f"{(abs(b) - abs(a)) / abs(a) * 100:+.1f}%")
        lines.append(f"| {label} | " + " | ".join(out) + " |")
    lines.append("| **전년 대비 증감액(백만원)** | " + " | ".join([""] * len(years)) + " |")
    for label, r in picked:
        vals = [num(v) if not isinstance(v, (int, float)) else float(v) for v in r[1:-1]]
        out = [""] + [("" if a is None or b is None else f"{(b - a) / div:+,.0f}") for a, b in zip(vals, vals[1:])]
        lines.append(f"| {label} | " + " | ".join(out) + " |")
    names = {l for l, _ in picked}
    memo = ""
    if kind == "손익계산서" and "영업비용" in names and not ({"매출원가", "판매비와관리비"} & names):
        memo = ("\n\n구조 메모: 이 회사 손익계산서는 매출원가·판매비와관리비를 나누지 않고 '영업비용' 한 줄로 적는 "
                "영업수익-영업비용 구조다(그래서 매출원가·판관비 행이 없다).")
    loss = ("\n\n손익 행은 이익 +, 손실 −. 증감률은 손실끼리는 크기 기준(손실 +x% = 손실이 커짐), "
            "0·흑자↔적자 전환·아주 작은 기준값은 n/m." if kind == "손익계산서" else
            "\n\n증감률: 0·부호 전환·아주 작은 기준값은 n/m. 음수 행은 크기 기준.")
    return "\n".join(lines) + memo + loss


def _articles_md(items: list) -> str:
    return "\n".join(f"- {i.get('date', '')} · {i.get('outlet', '')} · [{i.get('title', '')}]({i.get('link', '')})"
                     for i in items)


_NOTE_HEAD = __import__("re").compile(r"(?m)^\s*(\d{1,2})\.\s+([^\n|]{2,60})$")


def _top_changes_by_year(ws: Path, table: dict, by_fy: dict, consolidated: bool, kind: str, env=None) -> list:
    import csv
    try:
        with (ws / table["file"]).open(encoding="utf-8-sig") as f:
            head = next(csv.reader(f))
        years = [y for y in head[1:-1] if y.isdigit()]
    except Exception:
        return []
    out = []
    for y0, y1 in list(zip(years, years[1:]))[-3:][::-1]:
        rc = (by_fy.get(int(y1)) or [None])[0]
        if not rc:
            continue
        items = _top_changes(ws, table, rc, consolidated, kind, env, n=4 if y1 == years[-1] else 3, pair=(y0, y1))
        out.append({"year": y1, "rcpno": rc, "items": items})
    return out


def _company_view(ws: Path, by_fy: dict, kind: str, env=None) -> list:
    from core.dart import document as D
    out = []
    for fy in sorted(by_fy, reverse=True)[:3]:
        rc, name = by_fy[fy]
        if "사업보고서" not in name:
            continue
        try:
            a = D.analyze(rc, ws, env)
            txt = a.pop("_txt")
            sec = D.find_section(a["sections"], code="D-0-4-3-0") or D.find_section(a["sections"], code="D-0-4-0-0")
            if not sec:
                continue
            seg = txt[sec["offset"]:sec["offset"] + sec["chars"]]
            key = (r"(?:자산|부채|자본)(?:총계)?(?:은|는|이|가)?[^|\n]{0,80}(?:증가|감소)" if kind == "재무상태표"
                   else r"(?:매출|영업수익|영업이익|영업손실)(?:은|는|이|가)?[^|\n]{0,80}(?:증가|감소)")
            for m in re.finditer(r"(?m)^[^|\n]{20,}$", seg):
                if re.search(key, m.group(0)):
                    body = " ".join(x for x in seg[m.start():m.start() + 1500].splitlines() if " | " not in x and x.strip())
                    out.append({"year": str(fy), "rcpno": rc, "code": sec["code"], "offset": m.start(), "text": body[:500]})
                    break
        except Exception:
            continue
    return out


def _top_changes(ws: Path, table: dict, rcpno: str, consolidated: bool, kind: str, env=None, n: int = 6,
                 pair: tuple | None = None) -> list:
    import csv
    from core.dart import document as D, statements as st
    try:
        with (ws / table["file"]).open(encoding="utf-8-sig") as f:
            rows = list(csv.reader(f))
        years = [y for y in rows[0][1:-1] if y.isdigit()]
        if len(years) < 2:
            return []
        y0, y1 = pair or (years[-2], years[-1])
        i0, i1 = rows[0].index(y0), rows[0].index(y1)

        def num(v):
            try:
                return float(v)
            except ValueError:
                return None
        cand = []
        for r in rows[1:]:
            a, b = num(r[i0]), num(r[i1])
            if a is None or b is None or re.search(r"총계|합계|소유주지분|^(?:[ⅠⅡⅢⅣⅤ]+\.)?(?:유동|비유동)?(?:자산|부채|자본)$", r[0]):
                continue
            cand.append((abs(b - a), r[0], a, b))
        cand.sort(reverse=True)
        a_doc = D.analyze(rcpno, ws, env)
        txt = a_doc.pop("_txt")
        want = "연결" if consolidated else ""
        secs = [x for x in a_doc["sections"] if "주석" in x["title"] and ((want in x["title"]) if want else "연결" not in x["title"])]
        sec = max(secs, key=lambda x: x["chars"]) if secs else None
        heads = {}
        if sec:
            seg = txt[sec["offset"]:sec["offset"] + sec["chars"]]
            for m in _NOTE_HEAD.finditer(seg):
                heads.setdefault(int(m.group(1)), (m.group(2).strip(), m.start()))
        parsed = st.parse(open(ws / "원문" / f"{rcpno}.xml", encoding="utf-8", errors="replace").read(), kind, consolidated) \
            if (ws / "원문" / f"{rcpno}.xml").is_file() else None
        notes_of = {r["account"]: r.get("notes") or [] for r in (parsed or {}).get("rows", [])}
        out = []
        for diff, acc, a, b in cand[:n]:
            seg0 = txt[sec["offset"]:sec["offset"] + sec["chars"]] if sec else ""
            notes = [{"no": k, "title": heads[k][0], "code": sec["code"] or sec["title"], "offset": heads[k][1],
                      "excerpt": re.sub(r"\s+", " ", seg0[heads[k][1]:heads[k][1] + 260])}
                     for k in notes_of.get(acc, []) if k in heads][:2]
            out.append({"account": acc, "from": f"{y0} {a:,.0f}", "to": f"{y1} {b:,.0f}", "change": f"{b - a:+,.0f}",
                        "notes": notes})
        return out
    except Exception:
        return []

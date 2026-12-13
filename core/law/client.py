from __future__ import annotations

import hashlib
import html
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DRF = "https://www.law.go.kr/DRF"
UA = "Mozilla/5.0 (compatible; kindart/1.0)"
CACHE_DAYS = {"article": 7, "search": 1, "toc": 7}
SITE = "https://www.law.go.kr/법령/"


class LawError(RuntimeError):
    def __init__(self, msg: str, code: str = ""):
        super().__init__(msg)
        self.code = code


def _own_id() -> str:
    try:
        from core import settings_store as ss
        return str((ss.load_secrets() or {}).get("law_oc") or "").strip()
    except Exception:
        return ""


def _cache_dir() -> Path:
    from core.config import home
    d = home() / "cache" / "law"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _cache_get(kind: str, key: str):
    p = _cache_dir() / (kind + "_" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:20] + ".json")
    if p.is_file() and time.time() - p.stat().st_mtime < CACHE_DAYS[kind] * 86400:
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None


def _cache_put(kind: str, key: str, data) -> None:
    p = _cache_dir() / (kind + "_" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:20] + ".json")
    from core.fsatomic import write_text
    write_text(p, json.dumps(data, ensure_ascii=False))


def _direct(endpoint: str, params: dict, oc: str) -> dict:
    q = urllib.parse.urlencode({"OC": oc, "type": "JSON", **params})
    req = urllib.request.Request(f"{DRF}/{endpoint}?{q}", headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read().decode("utf-8", "replace")
    try:
        return json.loads(raw)
    except ValueError:
        raise LawError("국가법령정보센터가 결과 대신 안내를 돌려주었습니다(ID 승인 여부를 확인하세요): "
                       + re.sub(r"<[^>]+>", " ", raw)[:160].strip(), "denied")


NO_ID = ("법령 ID 가 없습니다. 환경설정 › 연결 › 법령 조회에 본인 법령 ID 를 넣으세요"
         "(open.law.go.kr 에서 무료 신청).")


def call(endpoint: str, params: dict) -> tuple[dict, str]:
    oc = _own_id()
    if not oc:
        raise LawError(NO_ID, "no_id")
    return _direct(endpoint, params, oc), "본인 ID"


def jo_code(article: str) -> str:
    s = str(article or "").replace(" ", "")
    m = re.match(r"^(?:제)?(\d{1,4})(?:조)?(?:의(\d{1,2}))?(?:조)?$", s)
    if not m:
        raise LawError(f"조문 번호를 알아볼 수 없습니다: {article!r} (예: 제341조의4, 343)", "article")
    return f"{int(m.group(1)):04d}{int(m.group(2) or 0):02d}"


def jo_label(code: str) -> str:
    n, b = int(code[:4]), int(code[4:])
    return f"제{n}조" + (f"의{b}" if b else "")


def art_label(article: str) -> str:
    s = str(article or "").replace(" ", "")
    m = re.match(r"^(?:제)?(\d{1,4})-(\d{1,3})(?:조)?(?:의(\d{1,2}))?(?:조)?$", s)
    if m:
        return f"제{int(m.group(1))}-{int(m.group(2))}조" + (f"의{int(m.group(3))}" if m.group(3) else "")
    return jo_label(jo_code(s))


def _as_list(v):
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def _search_one(q: str, target: str) -> tuple[list[dict], str]:
    hit = _cache_get("search", f"{target}:{q}")
    route = "저장본"
    if hit is None:
        hit, route = call("lawSearch.do", {"target": target, "query": q, "display": 100})
        _cache_put("search", f"{target}:{q}", hit)
    rows = []
    if target == "law":
        for x in _as_list((hit.get("LawSearch") or {}).get("law")):
            rows.append({"type": "law", "kind": x.get("법령구분명") or "법령", "name": x.get("법령명한글"),
                         "law_id": x.get("법령ID"), "mst": x.get("법령일련번호"),
                         "effective": x.get("시행일자"), "promulgated": x.get("공포일자"),
                         "status": x.get("현행연혁코드")})
    else:
        for x in _as_list((hit.get("AdmRulSearch") or {}).get("admrul")):
            if x.get("현행연혁구분") not in (None, "", "현행"):
                continue
            rows.append({"type": "admrul", "kind": x.get("행정규칙종류") or "행정규칙", "name": x.get("행정규칙명"),
                         "law_id": x.get("행정규칙ID"), "serial": x.get("행정규칙일련번호"),
                         "effective": x.get("시행일자"), "promulgated": x.get("발령일자"),
                         "agency": x.get("소관부처명"), "status": "현행"})
    return rows, route


KINDS = {"법령": ("law",), "행정규칙": ("admrul",), "전체": ("law", "admrul")}


def search(query: str, limit: int = 10, kind: str = "법령") -> dict:
    q = str(query or "").strip()
    if not q:
        raise LawError("query 가 비었습니다", "args")
    targets = KINDS.get(str(kind or "법령").strip(), ("law",))
    rows, routes = [], set()
    try:
        for t in targets:
            got, route = _search_one(q, t)
            rows += got
            routes.add(route)
    except LawError as e:
        key = q.replace(" ", "")
        rows = [{"type": x.get("type") or "law", "name": x["law"], "law_id": x["law_id"], "mst": x.get("mst"),
                 "serial": x.get("serial"), "effective": x.get("effective"), "promulgated": x.get("promulgated"),
                 "kind": x.get("kind") or "", "status": "기본 탑재본", "fetched": x.get("fetched")}
                for x in _bundled_index() if key in str(x.get("law", "")).replace(" ", "")]
        if not rows:
            raise
        return {"query": q, "route": "기본 탑재본", "total": len(rows), "laws": rows,
                "note": f"실시간 검색이 막혀 기본 탑재 법령에서 찾았다({e})"}
    key = q.replace(" ", "")
    rows.sort(key=lambda r: (str(r["name"]).replace(" ", "") != key,
                             not str(r["name"]).replace(" ", "").startswith(key), len(str(r["name"]))))
    return {"query": q, "kind": kind, "route": " · ".join(sorted(routes)), "total": len(rows),
            "laws": rows[:max(1, min(int(limit or 10), 30))]}


def _bundled_index() -> list[dict]:
    try:
        from core.dart.listed import ROOT
        p = ROOT / "data" / "reference" / "law" / "index.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else []
    except Exception:
        return []


def resolve(law: str) -> dict:
    s = str(law or "").strip()
    if re.fullmatch(r"\d{6}", s):
        hit = next((x for x in _bundled_index() if x.get("law_id") == s), None)
        if not hit:
            raise LawError(f"법령ID {s} 는 이름으로 다시 주세요(law_search 결과의 name)", "args")
        s = hit["law"]
    key = s.replace(" ", "")
    res = search(s, 30, "법령")
    exact = [r for r in res["laws"] if str(r["name"]).replace(" ", "") == key]
    if not exact:
        res2 = search(s, 30, "행정규칙")
        exact = [r for r in res2["laws"] if str(r["name"]).replace(" ", "") == key]
        if not exact:
            names = ", ".join(str(r["name"]) for r in (res["laws"] + res2["laws"])[:8])
            raise LawError(f"'{s}' 와 이름이 같은 법령·행정규칙이 없습니다. 비슷한 것: {names}", "notfound")
    e = exact[0]
    return {"type": e.get("type") or "law", "law_id": e["law_id"], "name": e["name"], "mst": e.get("mst"),
            "serial": e.get("serial"), "efYd": e["effective"], "kind": e.get("kind") or ""}


def _current(params: dict, r: dict) -> dict:
    return {"target": "eflaw", "MST": r["mst"], "efYd": r["efYd"], **params}


def _flatten(unit: dict) -> str:
    lines = [str(unit.get("조문내용") or "").strip()]
    for h in _as_list(unit.get("항")):
        if isinstance(h, dict):
            t = str(h.get("항내용") or "").strip()
            if t:
                lines.append(t)
            for ho in _as_list(h.get("호")):
                if isinstance(ho, dict):
                    lines.append("  " + str(ho.get("호내용") or "").strip())
                    for mk in _as_list(ho.get("목")):
                        if isinstance(mk, dict):
                            lines.append("    " + str(mk.get("목내용") or "").strip())
    note = str(unit.get("조문참고자료") or "").strip()
    if note:
        lines.append(note)
    return "\n".join(x for x in lines if x.strip())


def _bundled(law: str) -> dict | None:
    key = str(law or "").replace(" ", "")
    for x in _bundled_index():
        if key in (str(x.get("law", "")).replace(" ", ""), x.get("law_id")):
            try:
                from core.dart.listed import ROOT
                return json.loads((ROOT / "data" / "reference" / "law" / x["file"]).read_text(encoding="utf-8"))
            except Exception:
                return None
    return None


def _bundled_note(b: dict) -> str:
    return (f"실시간 조회가 막혀 기본 탑재본으로 답했다(받은 날 {b.get('fetched', '?')}, 시행 {b.get('effective', '?')}). "
            "그 뒤 개정이 있었을 수 있으니 답에 기준일을 밝혀라.")


def article(law: str, articles) -> dict:
    try:
        return _article_live(law, articles)
    except LawError as e:
        if e.code in ("args", "article", "notfound"):
            raise
        b = _bundled(law)
        if not b:
            raise
        arts = articles if isinstance(articles, list) else [a for a in re.split(r"[,\s]+", str(articles or "")) if a]
        want = {art_label(a) for a in arts[:10]}
        got = {a["article"]: a for a in b["articles"]}
        out = [({**got[w], "found": True} if w in got else {"article": w, "found": False}) for w in sorted(want)]
        return {"law": b["law"], "law_id": b["law_id"], "effective": b["effective"], "promulgated": b.get("promulgated"),
                "scheduled": b.get("scheduled") or "", "source": f"국가법령정보센터 {b['law']} (시행 {b['effective']}, 기본 탑재본)",
                "url": SITE + urllib.parse.quote(b["law"]), "route": "기본 탑재본", "note": _bundled_note(b),
                "live_error": str(e), "articles": out}


def _article_live(law: str, articles) -> dict:
    arts = articles if isinstance(articles, list) else [a for a in re.split(r"[,\s]+", str(articles or "")) if a]
    if not arts:
        raise LawError("articles 가 비었습니다(예: 제341조의4)", "args")
    r = resolve(law)
    if r.get("type") == "admrul":
        full = _full(r)
        got = {a["article"]: a for a in full["articles"]}
        out = []
        for a in arts[:10]:
            lab = art_label(a)
            out.append({**got[lab], "found": True} if lab in got else {"article": lab, "found": False})
        return {"law": full["law"], "law_id": r["law_id"], "kind": r.get("kind"), "effective": full["effective"],
                "promulgated": full.get("promulgated"),
                "source": f"국가법령정보센터 {full['law']} ({r.get('kind') or '행정규칙'}, 시행 {full['effective']})",
                "url": "https://www.law.go.kr/행정규칙/" + urllib.parse.quote(full["law"]),
                "route": full.get("_route", "저장본"), "articles": out}
    out, base, routes = [], {}, set()
    for a in arts[:10]:
        code = jo_code(a)
        key = f"{r['law_id']}:{r['efYd']}:{code}"
        data = _cache_get("article", key)
        if data is None:
            data, route = call("lawService.do", _current({"JO": code}, r))
            _cache_put("article", key, data)
        else:
            route = "저장본"
        routes.add(route)
        body = data.get("법령") or {}
        base = body.get("기본정보") or base
        units = [u for u in _as_list((body.get("조문") or {}).get("조문단위"))
                 if isinstance(u, dict) and u.get("조문여부") == "조문"]
        if not units:
            out.append({"article": jo_label(code), "found": False})
            continue
        u = units[0]
        out.append({"article": jo_label(code), "found": True, "title": u.get("조문제목"),
                    "effective": u.get("조문시행일자"), "text": _flatten(u)})
    name = r["name"] or base.get("법령명_한글") or ""
    return {"law": name, "law_id": r["law_id"], "effective": base.get("시행일자"),
            "promulgated": base.get("공포일자"), "revision": base.get("제개정구분"),
            "source": f"국가법령정보센터 {name} (시행 {base.get('시행일자', '?')})",
            "url": SITE + urllib.parse.quote(name) if name else "",
            "route": " · ".join(sorted(routes)), "articles": out}


def _scheduled(r: dict) -> str:
    try:
        d, _ = call("lawService.do", {"target": "law", "ID": r["law_id"], "JO": "000100"})
        later = str(((d.get("법령") or {}).get("기본정보") or {}).get("시행일자") or "")
        return later if later > str(r["efYd"] or "") else ""
    except LawError:
        return ""


ADM_HEAD = re.compile(r"(제\d+(?:-\d+)?조(?:의\d+)?)\(([^()]{1,60})\)")


def _split_admrul(text: str) -> list[dict]:
    heads = list(ADM_HEAD.finditer(text))
    out = []
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        body = text[m.start():end].strip()
        body = re.sub(r"\s*제\d+(?:장|절|관)\s+\S{1,30}\s*$", "", body)
        out.append({"article": m.group(1), "title": m.group(2), "text": body})
    return out


def _full_admrul(r: dict) -> dict:
    key = f"adm:{r['law_id']}:{r['efYd']}"
    data = _cache_get("toc", key)
    if data is not None:
        return data
    raw, route = call("lawService.do", {"target": "admrul", "ID": r["serial"]})
    body = raw.get("AdmRulService") or {}
    base = body.get("행정규칙기본정보") or {}
    c = body.get("조문내용")
    text = "\n".join(map(str, c)) if isinstance(c, list) else str(c or "")
    eff = base.get("시행일자") or r["efYd"]
    arts = [{**a, "effective": eff} for a in _split_admrul(text)]
    data = {"type": "admrul", "law": base.get("행정규칙명") or r.get("name") or "", "law_id": r["law_id"],
            "serial": r["serial"], "kind": base.get("행정규칙종류") or r.get("kind"), "effective": eff,
            "promulgated": base.get("발령일자"), "agency": base.get("소관부처명"), "scheduled": "",
            "articles": arts}
    _cache_put("toc", key, data)
    return {**data, "_route": route}


def _full(r: dict) -> dict:
    if r.get("type") == "admrul":
        return _full_admrul(r)
    law_id = r["law_id"]
    data = _cache_get("toc", f"{law_id}:{r['efYd']}")
    if data is not None:
        return data
    raw, _route = call("lawService.do", _current({}, r))
    body = raw.get("법령") or {}
    base = body.get("기본정보") or {}
    arts = []
    for u in _as_list((body.get("조문") or {}).get("조문단위")):
        if not isinstance(u, dict) or u.get("조문여부") != "조문":
            continue
        n, b = int(u.get("조문번호") or 0), int(u.get("조문가지번호") or 0)
        arts.append({"article": f"제{n}조" + (f"의{b}" if b else ""), "title": u.get("조문제목") or "",
                     "effective": u.get("조문시행일자"), "text": _flatten(u)})
    data = {"law": base.get("법령명_한글") or r.get("name") or "", "law_id": law_id, "mst": r["mst"],
            "effective": base.get("시행일자") or r["efYd"], "promulgated": base.get("공포일자"),
            "scheduled": _scheduled(r), "articles": arts}
    _cache_put("toc", f"{law_id}:{r['efYd']}", data)
    return data


FIND_LIMIT = 15
FIND_BUDGET = 5_000


def find_articles(law: str, terms) -> dict:
    ts = terms if isinstance(terms, list) else [t for t in re.split(r"[|\n,]", str(terms or "")) if t.strip()]
    ts = [str(t).strip() for t in ts if str(t).strip()][:6]
    if not ts:
        raise LawError("find 가 비었습니다(예: 자기주식|소각)", "args")
    note = ""
    try:
        r = resolve(law)
        full = _full(r)
    except LawError as e:
        b = _bundled(law)
        if e.code in ("args", "notfound") or not b:
            raise
        r, full, note = {"law_id": b["law_id"], "name": b["law"]}, b, _bundled_note(b)
    rxs = [(t, re.compile(r"\s*".join(re.escape(c) for c in t.replace(" ", "")))) for t in ts]
    hits, used = [], 0
    total = 0
    for a in full["articles"]:
        blob = a["title"] + "\n" + a["text"]
        got = [t for t, rx in rxs if rx.search(blob)]
        if not got:
            continue
        total += 1
        if len(hits) >= FIND_LIMIT:
            continue
        m = None
        for t, rx in rxs:
            if t in got:
                m = rx.search(a["text"])
                if m:
                    break
        lo = max(0, (m.start() if m else 0) - 120)
        snip = a["text"][lo:lo + 360]
        if used + len(snip) > FIND_BUDGET:
            continue
        used += len(snip)
        hits.append({"article": a["article"], "title": a["title"], "effective": a["effective"],
                     "terms": got, "snippet": snip})
    return {"law": full["law"] or r["name"], "law_id": r["law_id"], "effective": full["effective"],
            "scheduled": full.get("scheduled") or "", "terms": ts, **({"route": "기본 탑재본", "note": note} if note else {}), "matched_articles": total, "shown": len(hits), "articles": hits,
            "hint": ("조문 전체는 law_article 로 번호를 주어 읽는다."
                     + (" 결과가 많아 일부만 보였다 — 말을 좁혀라." if len(hits) < total else ""))}


CASE_TARGETS = {"해석례": "expc", "판례": "prec"}


def cases(kind: str, query: str = "", case_id: str = "", limit: int = 10, where: str = "", offset: int = 0) -> dict:
    if str(kind or "").strip() == "세법해석":
        return _tax_cases(query, case_id, limit, where, offset)
    if str(kind or "").strip() == "조세심판":
        return _tribunal_cases(query, case_id, limit, where, offset)
    target = CASE_TARGETS.get(str(kind or "").strip())
    if not target:
        raise LawError("kind 는 해석례 · 판례 · 세법해석 · 조세심판 입니다", "args")
    if case_id:
        key = f"{target}:{case_id}"
        data = _cache_get("article", key)
        route = "저장본"
        if data is None:
            data, route = call("lawService.do", {"target": target, "ID": str(case_id)})
            _cache_put("article", key, data)
        body = next(iter(data.values()), {}) if isinstance(data, dict) and data else {}
        if not isinstance(body, dict):
            return {"kind": kind, "id": case_id, "found": False, "route": route,
                    "note": "이 건은 국가법령정보센터 API 로 본문을 주지 않는다(국세법령정보시스템 등 다른 출처). 목록의 사건명·링크로 확인하라."}
        keep = ("안건명", "안건번호", "질의기관명", "해석기관명", "해석일자", "질의요지", "회답", "이유",
                "사건명", "사건번호", "선고일자", "법원명", "판시사항", "판결요지", "참조조문", "참조판례", "판례내용")
        def _clean(v, cap):
            t = re.sub(r"<br\s*/?>", "\n", str(v), flags=re.I)
            t = re.sub(r"<[^>]+>", " ", t)
            return re.sub(r"[ \t]+", " ", t).strip()[:cap]
        out = {k: _clean(body[k], 6000 if k in ("이유", "판례내용") else 2000) for k in keep if body.get(k)}
        return {"kind": kind, "id": case_id, "found": True, "route": route, **out}
    q = str(query or "").strip()
    if not q:
        raise LawError("query 또는 id 가 필요합니다", "args")
    key = f"{target}:{q}"
    hit = _cache_get("search", key)
    route = "저장본"
    if hit is None:
        hit, route = call("lawSearch.do", {"target": target, "query": q, "display": 50})
        _cache_put("search", key, hit)
    box = next(iter(hit.values()), {}) if isinstance(hit, dict) and hit else {}
    rows = []
    for x in _as_list(box.get(target)):
        if target == "expc":
            rows.append({"id": x.get("법령해석례일련번호"), "title": x.get("안건명"), "no": x.get("안건번호"),
                         "date": x.get("회신일자"), "from": x.get("질의기관명"), "by": x.get("회신기관명")})
        else:
            rows.append({"id": x.get("판례일련번호"), "title": x.get("사건명"), "no": x.get("사건번호"),
                         "date": x.get("선고일자"), "court": x.get("법원명"), "source": x.get("데이터출처명")})
    return {"kind": kind, "query": q, "route": route, "total": int(box.get("totalCnt") or len(rows)),
            "items": rows[:max(1, min(int(limit or 10), 30))],
            "hint": "본문은 같은 도구에 id 를 주어 읽는다. 검색은 제목(안건명·사건명) 기준이라 짧은 핵심어가 잘 걸린다."}


TAX_TARGETS = (("ntsCgmExpc", "국세청"), ("moefCgmExpc", "재정경제부"))
TAXLAW = "https://taxlaw.nts.go.kr"
TAX_ACTION = "ASIQTB002PR01"
TAX_GAP = 1.0
TAX_FULL_CAP = 200_000
RESULT_BUDGET = 7200
_tax_lock = threading.Lock()
_tax_last = [0.0]


def _tax_link(dcm_id: str) -> str:
    return f"{TAXLAW}/qt/USEQTA002P.do?ntstDcmId={dcm_id}"


def _tax_text(v, cap: int) -> tuple[str, bool]:
    t = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</li>|</h\d>", "\n", str(v or ""))
    t = re.sub(r"(?i)</t[dh]>", " | ", t)
    t = html.unescape(re.sub(r"<[^>]+>", "", t)).replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", x).strip(" |") for x in t.splitlines()]
    out = "\n".join(x for x in lines if x)
    return out[:cap], len(out) > cap


TAX_OLD_YEARS = 10


def _this_year() -> int:
    return time.localtime().tm_year


def _is_old(day) -> bool:
    m = re.match(r"\s*(\d{4})", str(day or ""))
    return bool(m) and int(m.group(1)) <= _this_year() - TAX_OLD_YEARS


def _old_note(out: dict, key: str) -> dict:
    if _is_old(out.get(key)):
        out["주의"] = (f"{key} {out[key]}. 본문의 조문 번호는 당시 법령 기준이다. "
                       "인용할 때 날짜를 함께 적고, law_article 로 현행 조문을 확인해 대응 조문을 밝힌다.")
    return out


def _search_hint(q: str, total: int, rows: list, hint: str) -> str:
    newest = max((str(r.get("date") or "") for r in rows), default="")
    if len(q.split()) >= 2 and (total < 5 or _is_old(newest)):
        hint += " 검색어의 낱말이 모두 들어간 것만 걸린다. 결과가 적거나 오래된 것뿐이니 핵심 낱말 한두 개로 줄여 다시 찾는다."
    return hint


def _page(out: dict, key: str, offset=0) -> dict:
    text = str(out.get(key) or "")
    try:
        off = min(max(0, int(offset or 0)), len(text))
    except (TypeError, ValueError):
        off = 0
    if off:
        out = {k: out[k] for k in ("kind", "id", "found", "route", "link") if k in out}
    room = max(1000, RESULT_BUDGET - len(json.dumps({**out, key: ""}, ensure_ascii=False)))
    part = text[off:off + room]
    while part and len(json.dumps(part, ensure_ascii=False)) > room:
        part = part[:int(len(part) * 0.95)]
    if part or key in out:
        out[key] = part
    if off + len(part) < len(text):
        out[key + "_잘림"] = True
        out["next_offset"] = off + len(part)
        out["hint"] = (f"{key} 전체 {len(text)}자 중 {off + len(part)}자까지다. "
                       f"이어 읽으려면 같은 id 에 offset={off + len(part)} 을 준다.")
    return out


def _tax_fetch(dcm_id: str) -> dict:
    link = _tax_link(dcm_id)
    form = urllib.parse.urlencode({"actionId": TAX_ACTION,
                                   "paramData": json.dumps({"dcmDVO": {"ntstDcmId": dcm_id}})}).encode("ascii")
    req = urllib.request.Request(f"{TAXLAW}/action.do", data=form,
                                 headers={"User-Agent": UA, "Referer": link, "X-Requested-With": "XMLHttpRequest"})
    with _tax_lock:
        wait = TAX_GAP - (time.time() - _tax_last[0])
        if wait > 0:
            time.sleep(wait)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read().decode("utf-8", "replace")
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise LawError(f"국세법령정보시스템에서 본문을 받지 못했습니다({e}). 원문 링크: {link}", "taxlaw")
        finally:
            _tax_last[0] = time.time()
    try:
        d = json.loads(raw)
        box = ((d.get("data") or {}).get(TAX_ACTION)) if d.get("status") == "SUCCESS" else None
    except (ValueError, AttributeError):
        box = None
    if not isinstance(box, dict):
        raise LawError(f"국세법령정보시스템이 본문 대신 다른 응답을 돌려주었습니다. 원문 링크: {link}", "taxlaw")
    return box


def _tax_document(dcm_id: str, offset=0) -> dict:
    dcm_id = str(dcm_id or "").strip()
    if not re.fullmatch(r"\d{18}", dcm_id):
        raise LawError("세법해석 id 는 목록이 준 18자리 문서번호입니다", "args")
    key = f"taxlaw:{dcm_id}"
    out = _cache_get("article", key)
    if out is not None:
        return _page(_old_note({**out, "route": "저장본"}, "해석일자"), "본문", offset)
    box = _tax_fetch(dcm_id)
    doc = box.get("dcmDVO")
    link = _tax_link(dcm_id)
    if not isinstance(doc, dict):
        return {"kind": "세법해석", "id": dcm_id, "found": False, "route": "국세법령정보시스템", "link": link,
                "note": "국세법령정보시스템에 이 문서번호의 글이 없다. 목록에서 다시 찾아라."}
    full = ""
    for f in _as_list(box.get("dcmHwpEditorDVOList")):
        if isinstance(f, dict) and f.get("dcmFleTy") == "html" and isinstance(f.get("dcmFleByte"), str):
            full = _tax_text(f["dcmFleByte"], TAX_FULL_CAP)[0]
            break
    day = str(doc.get("ntstDcmRgtDt") or "")
    reply = _tax_text(doc.get("ntstDcmRplyCntn"), 100)[0]
    out = {"kind": "세법해석", "id": dcm_id, "found": True, "link": link,
           "안건명": _tax_text(doc.get("ntstDcmTtl"), 500)[0],
           "문서번호": _tax_text(doc.get("ntstDcmDscmCntn"), 200)[0]
                       + (f"[{reply}]" if reply else ""),
           "해석일자": f"{day[:4]}-{day[4:6]}-{day[6:8]}" if re.fullmatch(r"\d{8}", day) else day,
           "요지": _tax_text(doc.get("ntstDcmGistCntn"), 1500)[0],
           "회신": _tax_text(doc.get("ntstDcmCntn"), 3500)[0]}
    if full:
        out["본문"] = full
    laws = [str(x.get("ntstTextNm") or "").strip() for x in _as_list(box.get("dcmRltnStttList")) if isinstance(x, dict)]
    if any(laws):
        out["관련법령"] = [x for x in dict.fromkeys(laws) if x][:20]
    out = {k: v for k, v in out.items() if v not in ("", None)}
    _cache_put("article", key, out)
    return _page(_old_note({**out, "route": "국세법령정보시스템"}, "해석일자"), "본문", offset)


def _tax_cases(query: str = "", case_id: str = "", limit: int = 10, where: str = "", offset=0) -> dict:
    if case_id:
        return _tax_document(case_id, offset)
    q = str(query or "").strip()
    if not q:
        raise LawError("query 또는 id 가 필요합니다", "args")
    scope = 2 if str(where or "").strip() == "본문" else 1
    rows, total, routes, notes = [], 0, [], []
    for target, org in TAX_TARGETS:
        key = f"{target}:{scope}:{q}"
        hit = _cache_get("search", key)
        route = "저장본"
        if hit is None:
            try:
                hit, route = call("lawSearch.do", {"target": target, "query": q, "display": 50,
                                                    "search": scope, "sort": "ddes"})
            except LawError as e:
                if not rows and target == TAX_TARGETS[0][0]:
                    raise
                notes.append(f"{org} 해석은 받지 못했다({e.code or '오류'}).")
                continue
            _cache_put("search", key, hit)
        routes.append(route)
        box = next(iter(hit.values()), {}) if isinstance(hit, dict) and hit else {}
        if not isinstance(box, dict):
            continue
        total += int(box.get("totalCnt") or 0)
        for x in _as_list(box.get("cgmExpc")):
            if not isinstance(x, dict):
                continue
            link = str(x.get("법령해석상세링크") or "")
            m = re.search(r"ntstDcmId=(\d{18})", link)
            rows.append({"id": m.group(1) if m else "", "title": x.get("안건명"), "no": x.get("안건번호"),
                         "date": x.get("해석일자"), "by": x.get("해석기관명") or org, "link": link})
    rows.sort(key=lambda r: str(r.get("date") or ""), reverse=True)
    out = {"kind": "세법해석", "query": q, "where": "본문" if scope == 2 else "제목",
           "route": "저장본" if routes and all(r == "저장본" for r in routes) else next((r for r in routes if r != "저장본"), "저장본"),
           "total": total, "items": rows[:max(1, min(int(limit or 10), 30))],
           "hint": _search_hint(q, total, rows, "본문은 같은 도구에 id 를 주어 읽는다. 최근 해석부터 나온다. "
                                                "제목에서 안 걸리면 where='본문' 으로 다시 찾는다.")}
    if notes:
        out["note"] = " ".join(notes)
    return out


TRIBUNAL = "ttSpecialDecc"
TRIBUNAL_KEEP = (("사건명", 500), ("청구번호", 100), ("의결일자", 20), ("처분청", 100), ("재결청", 100),
                 ("재결례유형명", 100), ("세목", 100), ("재결요지", 1500), ("주문", 800), ("청구취지", 500),
                 ("관련법령", 600), ("따른결정", 300), ("참조결정", 300), ("이유", TAX_FULL_CAP))


def _tribunal_cases(query: str = "", case_id: str = "", limit: int = 10, where: str = "", offset=0) -> dict:
    if case_id:
        cid = str(case_id).strip()
        if not re.fullmatch(r"\d{1,12}", cid):
            raise LawError("조세심판 id 는 목록이 준 숫자 일련번호입니다", "args")
        key = f"{TRIBUNAL}:{cid}"
        data = _cache_get("article", key)
        route = "저장본"
        if data is None:
            data, route = call("lawService.do", {"target": TRIBUNAL, "ID": cid})
            _cache_put("article", key, data)
        body = next(iter(data.values()), {}) if isinstance(data, dict) and data else {}
        if not isinstance(body, dict) or not body.get("사건명"):
            return {"kind": "조세심판", "id": cid, "found": False, "route": route,
                    "note": "이 일련번호의 재결례가 없다. 목록에서 다시 찾아라."}
        out = {"kind": "조세심판", "id": cid, "found": True, "route": route}
        for k, cap in TRIBUNAL_KEEP:
            text = _tax_text(body.get(k), cap)[0]
            if k == "의결일자" and re.fullmatch(r"\d{8}", text):
                text = f"{text[:4]}-{text[4:6]}-{text[6:8]}"
            if text:
                out[k] = text
        return _page(_old_note(out, "의결일자"), "이유", offset)
    q = str(query or "").strip()
    if not q:
        raise LawError("query 또는 id 가 필요합니다", "args")
    scope = 2 if str(where or "").strip() == "본문" else 1
    key = f"{TRIBUNAL}:{scope}:{q}"
    hit = _cache_get("search", key)
    route = "저장본"
    if hit is None:
        hit, route = call("lawSearch.do", {"target": TRIBUNAL, "query": q, "display": 50, "search": scope, "sort": "ddes"})
        _cache_put("search", key, hit)
    box = next(iter(hit.values()), {}) if isinstance(hit, dict) and hit else {}
    rows = []
    for x in _as_list(box.get("decc") if isinstance(box, dict) else None):
        if isinstance(x, dict):
            rows.append({"id": x.get("특별행정심판재결례일련번호"), "title": x.get("사건명"), "no": x.get("청구번호"),
                         "date": x.get("의결일자"), "by": x.get("재결청")})
    total = int((box.get("totalCnt") if isinstance(box, dict) else 0) or len(rows))
    return {"kind": "조세심판", "query": q, "where": "본문" if scope == 2 else "제목", "route": route,
            "total": total, "items": rows[:max(1, min(int(limit or 10), 30))],
            "hint": _search_hint(q, total, rows, "본문은 같은 도구에 id 를 주어 읽는다. 최근 결정부터 나온다. "
                                                 "제목에서 안 걸리면 where='본문' 으로 다시 찾는다.")}


from __future__ import annotations

def _kd_home():
    from core.runtime import home as _h
    return _h()


import html as _html
import json
import os
import re
import ssl
import urllib.parse
import urllib.request
from pathlib import Path

DART_LIST_URL = "https://dart.fss.or.kr/info/searchGuide.do"
DART_FILE_URL = "https://www.fss.or.kr/fss/cmmn/file/fileDown.do"
UA = "Mozilla/5.0 (compatible; kindart/1.0)"

KRX_NOTE = ("거래소 자료실(해설서)과 규정 본문은 동기화에 함께 포함됩니다. "
            "그 밖에 필요한 문서가 있으면 아래 폴더에 넣어 두면 같이 색인합니다.")

KRX_MAT_URL = "https://kind.krx.co.kr/disclosureinfo/searchmaterials.do"
KRX_BASE = "https://kind.krx.co.kr"

RULE_HOME = "https://rule.krx.co.kr/"
RULE_VIEW = "https://rule.krx.co.kr/out/regulation/regulationViewPop.do"


def guide_dir() -> Path:
    home = _kd_home()
    return home / "guide"


def _ctx():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def file_url(file_id: str, sn: str) -> str:
    return f"{DART_FILE_URL}?atchFileId={urllib.parse.quote(file_id)}&fileSn={urllib.parse.quote(str(sn))}"


def parse_dart_list(text: str) -> list[dict]:
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", text, re.S | re.I):
        title_m = re.search(r'selectGongsi\([^)]*\)[^>]*>(.*?)</a>', row, re.S)
        if not title_m:
            continue
        title = _html.unescape(re.sub(r"<[^>]+>", "", title_m.group(1))).strip()
        cols = [_html.unescape(re.sub(r"<[^>]+>", " ", c)).strip()
                for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)]
        date = next((c for c in cols if re.fullmatch(r"\d{4}\.\d{2}\.\d{2}", c)), "")
        dept = cols[2].strip() if len(cols) > 2 else ""
        files = []
        for fm in re.finditer(
                r"getFSSFileUrl\(\s*'([^']+)'\s*,\s*'([^']*)'\s*\)(.*?)</a>", row, re.S):
            name_m = re.search(r'title="([^"]*)"', fm.group(3))
            files.append({"id": fm.group(1), "sn": fm.group(2).strip(),
                          "name": _html.unescape(name_m.group(1)) if name_m else ""})
        if files:
            out.append({"title": title, "dept": dept, "date": date, "files": files})
    return out


def list_dart(timeout: int = 30) -> list[dict]:
    req = urllib.request.Request(DART_LIST_URL, headers={"User-Agent": UA})
    raw = urllib.request.urlopen(req, timeout=timeout, context=_ctx()).read()
    return parse_dart_list(raw.decode("utf-8", "replace"))


def _safe_name(v: str) -> str:
    v = re.sub(r"[\\/:*?\"<>|]+", "_", str(v or "")).strip()
    return (v or "file")[:120]


def fetch_file(file_id: str, sn: str, name: str = "", timeout: int = 120) -> dict:
    req = urllib.request.Request(file_url(file_id, sn), headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout, context=_ctx()) as r:
        blob = r.read()
        cd = r.headers.get("Content-Disposition") or ""
    if not name:
        m = re.search(r'filename="([^"]+)"', cd)
        name = urllib.parse.unquote_plus(m.group(1)) if m else f"{file_id}_{sn}"
    d = guide_dir()
    d.mkdir(parents=True, exist_ok=True)
    dest = d / _safe_name(name)
    dest.write_bytes(blob)
    meta = d / "_meta.json"
    try:
        cur = json.loads(meta.read_text(encoding="utf-8")) if meta.exists() else {}
    except Exception:
        cur = {}
    cur[dest.name] = {"id": file_id, "sn": sn, "bytes": len(blob), "source": "DART 자료실"}
    meta.write_text(json.dumps(cur, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"ok": True, "name": dest.name, "bytes": len(blob), "path": str(dest)}


def held() -> list[dict]:
    d = guide_dir()
    if not d.is_dir():
        return []
    return [{"name": f.name, "bytes": f.stat().st_size}
            for f in sorted(d.iterdir())
            if f.is_file() and f.suffix.lower() in (".pdf", ".txt", ".md", ".html", ".htm")]


_EFFECTIVE = re.compile(r"\(\s*(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})\.?\s*시행\s*\)")


def _family(name: str):
    stem = re.sub(r"\.[A-Za-z0-9]+$", "", str(name or ""))
    m = _EFFECTIVE.search(stem)
    if not m:
        return None, None
    base = re.sub(r"^\s*\(붙임\s*\d*\)\s*", "", _EFFECTIVE.sub("", stem))
    return re.sub(r"\s+", "", base), (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def superseded() -> set[str]:
    groups: dict = {}
    for doc in held():
        base, day = _family(doc["name"])
        if base:
            groups.setdefault(base, []).append((day, doc["name"]))
    out = set()
    for items in groups.values():
        items.sort(key=lambda x: (x[0], x[1]))
        keep = items[-1]
        out.update(name for _, name in items if name != keep[1])
    return out


def current() -> list[dict]:
    old = superseded()
    return [d for d in held() if d["name"] not in old]


def extract_text(path: Path) -> list[tuple[int, str]]:
    suf = path.suffix.lower()
    if suf == ".pdf":
        try:
            import pypdf
        except Exception as e:
            raise RuntimeError(f"PDF 판독기(pypdf)를 쓸 수 없습니다: {type(e).__name__}") from e
        try:
            reader = pypdf.PdfReader(str(path))
        except Exception as e:
            raise RuntimeError(f"PDF 를 열지 못했습니다: {type(e).__name__}") from e
        out = []
        for i, page in enumerate(reader.pages, start=1):
            try:
                txt = page.extract_text() or ""
            except Exception:
                txt = ""
            if txt.strip():
                out.append((i, txt))
        return out
    try:
        raw = path.read_bytes()
    except Exception:
        return []
    for enc in ("utf-8", "euc-kr", "cp949"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = raw.decode("utf-8", "replace")
    if suf in (".html", ".htm"):
        text = re.sub(r"<[^>]+>", " ", text)
    return [(0, text)]


def _rule_opener():
    import http.cookiejar
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(jar),
        urllib.request.HTTPSHandler(context=_ctx()))
    op.addheaders = [("User-Agent", UA)]
    return op


def list_krx_rules(timeout: int = 30) -> tuple[list[dict], object, str]:
    op = _rule_opener()
    text = op.open(RULE_HOME, timeout=timeout).read().decode("utf-8", "replace")
    csrf = re.search(r'name:"_csrf", value:"([^"]+)"', text)
    items = [{"bookid": b, "noform": n, "title": _html.unescape(t).strip(),
              "date": d.strip()}
             for b, n, t, d in re.findall(
                 r"goView\('(\d+)','([^']*)'\)\">([^<]+)</p><span>([^<]+)</span>", text)]
    return items, op, (csrf.group(1) if csrf else "")


def fetch_krx_rule(bookid: str, noform: str, title: str, op=None, csrf: str = "",
                   timeout: int = 60) -> dict:
    if op is None or not csrf:
        _items, op, csrf = list_krx_rules(timeout=timeout)
    body = urllib.parse.urlencode({"bookid": str(bookid), "noformyn": noform or "N",
                                   "_csrf": csrf}).encode()
    req = urllib.request.Request(
        RULE_VIEW, data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded",
                 "Referer": RULE_HOME, "User-Agent": UA})
    raw = op.open(req, timeout=timeout).read().decode("utf-8", "replace")
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw)
    text = _html.unescape(re.sub(r"<[^>]+>", "\n", text))
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) < 500:
        return {"ok": False, "reason": "본문을 읽지 못했습니다(형식이 바뀌었을 수 있습니다)."}
    d = guide_dir()
    d.mkdir(parents=True, exist_ok=True)
    dest = d / _safe_name(f"[거래소규정] {title}.txt")
    dest.write_text(text, encoding="utf-8")
    return {"ok": True, "name": dest.name, "bytes": len(text.encode()), "path": str(dest)}

WANTED = ("작성기준", "실무안내")
SKIP_TITLE = ("설명회", "점검결과", "간담회", "워크숍")

SKIP_FILE = ("요약", "신구조문", "대비표", "개정내용", "개정(")


def _pick_latest(items: list[dict]) -> list[dict]:
    best: dict = {}
    for it in items:
        title = it.get("title") or ""
        if any(k in title for k in SKIP_TITLE):
            continue
        kind = next((w for w in WANTED if w in title), "")
        if not kind:
            continue
        cur = best.get(kind)
        if not cur or (it.get("date") or "") > (cur.get("date") or ""):
            best[kind] = it
    return list(best.values())


def _wanted_files(item: dict) -> list[dict]:
    files = item.get("files") or []
    keep = [f for f in files
            if not any(k in (f.get("name") or "") for k in SKIP_FILE)]
    return keep or files


def sync_dart(timeout: int = 180) -> dict:
    items = list_dart(timeout=30)
    picked = _pick_latest(items)
    got, failed = [], []
    for it in picked:
        for f in _wanted_files(it):
            try:
                r = fetch_file(f["id"], f["sn"], f.get("name") or "", timeout=timeout)
                got.append(r["name"])
            except Exception:
                failed.append(f.get("name") or f.get("id"))
    return {"picked": [i["title"] for i in picked], "files": got, "failed": failed,
            "skipped": len(items) - len(picked)}


MAT_WANTED = ("해설서", "업무해설", "가이드라인", "실무안내")
MAT_SKIP = ("교육", "설명회", "간담회", "공모", "채용")


def parse_krx_materials(text: str) -> list[dict]:
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", text, re.S | re.I):
        m = (re.search(r"fnDetail\(\s*'(\d+)'", row)
             or re.search(r"goDetail\(\s*'(\d+)'", row)
             or re.search(r"contnId=(\d+)", row))
        if not m:
            continue
        a = re.search(r"<a[^>]*>(.*?)</a>", row, re.S)
        title = _html.unescape(re.sub(r"<[^>]+>", "", a.group(1))).strip() if a else ""
        cols = [_html.unescape(re.sub(r"<[^>]+>", " ", c)).strip()
                for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)]
        date = next((c for c in cols if re.fullmatch(r"\d{4}-\d{2}-\d{2}", c)), "")
        if title:
            out.append({"title": title, "date": date, "contn_id": m.group(1)})
    return out


def parse_krx_detail(text: str) -> list[dict]:
    out = []
    for href, label in re.findall(r'href="(/external/[^"]+)"[^>]*>(.*?)</a>', text, re.S):
        name = _html.unescape(re.sub(r"<[^>]+>", "", label)).strip()
        if not name:
            name = urllib.parse.unquote(href.rsplit("/", 1)[-1])
        out.append({"name": name, "url": KRX_BASE + urllib.parse.quote(href, safe="/%")})
    return out


def pick_krx_materials(items: list[dict]) -> list[dict]:
    best: dict = {}
    for it in items:
        title = it.get("title") or ""
        if any(k in title for k in MAT_SKIP):
            continue
        if not any(k in title for k in MAT_WANTED):
            continue
        key = re.sub(r"\(?\s*20\d\d\s*년?\s*\)?", "", title).strip()
        cur = best.get(key)
        if not cur or (it.get("date") or "") > (cur.get("date") or ""):
            best[key] = it
    return list(best.values())


def list_krx_materials(timeout: int = 30) -> list[dict]:
    body = urllib.parse.urlencode({
        "method": "searchMaterialsSub", "forward": "searchmaterials_sub",
        "currentPageSize": "", "pageIndex": "1", "contnId": "",
        "title": "", "marketType": ""}).encode()
    req = urllib.request.Request(
        KRX_MAT_URL, data=body,
        headers={"User-Agent": UA, "Content-Type": "application/x-www-form-urlencoded",
                 "Referer": KRX_MAT_URL + "?method=searchMaterialsMain"})
    raw = urllib.request.urlopen(req, timeout=timeout, context=_ctx()).read()
    return parse_krx_materials(raw.decode("utf-8", "replace"))


def krx_material_files(contn_id: str, timeout: int = 30) -> list[dict]:
    body = urllib.parse.urlencode({
        "method": "searchMaterialsSubDetail", "forward": "searchmaterials_detail",
        "currentPageSize": "", "pageIndex": "1", "contnId": str(contn_id),
        "title": "", "marketType": ""}).encode()
    req = urllib.request.Request(
        KRX_MAT_URL, data=body,
        headers={"User-Agent": UA, "Content-Type": "application/x-www-form-urlencoded",
                 "Referer": KRX_MAT_URL + "?method=searchMaterialsMain"})
    raw = urllib.request.urlopen(req, timeout=timeout, context=_ctx()).read()
    return parse_krx_detail(raw.decode("utf-8", "replace"))


def sync_krx_materials(timeout: int = 180) -> dict:
    items = list_krx_materials()
    picked = pick_krx_materials(items)
    got, failed = [], []
    for it in picked:
        try:
            for f in krx_material_files(it["contn_id"]):
                req = urllib.request.Request(f["url"], headers={"User-Agent": UA,
                                                                "Referer": KRX_MAT_URL})
                blob = urllib.request.urlopen(req, timeout=timeout, context=_ctx()).read()
                if len(blob) < 1000:
                    failed.append(f["name"])
                    continue
                d = guide_dir()
                d.mkdir(parents=True, exist_ok=True)
                dest = d / _safe_name(f"[거래소자료] {f['name']}")
                dest.write_bytes(blob)
                got.append(dest.name)
        except Exception:
            failed.append(it.get("title") or it.get("contn_id"))
    return {"picked": [i["title"] for i in picked], "files": got, "failed": failed,
            "skipped": len(items) - len(picked)}

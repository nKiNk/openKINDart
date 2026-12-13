from __future__ import annotations

import html
import io
import re
import zipfile
from pathlib import Path

DOC_URL = "https://opendart.fss.or.kr/api/document.xml"
RAW_DIR = "원문"
MAX_TEXT = 20_000
_TAG = re.compile(r"<(/?)([A-Za-z][A-Za-z0-9\-]*)([^>]*)>", re.S)
_ATTR = re.compile(r'([A-Za-z\-]+)="([^"]*)"')
_NUMS = re.compile(r"^[\s\d.．IVXivx가-힣]{0,3}[.)．]\s*|[\s()（）\[\]【】·\-–—:：,、.．]|^[IVXivx]+\.\s*")


def _key(env: dict | None) -> str:
    from core.dart.tools import _get_api_key
    return _get_api_key(env)


def _http_get(url: str, timeout: int = 60) -> bytes:
    from core.dart.client import request_url
    return request_url(url, timeout)


def raw_dir(workspace: Path) -> Path:
    d = Path(workspace) / RAW_DIR
    d.mkdir(parents=True, exist_ok=True)
    return d


def _decode(b: bytes) -> tuple[str, str]:
    m = re.search(rb'encoding="([^"]+)"', b[:300])
    enc = (m.group(1).decode("ascii", "ignore").lower() if m else "utf-8")
    py = "cp949" if enc in ("euc-kr", "ks_c_5601-1987", "cp949", "euckr") else enc
    try:
        return b.decode(py), enc
    except (UnicodeDecodeError, LookupError):
        for alt in ("cp949", "utf-8"):
            try:
                return b.decode(alt), enc
            except UnicodeDecodeError:
                continue
        return b.decode(py if py != "utf-8" else "cp949", "replace"), enc


def shared_path(rcpno: str) -> Path | None:
    try:
        from core.research_repo import repo_root
        return repo_root() / "data" / "원문" / f"{rcpno}.xml"
    except Exception:
        return None


def _pick_main(names: list[str], rcpno: str, size) -> str:
    xmls = [n for n in names if n.lower().endswith(".xml")]
    same = [n for n in xmls if Path(n).stem == rcpno]
    return same[0] if same else max(xmls, key=size)


def fetch_xml(rcpno: str, workspace: Path, env: dict | None = None,
              refresh: bool = False) -> tuple[Path, str, bool]:
    rcpno = "".join(c for c in str(rcpno) if c.isdigit())
    if len(rcpno) != 14:
        raise ValueError(f"접수번호는 14자리다: {rcpno!r}")
    from core import reuse
    if rcpno == "0" * 14:
        raise ValueError("실제 공시 목록에 있는 접수번호를 사용하세요")
    dst = raw_dir(workspace) / f"{rcpno}.xml"
    if dst.is_file() and not refresh and dst.stat().st_size > 0:
        reuse.measure("OpenDART", 1, 0)
        return dst, _decode(dst.read_bytes())[0], False
    shared = shared_path(rcpno)
    if shared is not None and shared.is_file() and not refresh and shared.stat().st_size > 0:
        data = shared.read_bytes()
        from core import fsatomic
        fsatomic.write_bytes(dst, data)
        reuse.measure("OpenDART", 1, 0)
        return dst, _decode(data)[0], False
    key = _key(env)
    if not key:
        raise RuntimeError("OpenDART API 키가 설정되지 않았습니다(환경설정).")
    raw = _http_get(f"{DOC_URL}?crtfc_key={key}&rcept_no={rcpno}")
    if not zipfile.is_zipfile(io.BytesIO(raw)):
        head = raw[:200].decode("utf-8", "replace")
        raise RuntimeError(f"원문 응답이 zip 이 아닙니다(키·접수번호 확인): {head}")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        names = [i.filename for i in z.infolist() if not i.is_dir()]
        xmls = [n for n in names if n.lower().endswith(".xml")]
        if not xmls:
            raise RuntimeError(f"원문 zip 에 XML 이 없습니다: {names}")
        main = _pick_main(xmls, rcpno, lambda n: z.getinfo(n).file_size)
        data = z.read(main)
    from core import fsatomic
    fsatomic.write_bytes(dst, data)
    if shared is not None:
        try:
            fsatomic.write_bytes(shared, data)
        except OSError:
            pass
    reuse.measure("OpenDART", 0, 1)
    return dst, _decode(data)[0], True


def norm_title(s: str) -> str:
    t = html.unescape(re.sub(r"<[^>]+>", "", str(s or "")))
    t = re.sub(r"^\s*(?:[IVXivx]+|\d+|[가-힣])\s*[.)．]\s*", "", t)
    return re.sub(r"[\s()（）\[\]【】·\-–—:：,、.．]", "", t).lower()


def render(xml: str, sections: list[dict] | None = None) -> str:
    out: list[str] = []
    n = 0
    stack: list[dict] = []
    pending_title: dict | None = None
    title_buf: list[str] | None = None
    idx = 0
    pos = 0

    def emit(s: str):
        nonlocal n
        if not s:
            return
        if s.startswith("\n"):
            while out and out[-1] in (" ", " | ", "\n") and (out[-1] != "\n" or s == "\n"):
                if out[-1] == "\n" and s == "\n":
                    if len(out) >= 2 and out[-2] == "\n":
                        return
                    break
                n -= len(out.pop())
            if out and out[-1] == "\n" and s == "\n\n":
                s = "\n"
                if len(out) >= 2 and out[-2] == "\n":
                    return
        out.append(s)
        n += len(s)

    for m in _TAG.finditer(xml):
        text = xml[pos:m.start()]
        pos = m.end()
        if text.strip():
            t = html.unescape(re.sub(r"\s+", " ", text)).strip()
            if title_buf is not None:
                title_buf.append(t)
            if out and out[-1] not in ("\n", " | ") and not out[-1].endswith(" "):
                emit(" ")
            emit(t)
        close, tag, attrs = m.group(1) == "/", m.group(2).upper(), m.group(3)
        if tag.startswith("SECTION-"):
            if not close:
                emit("\n")
                lv = tag.split("-")[1]
                sec = {"n": idx, "level": int(lv) if lv.isdigit() else 1,
                       "code": "", "id": "", "title": "", "start": n, "end": None}
                idx += 1
                stack.append(sec)
                pending_title = sec
                if sections is not None:
                    sections.append(sec)
            else:
                if stack:
                    stack.pop()["end"] = n
            continue
        if tag == "TITLE":
            if not close:
                a = dict(_ATTR.findall(attrs))
                if pending_title is not None and not pending_title["title"]:
                    pending_title["code"] = a.get("AASSOCNOTE", "")
                    pending_title["id"] = a.get("ATOCID", "")
                    title_buf = []
                emit("\n")
            else:
                if title_buf is not None and pending_title is not None:
                    pending_title["title"] = " ".join(title_buf).strip()
                    title_buf = None
                    pending_title = None
                emit("\n")
            continue
        if tag == "TR" and not close:
            emit("\n")
        elif tag in ("TD", "TH", "TE", "TU") and close:
            emit(" | ")
        elif (tag in ("P", "IMG", "IMG-CAPTION", "TABLE") and close) or tag == "BR":
            emit("\n")
    tail = xml[pos:]
    if tail.strip():
        emit(html.unescape(re.sub(r"\s+", " ", tail)).strip())
    for s2 in stack:
        s2["end"] = n
    return "".join(out)


def analyze(rcpno: str, workspace: Path, env: dict | None = None, refresh: bool = False) -> dict:
    xml_path, xml, fetched = fetch_xml(rcpno, workspace, env, refresh)
    secs: list[dict] = []
    txt = render(xml, secs)
    txt_path = xml_path.with_suffix(".txt")
    from core import fsatomic
    fsatomic.write_text(txt_path, txt)
    for s in secs:
        end = s["end"] if s["end"] is not None else len(txt)
        while s["start"] < end and txt[s["start"]] in "\n ":
            s["start"] += 1
        s["chars"] = max(0, end - s["start"])
    ws = Path(workspace)
    rel = lambda p: p.relative_to(ws).as_posix() if str(p).startswith(str(ws)) else str(p)
    return {"rcpno": rcpno, "fetched": fetched, "xml_path": rel(xml_path), "text_path": rel(txt_path),
            "chars": len(txt),
            "sections": [{"n": s["n"], "level": s["level"], "code": s["code"], "title": s["title"],
                          "offset": s["start"], "chars": s["chars"]} for s in secs],
            "_txt": txt}


def find_section(sections: list[dict], code: str = "", title: str = "") -> dict | None:
    code = (code or "").strip()
    if code:
        hits = [s for s in sections if s.get("code") == code]
        if hits:
            return min(hits, key=lambda s: (s["level"], s["n"]))
    key = norm_title(title)
    if key:
        hits = [s for s in sections if key and key in norm_title(s.get("title", ""))]
        if hits:
            exact = [s for s in hits if norm_title(s["title"]) == key]
            pool = exact or hits
            return min(pool, key=lambda s: (s["level"], s["n"]))
    return None


FIND_MAX = 12
FIND_CTX = 220
FIND_BUDGET = 5_000


def _owner_section(sections: list[dict], pos: int) -> dict | None:
    best = None
    for s in sections:
        if s["offset"] <= pos < s["offset"] + s["chars"]:
            if best is None or s["level"] > best["level"]:
                best = s
    return best


def find_in(txt: str, sections: list[dict], terms: list[str], lo: int = 0, hi: int | None = None) -> dict:
    hi = len(txt) if hi is None else hi
    spans = []
    for t in terms:
        rx = re.compile(r"\s*".join(re.escape(c) for c in t.replace(" ", "")), re.I)
        for m in rx.finditer(txt, lo, hi):
            spans.append((m.start(), m.end(), t))
    spans.sort()
    total = len(spans)
    merged = []
    for st, en, t in spans:
        a, b = max(lo, st - FIND_CTX), min(hi, en + FIND_CTX)
        if merged and a <= merged[-1]["_b"]:
            merged[-1]["_b"] = max(merged[-1]["_b"], b)
            if t not in merged[-1]["terms"]:
                merged[-1]["terms"].append(t)
            merged[-1]["hits"].append(st)
            continue
        if len(merged) >= FIND_MAX or sum(g["_b"] - g["_a"] for g in merged) + (b - a) > FIND_BUDGET:
            break
        merged.append({"_a": a, "_b": b, "terms": [t], "hits": [st]})
    out = []
    for g in merged:
        sec = _owner_section(sections, g["hits"][0])
        out.append({"terms": g["terms"], "offset": g["hits"][0], "hits": g["hits"],
                    "section": ({"code": sec["code"], "title": sec["title"]} if sec else None),
                    "snippet_offset": g["_a"], "snippet": txt[g["_a"]:g["_b"]]})
    shown = sum(len(g["hits"]) for g in merged)
    by_term = {t: sum(1 for _, _, x in spans if x == t) for t in terms}
    return {"terms": terms, "total_hits": total, "by_term": by_term, "matches": out,
            "truncated": shown < total,
            "hint": ("찾은 곳의 snippet 을 근거 문장 그대로 extract_evidence values 의 quote 로 넘기면 된다"
                     "(offset·limit 불필요). 원문을 셸로 다시 읽지 마라."
                     + (" 결과가 많아 일부만 보였다 — 말을 더 좁히거나 section/code 로 범위를 줄여라." if shown < total else "")
                     + (" 못 찾은 말: " + ", ".join(t for t, c in by_term.items() if c == 0) if any(c == 0 for c in by_term.values()) else ""))}


def get_document(rcpno: str, workspace: Path, env: dict | None = None, section: str = "",
                 code: str = "", offset: int = 0, limit: int = MAX_TEXT, refresh: bool = False,
                 find: str | list | None = None) -> dict:
    a = analyze(rcpno, workspace, env, refresh)
    txt = a.pop("_txt")
    out = {k: v for k, v in a.items()}
    terms = find if isinstance(find, list) else [x.strip() for x in re.split(r"[|\n]", str(find or "")) if x.strip()]
    terms = [str(t).strip() for t in terms if str(t).strip()][:8]
    if terms:
        lo, hi = 0, len(txt)
        if section or code:
            s = find_section(a["sections"], code=code, title=section)
            if not s:
                out["found"] = False
                out["hint"] = "sections 의 title 이나 code 로 다시 지정하라"
                return out
            lo, hi = s["offset"], s["offset"] + s["chars"]
            out["within"] = {"code": s["code"], "title": s["title"]}
        out["sections_count"] = len(out.pop("sections"))
        out["find"] = find_in(txt, a["sections"], terms, lo, hi)
        return out
    if section or code:
        s = find_section(a["sections"], code=code, title=section)
        if not s:
            out["found"] = False
            out["hint"] = "sections 의 title 이나 code 로 다시 지정하라"
            return out
        start = s["offset"] + max(0, int(offset or 0))
        end = min(s["offset"] + s["chars"], start + max(1, min(int(limit or MAX_TEXT), MAX_TEXT)))
        out["sections_count"] = len(out.pop("sections"))
        out.update(found=True, section={"code": s["code"], "title": s["title"], "offset": s["offset"],
                                        "chars": s["chars"]},
                   text=txt[start:end], text_offset=start, text_end=end,
                   more=end < s["offset"] + s["chars"],
                   next_offset=(end - s["offset"]) if end < s["offset"] + s["chars"] else None,
                   extract_with={"path": a["text_path"], "offset": s["offset"], "limit": min(s["chars"], MAX_TEXT)})
    return out


def get_section_across(rcpnos: list[str], workspace: Path, env: dict | None = None,
                       code: str = "", section: str = "", limit: int = 6000) -> dict:
    per = max(500, min(int(limit or 6000), MAX_TEXT))
    rows = []
    for r in rcpnos:
        try:
            a = analyze(r, workspace, env)
            txt = a.pop("_txt")
            s = find_section(a["sections"], code=code, title=section)
            fallback = ""
            m_code = re.fullmatch(r"(D-0-\d+)-\d+-\d+", code or "")
            if not s and m_code:
                s = find_section(a["sections"], code=m_code.group(1) + "-0-0", title="")
                fallback = m_code.group(1) + "-0-0"
            if not s:
                rows.append({"rcpno": a["rcpno"], "found": False, "text_path": a["text_path"],
                             "titles": [x["title"] for x in a["sections"] if x["level"] == 1][:20]})
                continue
            rows.append({"rcpno": a["rcpno"], "found": True, "code": s["code"], "title": s["title"],
                         "path": a["text_path"], "offset": s["offset"], "chars": s["chars"],
                         "text": txt[s["offset"]:s["offset"] + min(per, s["chars"])],
                         "more": s["chars"] > per, **({"next_offset": per} if s["chars"] > per else {}),
                         **({"fallback_code": fallback} if fallback else {})})
        except Exception as e:
            rows.append({"rcpno": str(r), "found": False, "error": f"{type(e).__name__}: {e}"[:200]})
    return {"code": code, "section": section, "documents": rows,
            "note": "절 코드(AASSOCNOTE)가 있으면 그것으로, 없으면 제목으로 이었다. 실물 사업보고서의 "
                    "'I. 회사의 개요'·'VI. 이사회'·'VIII. 임원 및 직원' 절은 코드가 비어 있으니 제목으로 맞춘 결과의 제목을 확인하라."}

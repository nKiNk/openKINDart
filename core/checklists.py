from __future__ import annotations

import importlib.util
import io
import json
import re
import ssl
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

BOARD = "acc1202"
LIST_URL = f"https://www.kicpa.or.kr/kicpa/sumBoard/list.face?params={BOARD}"
READ_URL = "https://kicpa.or.kr/board/read.brd?boardId={board}&bltnNo={no}&cmd=READ"
HOST = "https://kicpa.or.kr"
UA = "Mozilla/5.0 (compatible; kindart/1.0)"
SKILL = "disclosure-checklist"
PICK = {
    "8400_kifrs.xlsx": (("8400", "KIFRS"), ("소규모",)),
    "7540_kifrs.xlsx": (("7540", "KIFRS"), ()),
    "8400_kgaap.xlsx": (("8400", "일반기준"), ("소규모",)),
    "7540_kgaap.xlsx": (("7540", "일반기준"), ()),
    "8400_small.xlsx": (("8400", "소규모"), ()),
}
MIN_SECTIONS, MIN_ITEMS = 40, 400


def home_dir() -> Path:
    from core.runtime import home
    return home() / "checklists" / "kicpa"


def bundled_dir() -> Path:
    import sys
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    return base / "data" / "agent_skills" / SKILL / "forms"


def _edition(d: Path) -> dict:
    try:
        return json.loads((d / "edition.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _rank(e: dict) -> tuple:
    return (str(e.get("edition") or ""), str(e.get("stamp") or ""))


def _complete(d: Path) -> bool:
    return bool(_edition(d)) and all((d / name).is_file() for name in PICK)


def active_dir() -> Path:
    h, b = home_dir(), bundled_dir()
    if _complete(h) and _rank(_edition(h)) >= _rank(_edition(b)):
        return h
    return b


def status() -> dict:
    d = active_dir()
    e = _edition(d)
    return {"edition": str(e.get("edition") or ""), "stamp": str(e.get("stamp") or ""),
            "posted": str(e.get("posted") or ""), "fetched": str(e.get("fetched") or ""),
            "downloaded": d == home_dir(), "files": sum(1 for n in PICK if (d / n).is_file())}


def _ctx():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _get(url: str, timeout: int) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout, context=_ctx()) as r:
        return r.read()


def latest_post(timeout: int = 30) -> dict | None:
    page = _get(LIST_URL, timeout).decode("utf-8", "replace")
    for m in re.finditer(r"fn_detail\('%s','(\d+)'\)[^>]*>\s*([^<]+?)\s*</a>" % BOARD, page):
        no, title = m.group(1), re.sub(r"\s+", " ", m.group(2))
        if "감사조서서식(예시)" not in title.replace(" ", "") or "배포" not in title:
            continue
        tail = page[m.end():m.end() + 1500]
        day = re.search(r'class="day">\s*(\d{4})[.\-](\d{2})[.\-](\d{2})', tail)
        read = READ_URL.format(board=BOARD, no=no)
        body = _get(read, timeout).decode("utf-8", "replace")
        for a in re.finditer(r"<a href='(/board/fileMngr\?[^']+)'[^>]*>\s*([^<]+?)\s*</a>", body):
            name = a.group(2)
            if "엑셀" in name and name.lower().endswith(".zip"):
                year = re.search(r"(20\d\d)", title) or re.search(r"(20\d\d)", name)
                stamp = re.search(r"(\d{6})\.zip$", name)
                return {"no": no, "title": title, "post": read, "attachment": name,
                        "url": HOST + a.group(1).replace("&amp;", "&"),
                        "edition": year.group(1) if year else "", "stamp": stamp.group(1) if stamp else "",
                        "posted": "-".join(day.groups()) if day else ""}
    return None


def _member_name(info: zipfile.ZipInfo) -> str:
    n = info.filename
    if not (info.flag_bits & 0x800):
        try:
            n = n.encode("cp437").decode("cp949")
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
    return n.replace("\\", "/")


def pick_files(blob: bytes) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        members = [(i, Path(_member_name(i)).name) for i in z.infolist() if not i.is_dir()]
        for target, (must, never) in PICK.items():
            hits = [i for i, name in members
                    if name.lower().endswith(".xlsx") and "공시사항점검표" in name.replace(" ", "")
                    and all(w in name.upper().replace(" ", "") for w in must) and not any(w in name for w in never)]
            if len(hits) != 1:
                raise ValueError(f"{target}: 묶음에서 맞는 파일이 {len(hits)}개")
            out[target] = z.read(hits[0])
    return out


def _parser():
    spec = importlib.util.spec_from_file_location("kindart_disclosure_checklist", bundled_dir().parent / "checklist.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def validate(files: dict[str, bytes]) -> dict[str, dict]:
    import openpyxl
    c = _parser()
    out = {}
    for name, data in files.items():
        wb = openpyxl.load_workbook(io.BytesIO(data))
        main, toc = c._sheets(wb)
        sections, items = len(c.parse_toc(toc)), len(c.parse_items(main, c._title_keys(toc)))
        if sections < MIN_SECTIONS or items < MIN_ITEMS:
            raise ValueError(f"{name}: 목차 {sections}절·문항 {items}개로 너무 적음(서식 꼴이 바뀐 듯)")
        out[name] = {"sections": sections, "items": items}
    return out


def update(timeout: int = 60, force: bool = False) -> dict:
    try:
        post = latest_post(timeout=min(timeout, 30))
    except Exception as e:
        return {"ok": False, "reason": f"게시판을 읽지 못했습니다({type(e).__name__})"}
    if not post:
        return {"ok": False, "reason": "게시판에서 감사조서서식 배포 글을 찾지 못했습니다"}
    cur = _edition(active_dir())
    if not force and (cur.get("attachment"), str(cur.get("edition"))) == (post["attachment"], post["edition"]):
        return {"ok": True, "changed": False, **status()}
    try:
        files = pick_files(_get(post["url"], timeout))
        checked = validate(files)
    except Exception as e:
        return {"ok": False, "reason": f"새 판을 쓰지 못했습니다: {e}"[:200]}
    d = home_dir()
    d.mkdir(parents=True, exist_ok=True)
    (d / "edition.json").unlink(missing_ok=True)
    for name, data in files.items():
        (d / name).write_bytes(data)
    meta = {k: post[k] for k in ("edition", "stamp", "posted", "post", "attachment")}
    meta["fetched"] = time.strftime("%Y-%m-%d")
    (d / "edition.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return {"ok": True, "changed": True, "checked": checked, **status()}


def overlay(target_forms: Path) -> bool:
    src = active_dir()
    if src != home_dir():
        return False
    import shutil
    target_forms.mkdir(parents=True, exist_ok=True)
    for name in (*PICK, "edition.json"):
        shutil.copyfile(src / name, target_forms / name)
    return True

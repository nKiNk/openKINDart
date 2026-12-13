from __future__ import annotations

def _kd_home():
    from core.runtime import home as _h
    return _h()


import io
import json
import os
import re
import ssl
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

DART_BASE = "https://filer.fss.or.kr/dartedit"
KRX_BASE = "http://filing.krx.co.kr"
UA = "Mozilla/5.0 (compatible; kindart/1.0)"

VERSION_CANDIDATES = [f"{maj}_{mn}" for maj in range(8, 0, -1) for mn in range(9, -1, -1)]

UNIFIED_PACKAGES = {"11010": ["11011", "11012", "11013"]}
_MEMBER_OF = {m: pkg for pkg, ms in UNIFIED_PACKAGES.items() for m in ms}

KRX_DIVS = {"10": "xfm", "11": "txt", "20": "lib20", "21": "lib21"}


def forms_dir() -> Path:
    return _kd_home() / "forms"


def _dir(kind: str) -> Path:
    return forms_dir() / ("dart" if kind == "dart" else "krx")


def _ctx():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def have(kind: str, code: str) -> bool:
    code = str(code)
    if kind == "dart":
        return dart_dst_path(code) is not None
    d = _dir(kind) / code
    return d.is_dir() and any(d.rglob("*.xfm"))


def dart_dst_path(code: str) -> Path | None:
    code = str(code).strip()
    pkg = _MEMBER_OF.get(code, code)
    d = _dir("dart") / pkg
    if not d.is_dir():
        return None
    for pat in (f"{code}@*.dst", f"{pkg}@*.dst"):
        got = sorted(d.glob(pat))
        if got:
            return got[0]
    return None


def load_dst(code: str) -> tuple[bytes, str] | None:
    p = dart_dst_path(code)
    if not p:
        return None
    m = re.search(r"@([0-9_]+)\.dst$", p.name)
    return p.read_bytes(), (m.group(1).replace("_", ".") if m else "")


def held(kind: str) -> list[str]:
    d = _dir(kind)
    if not d.is_dir():
        return []
    return sorted(c.name for c in d.iterdir() if c.is_dir() and have(kind, c.name))


def _reindex_quietly() -> None:
    try:
        from core.knowledge import store as _ks
        _ks.rebuild()
    except Exception:
        pass


def fetch_dart(code: str, timeout: int = 30) -> dict:
    code = str(code).strip()
    target = _MEMBER_OF.get(code, code)
    for ver in VERSION_CANDIDATES:
        url = f"{DART_BASE}/Resource/Template/{target}/{target}@{ver}.zip"
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=_ctx()) as r:
                blob = r.read()
        except Exception:
            continue
        if blob[:2] != b"PK":
            continue
        dest = _dir("dart") / target
        dest.mkdir(parents=True, exist_ok=True)
        files = []
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            for n in z.namelist():
                if n.endswith("/"):
                    continue
                name = Path(n).name
                (dest / name).write_bytes(z.read(n))
                files.append(name)
        (dest / "_meta.json").write_text(
            json.dumps({"code": target, "version": ver,
                        "fetched": time.strftime("%Y-%m-%dT%H:%M:%S")},
                       ensure_ascii=False), encoding="utf-8")
        _reindex_quietly()
        _codes_quietly(timeout)
        return {"ok": True, "code": target, "version": ver, "files": files,
                "note": (f"{code} 는 {target} 통합 패키지에 포함됨"
                         if target != code else "")}
    return {"ok": False, "code": code,
            "reason": "배포처에서 해당 서식을 찾지 못했습니다(코드 또는 버전 확인)."}


DART_CODE_FILES = {"A": "Resource/Code/A/A.cod.zip", "K": "Resource/Code/K/K.cod.zip",
                   "": "Resource/Code/Finance.cod.zip"}
CODES_MAX_AGE_DAYS = 30
CODES_RETRY_HOURS = 24


def codes_dir() -> Path:
    return forms_dir() / "dart_codes"


def _codes_meta() -> dict:
    try:
        return json.loads((codes_dir() / "_meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def codes_fresh() -> bool:
    meta = _codes_meta()
    now = time.time()
    if meta.get("tried") and not meta.get("fetched") and now - float(meta["tried"]) < CODES_RETRY_HOURS * 3600:
        return True
    if not (codes_dir() / "Finance.cod").is_file() or not meta.get("fetched"):
        return False
    return now - float(meta["fetched"]) < CODES_MAX_AGE_DAYS * 86400


def fetch_dart_codes(timeout: int = 30, force: bool = False) -> dict:
    if not force and codes_fresh():
        return {"ok": True, "skipped": True}
    d = codes_dir()
    d.mkdir(parents=True, exist_ok=True)
    got: list[tuple[str, bytes]] = []
    try:
        for sub, rel in DART_CODE_FILES.items():
            req = urllib.request.Request(f"{DART_BASE}/{rel}", headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout, context=_ctx()) as r:
                blob = r.read()
            if blob[:2] != b"PK":
                raise ValueError(f"{rel}: 묶음 파일이 아님")
            got.append((sub, blob))
    except Exception as e:
        (d / "_meta.json").write_text(json.dumps({**_codes_meta(), "tried": time.time()}), encoding="utf-8")
        return {"ok": False, "reason": f"계정코드를 받지 못했습니다({type(e).__name__})"}
    files = []
    for sub, blob in got:
        dest = d / sub if sub else d
        dest.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            for n in z.namelist():
                name = Path(n.replace("\\", "/")).name
                if n.endswith("/") or not name.lower().endswith(".cod"):
                    continue
                (dest / name).write_bytes(z.read(n))
                files.append(f"{sub}/{name}" if sub else name)
    (d / "_meta.json").write_text(json.dumps({"fetched": time.time(), "files": len(files)}), encoding="utf-8")
    return {"ok": True, "files": files}


def _codes_quietly(timeout: int) -> None:
    try:
        fetch_dart_codes(timeout=min(timeout, 15))
    except Exception:
        pass


KRX_RECEIVE_NOTE = (
    "거래소 서식은 이 프로그램이 대신 받아올 수 없습니다 — 거래소 로그인이 브라우저 "
    "보안모듈에 묶여 있어 서버가 흉내 낼 수 없습니다. 그래서 거래소 공시 시스템에 "
    "로그인한 창에서 개발자도구(F12) 콘솔에 스크립트를 붙여넣어 실행하고, 그 창이 "
    "받은 서식을 이쪽으로 보내는 방식을 씁니다."
)


def receive_krx(code: str, ver: str, filename: str, blob: bytes, fetched: str = "") -> dict:
    code = str(code).strip()
    if not code or not blob:
        return {"ok": False, "reason": "코드와 내용이 필요합니다."}
    head = blob[:4000]
    lowered = head[:400].decode("utf-8", errors="replace").lower()
    if b"XForm" not in head and (lowered.lstrip().startswith(("<html", "<!doctype"))):
        return {"ok": False, "reason":
                "서식이 아니라 로그인/오류 페이지가 도착했습니다 — KIND 에 로그인한 "
                "탭에서 다시 실행하세요."}
    dest = _dir("krx") / code
    dest.mkdir(parents=True, exist_ok=True)
    name = Path(filename).name or f"{code}({ver}).xfm"
    ext = Path(name).suffix.lower()
    state = "new"
    if ext in (".xfm", ".txt"):
        olds = sorted(dest.glob("*" + ext))
        if olds:
            try:
                same = len(olds) == 1 and olds[0].name == name and olds[0].read_bytes() == blob
            except OSError:
                same = False
            if same:
                return {"ok": True, "code": code, "version": ver, "file": name, "size": len(blob), "state": "same"}
            state = "revised"
            prev = dest / "_prev"
            prev.mkdir(exist_ok=True)
            for old in olds:
                try:
                    old.replace(prev / old.name)
                except OSError:
                    old.unlink(missing_ok=True)
    (dest / name).write_bytes(blob)
    if ext == ".txt":
        return {"ok": True, "code": code, "version": ver, "file": name, "size": len(blob), "state": state}
    (dest / "_meta.json").write_text(
        json.dumps({"code": code, "version": ver,
                    "fetched": fetched or time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "via": "server" if fetched else "browser"}, ensure_ascii=False), encoding="utf-8")
    try:
        (_dir("krx") / "_index.json").unlink(missing_ok=True)
    except Exception:
        pass
    return {"ok": True, "code": code, "version": ver, "file": name,
            "size": len(blob), "state": state}


def krx_held(code: str) -> dict:
    d = _dir("krx") / str(code)
    files = sorted(d.glob("*.xfm")) if d.is_dir() else []
    if not files:
        return {}
    f = files[0]
    meta = {}
    try:
        meta = json.loads((d / "_meta.json").read_text(encoding="utf-8"))
    except Exception:
        meta = {}
    v = re.search(r"\(([^)]+)\)\.xfm$", f.name)
    fetched = str(meta.get("fetched") or "")
    if not fetched:
        try:
            fetched = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(f.stat().st_mtime))
        except OSError:
            fetched = ""
    return {"version": v.group(1) if v else str(meta.get("version") or ""), "fetched": fetched}


def krx_saved_date() -> str:
    d = _dir("krx")
    if not d.is_dir():
        return ""
    newest = ""
    for sub in d.iterdir():
        if not sub.is_dir() or sub.name in ("lib", "attach"):
            continue
        day = ""
        try:
            day = str(json.loads((sub / "_meta.json").read_text(encoding="utf-8")).get("fetched") or "")[:10]
        except Exception:
            day = ""
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
            try:
                ts = max((f.stat().st_mtime for f in sub.glob("*.xfm")), default=0)
                day = time.strftime("%Y-%m-%d", time.localtime(ts)) if ts else ""
            except OSError:
                day = ""
        newest = max(newest, day)
    return newest


def version_key(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", str(v or "")))


def replace_krx(code: str, ver: str, text: str, fetched: str = "") -> dict:
    code = str(code).strip()
    if not code or not text:
        return {"ok": False, "reason": "코드와 내용이 필요합니다."}
    dest = _dir("krx") / code
    dest.mkdir(parents=True, exist_ok=True)
    prev = dest / "_prev"
    for old in list(dest.glob("*.xfm")):
        prev.mkdir(exist_ok=True)
        try:
            old.replace(prev / old.name)
        except OSError:
            old.unlink(missing_ok=True)
    ver = str(ver or "").strip()
    name = f"{code}({ver}).xfm" if ver and re.fullmatch(r"[0-9A-Za-z._-]{1,12}", ver) else f"{code}.xfm"
    return receive_krx(code, ver, name, text.encode("utf-8"), fetched=fetched)


def is_template(body: bytes) -> bool:
    head = body[:300].lstrip()
    if not head.startswith(b"<?xml"):
        return False
    low = body[:2000].lower()
    return (b"anyxform" in low or b"<xh:html" in low
            or b"ax:memolist" in low or b"xf:model" in low)


def import_krx_dir(src: str | Path, overwrite: bool = False) -> dict:
    src = Path(src).expanduser()
    if not src.is_dir():
        return {"ok": False, "reason": f"폴더가 없습니다: {src}"}
    dest_root = _dir("krx")
    dest_root.mkdir(parents=True, exist_ok=True)
    copied = skipped = rejected = 0
    for f in src.rglob("*"):
        if not f.is_file() or f.suffix.lower() not in (".xfm", ".txt"):
            continue
        rel = f.relative_to(src)
        out = dest_root / rel
        if out.exists() and not overwrite:
            skipped += 1
            continue
        try:
            blob = f.read_bytes()
        except Exception:
            rejected += 1
            continue
        if f.suffix.lower() == ".xfm" and not is_template(blob):
            rejected += 1
            continue
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(blob)
        copied += 1
    return {"ok": True, "copied": copied, "skipped": skipped,
            "rejected": rejected, "dest": str(dest_root),
            "codes": len(held("krx"))}


def krx_index(rebuild: bool = False) -> dict:
    d = _dir("krx")
    cache = d / "_index.json"
    fresh = False
    try:
        fresh = cache.exists() and d.stat().st_mtime > cache.stat().st_mtime
    except Exception:
        fresh = False
    if cache.exists() and not rebuild and not fresh:
        try:
            got = json.loads(cache.read_text(encoding="utf-8"))
            empty = not got and any(x.is_dir() and x.name not in ("lib", "attach")
                                    for x in d.iterdir())
            legacy = bool(got) and not any("file_name" in (v or {}) for v in got.values())
            if not empty and not legacy:
                return got
        except Exception:
            pass
    if not d.is_dir():
        return {}
    idx: dict = {}
    for sub in d.iterdir():
        if not sub.is_dir() or sub.name in ("lib", "attach"):
            continue
        for f in sorted(sub.glob("*.xfm")):
            try:
                head = f.read_text(encoding="utf-8", errors="replace")[:3000]
            except Exception:
                continue
            m = re.search(r'title_ko="([^"]+)"', head)
            name = m.group(1) if m else ""
            name = re.sub(r"^\d+_", "", name).strip()
            v = re.search(r"\(([^)]+)\)\.xfm$", f.name)
            idx[sub.name] = {"name": name, "version": v.group(1) if v else "",
                             "file_name": name}
            break
    try:
        from core.forms import taxonomy as _tx
        official = {str(r.get("code")): str(r.get("name") or "")
                    for r in (_tx.load() or []) if isinstance(r, dict) and r.get("code")}
        for code, meta in idx.items():
            nm = official.get(code)
            if nm:
                meta["name"] = nm
    except Exception:
        pass
    try:
        cache.write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:
        pass
    return idx


def _norm_name(v: str) -> str:
    v = re.sub(r"\[[^\]]*\]", "", str(v or ""))
    v = re.sub(r"[\s()·ㆍ,/\-]", "", v)
    return v.replace("보고서", "보고")


def _name_tokens(v: str) -> list[str]:
    return [t for t in re.split(r"[\s()\[\]·ㆍ,/\-]+", str(v or "")) if len(t) >= 2]


def _match_forms(want: str, pool: list[dict]) -> list[dict]:
    w_norm, w_tokens = _norm_name(want), _name_tokens(want)
    if not w_norm:
        return []
    out = []
    for item in pool:
        c_norm = _norm_name(item.get("name"))
        if not c_norm:
            continue
        if w_norm == c_norm:
            score = 100
        elif w_norm in c_norm:
            score = 40
        elif c_norm in w_norm:
            score = 20
        else:
            score = 0
        hits = sum(1 for t in w_tokens if _norm_name(t) in c_norm)
        score += hits * 10
        if score <= 0 or (score < 40 and hits < 2):
            continue
        out.append((score, len(c_norm), item))
    out.sort(key=lambda x: (-x[0], x[1]))
    return [dict(i, score=sc) for sc, _, i in out[:5]]


def find_krx_by_name(name: str) -> list[dict]:
    pool = [{"code": c, **m} for c, m in krx_index().items()]
    return _match_forms(name, pool)


def find_dart_by_name(name: str) -> list[dict]:
    from core.dart import catalog as _c
    try:
        codes = json.loads((_c.catalog_dir() / "codes.json").read_text(encoding="utf-8"))
    except Exception:
        return []
    pool = [{"code": c, "name": m.get("name") or ""}
            for c, m in codes.items() if m.get("kind") == "report"]
    got = _match_forms(name, pool)
    for g in got:
        g["held"] = have("dart", g["code"])
    return got


def load_xfm(code: str) -> str | None:
    d = _dir("krx") / str(code)
    if not d.is_dir():
        return None
    for f in sorted(d.glob("*.xfm")):
        return f.read_text(encoding="utf-8", errors="replace")
    return None

def dart_doc_name(code: str) -> str:
    pth = dart_dst_path(code)
    if not pth:
        return ""
    try:
        head = pth.read_bytes()[:4096].decode("utf-8", errors="replace")
    except Exception:
        return ""
    m = re.search(r"<DOCUMENT-NAME[^>]*>(.*?)</DOCUMENT-NAME>", head, re.S)
    return re.sub(r"\s+", " ", m.group(1)).strip() if m else ""


def dart_units(code: str) -> list[dict]:
    pth = dart_dst_path(code)
    if not pth:
        return []
    out = []
    for f in sorted(pth.parent.glob("*.dsl")) + sorted(pth.parent.glob("*.dslx")):
        raw = f.name.split("#", 1)[1] if "#" in f.name else f.name
        raw = re.sub(r"\.dslx?$", "", raw)
        out.append({"name": re.sub(r"^[0-9_]+", "", raw).strip() or raw, "file": f.name})
    return out

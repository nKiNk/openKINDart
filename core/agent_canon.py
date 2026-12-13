from __future__ import annotations

import json
import re
from pathlib import Path

from core.config import home

_SHAPES: dict = {}
_CC_KEYS = {"c": "고유번호 8자리", "s": "종목코드(비상장은 빈 값)", "n": "회사명", "m": "시장", "d": "DART 변경일"}
_ENV: dict = {}
_PACKAGES = ("pandas", "numpy", "scipy", "openpyxl", "xlsxwriter", "matplotlib", "lxml", "bs4", "requests",
             "httpx", "statsmodels", "sklearn", "yaml", "docx", "pptx", "PIL")


def _cached(path: Path, build):
    try:
        st = path.stat()
    except OSError:
        return None
    key = (st.st_mtime_ns, st.st_size)
    hit = _SHAPES.get(str(path))
    if hit and hit[0] == key:
        return hit[1]
    try:
        value = build(path)
    except Exception:
        value = None
    _SHAPES[str(path)] = (key, value)
    return value


def _short(row, limit: int = 220) -> str:
    text = json.dumps(row, ensure_ascii=False, separators=(",", ":"))
    return text if len(text) <= limit else text[:limit] + "…"


def _corp_codes_shape(path: Path) -> list[str]:
    import gzip
    with gzip.open(path, "rt", encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, dict) and isinstance(data.get("rows"), list) and data["rows"] and isinstance(data["rows"][0], dict):
        rows = data["rows"]
        keys = list(rows[0].keys())
        listed = next((r for r in rows if r.get("s")), rows[0])
        cols = " · ".join(f"{k}={_CC_KEYS[k]}" if k in _CC_KEYS else k for k in keys)
        top = ", ".join(f'"{k}"' for k in data.keys())
        return [f"(gzip JSON · 맨 위 {{{top}}} · rows {len(rows):,}건"
                + (f" · 갱신 {data.get('updated')}" if data.get("updated") else "") + ")",
                f"  rows 한 행의 열: {cols}. 예: {_short(listed)}",
                '  읽기: rows = json.load(gzip.open(경로, "rt", encoding="utf-8"))["rows"] · 같은 이름이 여럿이면 종목코드가 있는 행이 상장사다.']
    if isinstance(data, dict) and data:
        k, v = next(iter(data.items()))
        return [f"(gzip JSON · 사전 {len(data):,}건 · 예: {_short({k: v})})"]
    if isinstance(data, list) and data:
        return [f"(gzip JSON · 목록 {len(data):,}건 · 예: {_short(data[0])})"]
    return []


def _listed_shape(path: Path) -> list[str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data.get("companies") if isinstance(data, dict) else None
    if not (isinstance(rows, list) and rows and isinstance(rows[0], dict)):
        return []
    count: dict = {}
    for r in rows:
        for k in r:
            count[k] = count.get(k, 0) + 1
    every = [k for k, n in count.items() if n == len(rows)]
    some = [k for k, n in count.items() if n < len(rows)]
    markets = sorted({str(r.get("market") or "") for r in rows} - {""})[:8]
    named = [r for r in rows if r.get("name") and r.get("corp_code")] or rows
    latest = max(named, key=lambda r: str(r.get("listing_date") or ""))
    top = ", ".join(f'"{k}"' for k in data.keys())
    stamp = " · ".join(f"{label} {data[k]}" for k, label in (("updated", "갱신"), ("markets_updated", "시장 갱신")) if data.get(k))
    out = [f"(JSON · 맨 위 {{{top}}} · companies {len(rows):,}곳" + (f" · {stamp}" if stamp else "") + ")",
           "  모든 행의 열: " + ", ".join(every) + (" · 일부 행에만: " + ", ".join(some) if some else ""),
           (f"  market 값: {', '.join(markets)} · " if markets else "  ") + f"가장 최근 상장 행: {_short(latest)}",
           "  갱신일 뒤에 상장한 회사는 여기에 없다 — 그런 회사는 krx_listings 로 받고 시세는 종목코드로 조회한다."]
    return out


def _environment() -> str:
    try:
        from core.automations.runner import _python_exe
        py = _python_exe()
    except Exception:
        py = ""
    if not py:
        return ""
    if py not in _ENV:
        import subprocess
        code = ("import importlib.util,json,sys;"
                f"print(json.dumps({{'v':sys.version.split()[0],'have':[m for m in {list(_PACKAGES)!r} if importlib.util.find_spec(m)]}}))")
        try:
            r = subprocess.run([py, "-c", code], capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=15, stdin=subprocess.DEVNULL)
            _ENV[py] = json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else {}
        except Exception:
            _ENV[py] = {}
    info = _ENV[py]
    line = f"- 셸의 파이썬: {py}" + (f" (버전 {info['v']})" if info.get("v") else "") + " — 환경변수 KINDART_PYTHON 과 같은 값이라 경로를 찍어 확인하지 않아도 된다."
    if info.get("have") is not None and info.get("v"):
        have = [m for m in _PACKAGES if m in info["have"]]
        miss = [m for m in _PACKAGES if m not in info["have"]]
        line += (" 설치된 패키지: " + (", ".join(have) or "없음") + "."
                 + (" 없는 패키지: " + ", ".join(miss) + "." if miss else ""))
    return line


def _tool_usage(path: Path) -> str:
    src = path.read_text(encoding="utf-8")
    args = []
    for seg in src.split("add_argument(")[1:]:
        seg = seg.split("parse_args", 1)[0]
        m = re.match(r'\s*"(--[A-Za-z0-9-]+)"', seg)
        if not m or m.group(1) == "--key":
            continue
        name = m.group(1)
        if "store_true" in seg:
            args.append(f"[{name}]")
            continue
        c = re.search(r"choices=\[([^\]]*)\]", seg)
        d = re.search(r'default=(?:"([^"]*)"|([0-9]+))', seg)
        h = re.search(r'help="([^"]*)', seg)
        hint = h.group(1) if h else ""
        if c:
            value = "|".join(x.strip().strip('"') for x in c.group(1).split(","))
        elif d and (d.group(1) or d.group(2)):
            value = d.group(1) or d.group(2)
        elif "YYYYMMDD" in hint:
            value = "YYYYMMDD"
        elif re.search(r"[A-Z]~[A-Z]", hint):
            value = re.search(r"[A-Z]~[A-Z]", hint).group(0)
        elif "CSV" in hint:
            value = "파일.csv"
        else:
            value = "값"
        args.append(f"{name} {value}" if "required=True" in seg else f"[{name} {value}]")
    doc = re.search(r'"""(.+?)(?:\n|""")', src)
    return f'  · "$KINDART_PYTHON" tools/{path.name} ' + " ".join(args) + (f" — {doc.group(1).strip()[:70]}" if doc else "")


def repo_note() -> str:
    try:
        from core.research_repo import repo_root
        root = repo_root()
        if not root.is_dir():
            return ""
        lines = []
        raw = root / "data" / "원문"
        if raw.is_dir():
            n = sum(1 for e in raw.iterdir() if e.is_file())
            lines.append(f"- 공용 원문: {raw}/<접수번호>.xml · {n:,}건. dart_get_document 와 tools/dart_원문수집.py 는 여기 있는 접수번호를 다시 받지 않는다.")
        cache = root / "data" / "목록캐시"
        if cache.is_dir():
            parts = []
            for d in sorted(x for x in cache.iterdir() if x.is_dir()):
                days = sorted(f.stem for f in d.glob("*.json"))
                if days:
                    parts.append(f"{d.name} {len(days):,}일({days[0]}~{days[-1]})")
            if parts:
                lines.append(f"- 공시 목록 캐시: {cache}/<유형>/<YYYYMMDD>.json (하루치 목록, 행은 값 배열) · " + " · ".join(parts[:12])
                             + ". tools/dart_전수열거.py 가 있는 날짜는 다시 받지 않는다.")
        tools = sorted((root / "tools").glob("dart_*.py")) if (root / "tools").is_dir() else []
        usage = []
        for t in tools:
            try:
                usage.append(_tool_usage(t))
            except Exception:
                continue
        if usage:
            lines.append("- 수집 도구(저장소 맨 위에서 실행, 인자는 아래가 전부라 소스를 열어 확인하지 않는다):")
            lines += usage
        if not lines:
            return ""
        return "\n".join(["[연구 저장소에 이미 있는 것]"] + lines)
    except Exception:
        return ""


def _ensure_workguide():
    try:
        import sys
        from core.config import Settings
        ws = Path(str(Settings.load().workspace or ""))
        if not ws.is_dir():
            ws = home()
        if not ws.is_dir():
            return None
        wg = ws / "작업지침.md"
        if not wg.exists():
            base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
            tpl = base / "workspace-template" / "작업지침.md"
            if tpl.is_file():
                wg.write_text(tpl.read_text(encoding="utf-8"), encoding="utf-8")
        return wg if wg.exists() else None
    except Exception:
        return None


def canon_note() -> str:
    try:
        lines = ["[로컬 정본 — 이미 있는 것은 다시 받지 마라]"]
        cat = home() / "catalog"
        cc = cat / "corp_codes.json.gz"
        if cc.is_file():
            shape = _cached(cc, _corp_codes_shape) or []
            lines.append(f"- 회사명→DART 고유번호: {cc} " + (shape[0] + " " if shape else "(gzip JSON) ")
                         + "corpCode.xml 재다운로드 금지.")
            lines += shape[1:]
        li = cat / "listed.json"
        if li.is_file():
            shape = _cached(li, _listed_shape) or []
            lines.append(f"- 상장사 목록·시장·업종·상장일·재무 요약: {li} " + (shape[0] if shape else "(JSON)"))
            lines += shape[1:]
        try:
            from core.config import Settings
            bd = Path(str(Settings.load().workspace or "")) / "backdata"
            if bd.is_dir():
                names = sorted(f.stem for f in bd.glob("*.yaml"))
                if names:
                    lines.append(
                        f"- 공용데이터(여러 작업이 공유하는 값 정본): {bd}/*.yaml "
                        f"(dataset {len(names)}종: " + ", ".join(names[:8])
                        + (" …" if len(names) > 8 else "")
                        + "). 문서 값을 채울 때 여기 있는 값을 우선 쓰고, "
                          "재사용 가치가 있는 값은 승격 API 로 등록하라. "
                          "작업 소스/ 에 공용데이터_*.csv 사본이 있으면 그것부터 읽어라.")
        except Exception:
            pass
        kb = home() / "knowledge.db"
        if kb.is_file():
            lines.append(f"- 작성기준·해설서·거래소 규정·기재요령 색인: {kb} "
                         "· guide_bundle 묶음 조회 / search_guide 단건 조회")
        fx = home() / "forms"
        if fx.is_dir():
            lines.append(f"- 서식 원본(.xfm/.dst/기재요령): {fx}/")
        wg = _ensure_workguide()
        if wg:
            lines.append(f"- **작업지침(누적 노하우): {wg} — 작업 전 먼저 읽어라.** "
                         "작업 중 확인한 비자명 사실(우회 경로·데이터 함정·캐비엇)은 "
                         "거기에 3줄 이내로 추가하라(상한 200줄, 넘으면 정리 먼저). "
                         "파일에 못 쓰는 환경이면 보고서 말미 '지침 제안' 절로 남겨라.")
        if len(lines) == 1:
            return ""
        env = _environment()
        if env:
            lines.append(env)
        lines.append("- 위에 없는 데이터만 API 로 증분 수집하라. 수집했으면 산출물로 남겨 "
                     "다음에 재사용할 수 있게 하라.")
        return "\n".join(lines)
    except Exception:
        return ""

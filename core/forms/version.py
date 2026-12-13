from __future__ import annotations

import re
from pathlib import Path

_VER_RE = re.compile(r"<FORMULA-VERSION\b([^>]*)>([^<]*)</FORMULA-VERSION>")
_ADATE_RE = re.compile(r'ADATE="(\d{8})"')
_FILE_VER_RE = re.compile(r"@(\d+)_(\d+)#")


def doc_version(text: str) -> dict:
    m = _VER_RE.search(text or "")
    if not m:
        return {"version": "", "date": ""}
    d = _ADATE_RE.search(m.group(1) or "")
    return {"version": m.group(2).strip(), "date": d.group(1) if d else ""}


def form_version(code: str) -> str:
    try:
        from core.forms import store
        d: Path = store._dir("dart") / str(code)
    except Exception:
        return ""
    if not d.is_dir():
        return ""
    vers = set()
    for p in d.iterdir():
        m = _FILE_VER_RE.search(p.name)
        if m:
            vers.add(f"{m.group(1)}.{m.group(2)}")
    return max(vers, key=lambda v: tuple(int(x) for x in v.split("."))) if vers else ""


def compare(text: str, code: str | None) -> dict | None:
    dv = doc_version(text)
    fv = form_version(code or "")
    if not dv["version"] or not fv:
        return None
    return {"doc": dv["version"], "doc_date": dv["date"], "form": fv, "same": dv["version"] == fv}


def notice(cmp: dict | None) -> str:
    if not cmp or cmp.get("same"):
        return ""
    date = cmp.get("doc_date") or ""
    date = f"{date[:4]}-{date[4:6]}-{date[6:]}" if len(date) == 8 else date
    return (f"문서의 서식 판 {cmp['doc']}({date})이 현재 서식 판 {cmp['form']}과 다릅니다. "
            "새 회차는 현재 서식의 빈 문서에서 시작하고 이 문서는 참고 자료로 두세요.")


def agent_hint(cmp: dict | None) -> str:
    n = notice(cmp)
    return n and (n + " 새 서식은 register_form 으로 등록하고, 절 제목이 같은 표는 통째로, "
                  "입력필드는 코드로 옮기며 못 맞춘 것은 review 에 남긴다.")

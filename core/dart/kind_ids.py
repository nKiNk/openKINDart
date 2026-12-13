from __future__ import annotations

import json
from pathlib import Path

SEEN = Path(".agent-results") / "kind_seen.json"
KEEP = 30000
NOTE = ("kind_acptno 는 거래소(KIND) 번호다. DART 접수번호가 아니므로 dart_get_document·dart_get_section 에 넣지 마라"
        "(같은 숫자의 DART 문서는 다른 회사 것이다). DART 원문은 dart_list_disclosures 로 회사·기간을 정해 rcept_no 를 구한다.")


def _load(workspace) -> dict:
    try:
        data = json.loads((Path(workspace) / SEEN).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def remember(workspace, hits) -> None:
    if not workspace:
        return
    try:
        seen = _load(workspace)
        for h in hits or []:
            no = str(h.get("acptno") or "")
            if no:
                seen[no] = f"[{h.get('company') or ''}] {h.get('title') or ''}"[:120]
        if len(seen) > KEEP:
            seen = dict(list(seen.items())[-KEEP:])
        from core.fsatomic import write_text
        write_text(Path(workspace) / SEEN, json.dumps(seen, ensure_ascii=False))
    except Exception:
        pass


def lookup(workspace, numbers) -> dict:
    if not workspace:
        return {}
    seen = _load(workspace)
    return {str(n): seen[str(n)] for n in numbers or [] if str(n) in seen} if seen else {}


def all_kind(workspace, numbers) -> dict | None:
    nums = [str(n) for n in numbers or []]
    if len(nums) < 2:
        return None
    hit = lookup(workspace, nums)
    if len(hit) < len(set(nums)):
        return None
    return {"ok": False, "code": "kind_number", "error": "보낸 번호가 모두 KIND 검색 결과의 kind_acptno 다. " + NOTE,
            "examples": [{"number": n, "kind": hit[n]} for n in nums[:3]],
            "next": "KIND 목록의 회사·날짜로 dart_list_disclosures 를 불러 rcept_no 를 얻은 뒤 다시 보내라."}


def warn(label: str) -> str:
    return f"이 번호는 KIND 검색 결과의 kind_acptno 였다(KIND: {label}). " + NOTE

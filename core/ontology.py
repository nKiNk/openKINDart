from __future__ import annotations

import re
import sys
from functools import lru_cache
from pathlib import Path


def root() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    return base / "data" / "reference" / "ontology"


def _parse(text: str) -> dict | None:
    m = re.match(r"---\n(.*?)\n---\n(.*)", text, re.S)
    if not m:
        return None
    head, body = m.group(1), m.group(2).strip()
    meta = {}
    for line in head.splitlines():
        k, _, v = line.partition(":")
        v = v.strip()
        if v.startswith("[") and v.endswith("]"):
            v = [x.strip().strip('"') for x in v[1:-1].split(",") if x.strip()]
        meta[k.strip()] = v
    if not meta.get("id"):
        return None
    meta.setdefault("aliases", []); meta.setdefault("links", [])
    meta["body"] = body
    return meta


@lru_cache(maxsize=1)
def pages() -> dict[str, dict]:
    out = {}
    d = root()
    if d.is_dir():
        for p in sorted(d.glob("*.md")):
            pg = _parse(p.read_text(encoding="utf-8"))
            if pg:
                out[pg["id"]] = pg
    return out


GENERIC = {"왜", "설명", "정리", "답변", "표로", "사례", "알려줘", "결정", "처분", "취득", "정보", "자료", "확인"}


def check() -> list[str]:
    ps = pages()
    bad = [f"{i} → {l} 없음" for i, p in ps.items() for l in p["links"] if l not in ps]
    bad += [f"{i} 동의어 없음" for i, p in ps.items() if not p["aliases"]]
    bad += [f"{i} 동의어 '{a}' 부적합" for i, p in ps.items() for a in p["aliases"]
            if _norm(a) in GENERIC or len(_norm(a)) < 2 or "," in a]
    bad += [f"{i} 자기 자신을 가리킴" for i, p in ps.items() if i in p["links"]]
    return bad


def index() -> str:
    ps = pages()
    by = {}
    for i, p in ps.items():
        by.setdefault(p.get("type", ""), []).append(f"{i}({p.get('title', '')})")
    return "\n".join(f"- {t}: " + " · ".join(v) for t, v in by.items())


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", str(s or "")).lower()


def select(question: str, limit: int = 18) -> list[str]:
    ps = pages()
    q = _norm(question)
    raw = str(question or "").lower()
    score = {}
    for i, p in ps.items():
        hits = sum(1 for a in p["aliases"] if _norm(a) and
                   (_norm(a) in q if len(_norm(a)) > 3 else a.lower() in raw))
        if hits:
            score[i] = hits + (2 if p.get("type") == "질문유형" else 0)
    chosen = [i for i, _ in sorted(score.items(), key=lambda kv: -kv[1])]
    for i in list(chosen):
        for l in ps[i]["links"]:
            if l in ps and l not in chosen and (ps[i].get("type") == "질문유형" or ps[l].get("type") == "원천"):
                chosen.append(l)
    always = [i for i in ("rule.답변원칙", "api.opendart규칙") if i in ps]
    rest = [i for i in chosen if i not in always]
    return rest[:max(0, limit - len(always))] + always


def render(question: str) -> str:
    ps = pages()
    if not ps:
        return ""
    lines = ["[온톨로지 목차 — 필요한 쪽은 id 로 consult_expert 에 물어볼 수 있다]", index(), ""]
    lines.append("[이 질문과 관련된 쪽]")
    for i in select(question):
        p = ps[i]
        body = p["body"]
        lines.append(f"## {i} — {p.get('title', '')}\n{body}\n관계: {', '.join(p['links']) or '없음'}")
    return "\n".join(lines)


def answer_musts(question: str) -> str:
    ps = pages()
    out = []
    for i in select(question):
        p = ps.get(i) or {}
        if p.get("type") == "질문유형":
            m = re.search(r"답변 필수:(.*)", p.get("body", ""))
            if m:
                out.append(f"- {p.get('title', i)}: {m.group(1).strip()}")
    common = (ps.get("rule.답변원칙") or {}).get("body", "")
    head = "[답변 필수 — 하나라도 빠지면 품질 미달]\n" + (common + "\n" if common else "")
    return head + ("[이 유형에만 해당]\n" + "\n".join(out) if out else "")

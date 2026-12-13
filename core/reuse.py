"""Local preflight and per-execution measurements for research and document jobs."""
from collections import Counter, defaultdict
from dataclasses import dataclass, field
import re
import sqlite3
import threading
import time

# Only these fixed checks can cross task boundaries. Never turn user input or
# model output into standing instructions.
_CHECKS = {
    "scope": (r"연결|별도|개별|CFS|OFS", "연결·별도 구분을 원문과 대조"),
    "unit": (r"단위|원화|천원|백만원|억원|통화|환산", "원문 단위와 통화, 환산 배수를 대조"),
    "period": (r"누적|당기|전기|기준일|기간|분기|회계연도", "기준일과 당기·누적·비교 기간을 대조"),
    "revision": (r"정정|원공시|접수번호", "원공시와 정정공시의 접수번호·시점 확인"),
    "count": (r"전수|누락|대상 수|건수|중복|미확인", "대상·완료·제외·미확인 건수와 중복 대조"),
    "math": (r"검산|계산|분모|분자|수수료율|합계|산식", "원자료로 산식·분모·합계 재검산"),
    "source": (r"출처|근거|인용", "인용 위치와 원문 수치 확인"),
    "original": (r"원본|덮어쓰|파일 형식|산출물", "원본 보존과 요청 파일 형식·내용 확인"),
}
_TOPICS = {
    "financial": r"재무|매출|영업이익|순이익|손익|자산|부채|주석|account_nm|fs_div",
    "listing": r"상장|예비심사|공모|주관사|인수수수료|ipo|listing_date|underwriter",
    "bond": r"사채|전환가|신주인수권|희석|cv_prc",
    "report": r"사업보고서|분기보고서|반기보고서|이월|정기보고서",
    "shares": r"자기주식|자사주|지분|주식소유",
    "meeting": r"주총|주주총회|소집공고",
    "excel": r"엑셀|xlsx|시트|셀주소",
    "audit": r"감사보고서|감사의견|외부감사",
    "tax": r"세법|법인세|세무|부가세",
}
_CORRECTION = re.compile(r"틀렸|잘못|오류|빠졌|누락됐|실수|착오|다시 확인|고쳐|아니라|말고|수정해")
_FRESH = re.compile(r"최신|실시간|현재 기준|오늘 기준|정정\s*(?:공시|여부|내역|반영|확인)|재조회|다시\s*(?:수집|조회)|캐시\s*무시")
_SKIP = set("분석 조사 비교 조회 자료 기업 회사 대상 사례 확인 요청 결과 공시 알려줘 해줘 보고서 정리 목록 데이터".split())


def topics(text):
    return {key for key, pattern in _TOPICS.items() if re.search(pattern, text or "", re.I)}


def ranker(question):
    words = set(re.findall(r"[가-힣a-z]{2,}|\d{4,}", question.lower()[:2000])) - _SKIP
    terms = {re.sub(r"(?:에서|으로|들의|별로|까지|부터|을|를|의|과|와|별|은|는)$", "", w)
             for w in words if not w.isdigit()}
    keys = {w for w in terms if len(w) >= 2 and w not in _SKIP}
    years = {w for w in words if w.isdigit()}
    domains = topics(question)

    def score(text):
        text = text.lower()
        matched = sum(min(6, len(k)) for k in keys if k in text)
        matched += 2 * len(domains & topics(text))
        return matched + sum(y in text for y in years) if matched else 0
    return score


def remember(question, *, context="", problem=""):
    """Store check categories, never names, numbers, prompts or exception text."""
    if not problem and not _CORRECTION.search(question):
        return
    tags = topics(question) or topics(context)
    checks = [k for k, (pattern, _) in _CHECKS.items() if re.search(pattern, problem or question, re.I)]
    if not tags or not checks:
        return
    from core import research_store as rs
    try:
        with rs._conn() as db:
            db.execute("CREATE TABLE IF NOT EXISTS reuse_checks(topic TEXT, item TEXT, updated REAL, "
                       "PRIMARY KEY(topic,item))")
            db.executemany("INSERT OR REPLACE INTO reuse_checks VALUES(?,?,?)",
                           [(t, k, time.time()) for t in tags for k in checks])
    except (OSError, sqlite3.Error):
        pass


def reminders(question):
    from core import research_store as rs
    tags = topics(question)
    if not tags or not rs.db_path().is_file():
        return ""
    try:
        with rs._conn() as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='reuse_checks'").fetchone():
                return ""
            rows = db.execute("SELECT topic,item FROM reuse_checks ORDER BY updated DESC")
            items = list(dict.fromkeys(_CHECKS[k][1] for t, k in rows if t in tags and k in _CHECKS))
        return "\n[유사 업무에서 지적된 점검 사항] " + " · ".join(items) if items else ""
    except (OSError, sqlite3.Error):
        return ""


def route_summary(records, score):
    from core.research_store import REMOTE_TOOLS
    groups = defaultdict(list)
    for r in records:
        if not isinstance(r, dict) or type(r.get("success")) is not bool or not score(str(r.get("question", ""))):
            continue
        tools = r.get("by_tool")
        if not isinstance(tools, dict):
            continue
        key = tuple(sorted(set(tools) & set(REMOTE_TOOLS)))
        if key and all(type(r.get(k)) in (float, int) and r[k] >= 0 for k in ("seconds", "remote")):
            groups[key].append(r)
    ranked = []
    for key, runs in groups.items():
        ok = sum(r["success"] for r in runs)
        n = len(runs)
        seconds = sum(r["seconds"] for r in runs) / n
        calls = sum(r["remote"] for r in runs) / n
        # Smooth single-run success rates so a single lucky run cannot dominate.
        ranked.append((-(ok + 1)/(n + 2), calls, seconds,
                       f"{'+'.join(key)} 완료 {ok}/{n} · 평균 도구 호출 {calls:.1f}회 · 평균 {seconds:.1f}초"))
    if not ranked:
        return ""
    return "\n[유사 조사 실행 이력 · 범위와 근거 품질이 같을 때만 참고]\n" + "\n".join(
        row[-1] for row in sorted(ranked)[:3])


@dataclass
class Review:
    catalog: str = ""
    candidates: tuple = ()
    fresh: bool = False
    refreshed: set = field(default_factory=set)
    tools: Counter = field(default_factory=Counter)
    counts: Counter = field(default_factory=Counter)
    lock: object = field(default_factory=threading.Lock)

    def requires_refresh(self, key):
        with self.lock:
            return self.fresh and key not in self.refreshed

    def mark_current(self, key):
        if self.fresh:
            with self.lock:
                self.refreshed.add(key)

    def error(self, reuse, collecting):
        if not self.candidates or not collecting:
            return ""
        if any(name in reuse for name in self.candidates) or re.search(
                r"정정|최신|만료|누락|불일치|갱신|원문 대조|"
                r"(기간|시점|기준일|대상|컬럼|항목|범위|근거|열).{0,24}"
                r"(다르|달라|맞지|부족|없|미포함|제외|미확인|불명|필요|상이|검증|대조|재확인)", reuse):
            return ""
        return "기존 표 후보가 있습니다. reuse에 사용할 표 이름 또는 다시 조회하는 구체적인 사유를 적으세요."

    def summary(self):
        with self.lock:
            counts = self.counts.copy()
        parts = []
        for source in ("OpenDART", "KIND"):
            hits, calls = counts[source], counts[source + "_calls"]
            if hits + calls:
                parts.append(f"{source} 조회 {hits+calls}건 중 저장 자료 재사용 {hits}건 · 신규 조회 {calls}건")
        if counts["extract"]:
            parts.append(f"기존 추출 결과 재사용 {counts['extract']}건")
        return " / ".join(parts)


def evidence_hint(question):
    """Use indexed identifiers only. No unbounded scans of full filing text."""
    from core import research_store as rs
    ids = re.findall(r"(?<!\d)(\d{14}|\d{8})(?!\d)", question)
    if not ids or not rs.db_path().is_file():
        return ""
    found = []
    with rs._conn() as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='evidence_facts'").fetchone():
            return ""
        for value in list(dict.fromkeys(ids))[:12]:
            column = "issuer" if len(value) == 8 else "receipt"
            row = db.execute(f"""SELECT 1 FROM evidence_facts f
                JOIN evidence_heads h ON h.id=f.source_id
                WHERE f.{column}=? LIMIT 1""", (value,)).fetchone()
            if row:
                found.append(f"{column}={value}")
    if not found:
        return ""
    return "\n[저장 근거 후보] evidence_query로 먼저 대조하고 기준일과 정정 관계를 확인하라. " + ", ".join(found)


def begin(question, *, research=False, context=""):
    from core import execution, research_store as rs
    question, context = question or "", context or ""
    local_only = re.search(r"(?:기존|저장|로컬)\s*(?:된\s*)?(?:자료|데이터|캐시)만|재조회\s*(?:금지|하지)", question)
    review = Review(fresh=bool(_FRESH.search(question) and not local_only))
    execution.set_review(review)
    remember(question, context=context)
    query = (question + " " + context[:200]).strip()
    if research:
        try:
            review.catalog = rs.catalog_text(question=query, review=review)
            review.catalog += evidence_hint(query)
        except (OSError, ValueError, sqlite3.Error):
            review.catalog += "\n[자료 목록 확인 실패 · 보유 자료가 없다고 단정하지 말 것]"
    review.catalog += reminders(query)
    if review.fresh:
        review.catalog += "\n[최신성 확인] 정정·추가 제출과 기준일을 확인하고 이전 조회 결과만으로 현재 값을 확정하지 마라."
    return review


def measure(source, hits, calls, extracted=0):
    from core import execution
    review = execution.review()
    if review:
        with review.lock:
            review.counts.update({source: hits, source + "_calls": calls, "extract": extracted})

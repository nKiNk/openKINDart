"""Shared request scope, standard routes and completion checks."""
from __future__ import annotations

from datetime import date
from pathlib import Path
import re

from core import artifacts, calculations, execution

PLAN_TIMEOUT = 180
DATA = re.compile(r"(?:19|20)\d{2}\s*년|\d+\s*개\s*년|사례|목록|추이|차트|그래프|표로|엑셀|xlsx|csv|전수|수집|주가|재무제표|손익계산서|재무상태표|현금흐름표|예비심사|신규상장|공시\s*검색", re.I)
CENSUS = re.compile(r"전수|빠짐없이|모든\s*(?:기업|공시|회사)")
FORMATS = {".xlsx": r"엑셀|xlsx", ".csv": r"csv", ".hwpx": r"hwpx", ".pdf": r"pdf",
           ".docx": r"docx|(?<![가-힣])워드", ".pptx": r"pptx|파워포인트"}
ROUTES = (
    (r"이월|다음\s*(?:분기|회차)", "dsd-edit", "원본 보존 → 회차·비교기간 구분 → 미확정 값 분리 → 변경 범위와 구조 대조"),
    (r"주석|점검표", "disclosure-checklist", "회계기준·연결 여부와 기준일 확인 → 문항별 주석 위치 대조 → 누락·미확인 구분"),
    (r"엑셀|DSD|소집공고|문서\s*수정", "dsd-edit", "대상 문서·표·셀 확인 → 원본 보존 → 변경 전후 값과 단위·합계·연결 대조"),
    (r"상장|예비심사|주관사", "k-dart", "청구일·상장일 기준 구분 → 거래소 목록 → 트랙·수수료 원문 확인 → 분모·미확인 건 검산"),
    (r"공시.*주가|주가.*공시", "disclosure-event-study", "사건일 확정 → 거래일 정렬 → 수익률 산출 → 거래정지·결측 확인"),
    (r"주가|시세", "korean-stock-search", "종목코드 확인 → 거래일별 시세 → 결측 검증"),
    (r"뉴스|기사", "naver-news-search", "기간·검색식 확정 → 기사 중복 제거 → 보도일과 원문 확인"),
    (r"법령|판례|규정|작성기준", "", "기준일 확정 → 공식 원문과 개정 이력 → 적용 조문과 인용 대조"),
    (r"재무|매출|영업이익", "k-dart", "기업·결산기 확정 → 연결·별도 및 누적 구분 → 단위 환산과 검산"),
    (r"공시|사례|전수", "k-dart", "기간·유형·시장 확인 → 목록과 정정 이력 연결 → 원문 대조 → 중복·누락 검산"),
)


def formats(question):
    return [suffix for suffix, term in FORMATS.items()
            if re.search(rf"(?:{term})(?:\s*파일)?(?:으?로|(?:을|를)?\s*(?:생성|저장|출력|만들|작성|내보내|주세요))", question, re.I)
            and not re.search(rf"(?:{term})(?:\s*파일)?(?:을|를)?\s*(?:읽|참고|분석|입력|첨부|검토|열어)", question, re.I)]


def routes(question, document=False):
    for pattern, skill, steps in ROUTES:
        if skill == "dsd-edit" and not document:
            continue
        if re.search(pattern, question, re.I):
            yield skill, steps


def select_policy(policy, question):
    """Keep common constraints; omit instructions for unrelated specialist operations."""
    if not question:
        return policy
    if not re.search("이월|다음|직전|회차|전기|기간 변경|롤오버", question):
        policy = re.sub(r"(?ms)^\[문서: 이월\].*?(?=^\[문서: 완료\])", "", policy)
    optional = {
        "- 기업과 기간이 확정된 지분증권": "신고서|공모|증권|상장|증자|IPO",
        "- 연도별 재무제표": "재무|매출|손익|영업|이익|현금흐름|계정",
        "- 전환사채 발행조건": "전환|채권|사채|리픽싱|CB",
    }
    return "\n".join(line for line in policy.split("\n")
                     if not any(line.startswith(prefix) and not re.search(pattern, question, re.I)
                                for prefix, pattern in optional.items()))


def brief(question, role="", document=False):
    selected = list(routes(question, document))
    steps = [step for _, step in selected]
    if not steps:
        steps.append("대상·기준일 확인 → 기존 자료 확인 → 필요한 근거만 조회 → 결과 대조")
    if document:
        steps.insert(0, "대상 문서·첨부자료와 변경 허용 범위를 먼저 확인한다.")
        if role in ("검증", "조사"):
            steps.append("원본 편집 금지. 위치와 근거를 포함해 대화에 보고한다.")
    if CENSUS.search(question):
        steps.append("답변에 대상 N건, 완료 N건, 제외 N건, 미확인 N건과 사유를 적고 합계를 대조한다. 근거가 부족하면 부분 완료로 보고한다.")
    if formats(question):
        steps.append("저장 후 열어 볼 산출물 " + ", ".join(formats(question)))
    if calculations.required(question):
        steps.append(calculations.instruction(question))
    if not document:
        steps.append("표와 계산 결과에 원문 링크나 근거 ID를 붙이고, 미확인 범위를 표시한다.")
    return "\n[사전 작업계획]\n" + "\n".join(steps) + "\n"


def scope_errors(question, plan):
    errors = []
    text = str(plan)
    if "단계" in plan:
        text = str({k: v for k, v in plan.items() if not k.startswith("_")})
    elif "outputs" in plan:
        text = " ".join(str(plan.get(k, "")) for k in ("collect", "routes", "outputs", "reuse"))
    if CENSUS.search(question) and not re.search("누락|미확인|모집단|전체 건수|페이지|완전성|대사", text):
        errors.append("전수조사 대상과 누락 확인 방법을 적으세요.")
    if re.search("별도재무|별도 기준", question) and not re.search("별도|OFS", text):
        errors.append("별도재무제표 기준을 계획에 명시하세요.")
    if re.search("연결재무|연결 기준", question) and not re.search("연결|CFS", text):
        errors.append("연결재무제표 기준을 계획에 명시하세요.")
    for suffix in formats(question):
        if not re.search(FORMATS[suffix], str(plan.get("outputs", text)), re.I):
            errors.append(f"요청한 {suffix} 산출물을 계획에 포함하세요.")
    return errors


def standard_plan(question):
    """Only bind unambiguous, complete calendar years to public list queries."""
    match = re.fullmatch(r"\s*((?:19|20)\d{2})년\s*(?:거래소\s*)?(신규\s*상장|상장예비심사|예비심사)"
                         r"(?:\s*(?:기업|회사|청구|현황|목록|조회|건수|통계|정리|해줘|해 줘|알려줘|[.?]))*\s*", question)
    if not match or int(match[1]) >= date.today().year:
        return None
    kind = "예비심사" if "심사" in match[2] else "신규상장"
    args = {"kind": kind, "bgn": match[1] + "0101", "end": match[1] + "1231"}
    return {"판단": f"{match[1]}년 거래소 {kind} 목록을 한 번에 확보하고 건수를 대조한다.",
            "단계": [{"유형": "도구", "도구": "krx_listings", "인자": args,
                    "목적": kind + " 조회", "확인": "기간·누락·중복"}],
            "예상_원격": 1 if kind == "예비심사" else 3, "답변": ["기준 기간", "출처", "결과"]}


def verify(question, summary, files, base, audit=None):
    errors = []
    numeric_claim = re.search(r"(?:평균|증감률|지분율|이익률|소요기간|합계|환산|주당순이익).{0,20}[-+]?\d[\d,.]*\s*(?:일|원|%|백만원|억원)", summary)
    if calculations.required(question) or numeric_claim or (audit and audit.spec):
        errors.extend(audit.verify(summary, files) if audit else ["수치 검산 근거 없음"])
    for suffix in formats(question):
        outputs = [Path(base) / item["path"] for item in files if item["path"].lower().endswith(suffix)]
        if not outputs:
            errors.append(f"{suffix} 산출물 없음")
        for path in outputs:
            if not artifacts.valid_output(path):
                errors.append(f"{path.name} 형식 검사 실패")
    if CENSUS.search(question):
        counts = {}
        plain = summary.replace("**", "").replace("|", " ")
        for label, number in re.findall(r"(대상|완료|제외|미확인)\s*[:：]?\s*(\d[\d,]*)\s*건", plain):
            counts[label] = int(number.replace(",", ""))
        if len(counts) < 4:
            errors.append("대상·완료·제외·미확인 건수 확인 필요")
        elif counts["대상"] != sum(counts[k] for k in ("완료", "제외", "미확인")):
            errors.append("대상 수와 처리 건수 합계 불일치")
        if counts.get("미확인") or "부분 완료" in summary:
            errors.append("미확인 건 재검토 필요")
        if not re.search(r"https?://|\d{14}|거래소|OpenDART|DART|KIND|(?:출처|근거)\s*[:：]\s*\S+", summary, re.I):
            errors.append("전수조사 출처 확인 필요")
    if errors:
        execution.record(" · ".join(errors), "gate")
    return errors

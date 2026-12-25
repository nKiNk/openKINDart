# DART 공시용 Claude Code 스킬 6개와 KINDart MCP 서버

KINDart는 공시 조회부터 DSD 편집과 재무제표 주석 점검까지 작업에 맞는 지침을 Claude Code에 제공합니다. 스킬은 어떤 순서로 무엇을 확인할지 설명하고, MCP 서버는 작업 중 호출할 도구를 제공합니다.

## 어떤 스킬을 쓰면 되나요?

각 이름을 누르면 GitHub에서 실제 SKILL.md 지침을 읽을 수 있습니다.

| 업무 | 기본 스킬 | 확인할 결과 |
|---|---|---|
| DART 공시 검색과 재무정보 조회 | [k-dart](../../data/agent_skills/k-dart/SKILL.md) | 회사 코드, 접수번호, 정정 여부 |
| DART 편집기 파일 수정 | [dsd-edit](../../data/agent_skills/dsd-edit/SKILL.md) | 대상 셀의 수정 전후 값과 원본 보존 여부 |
| 재무제표 공시사항 점검 | [disclosure-checklist](../../data/agent_skills/disclosure-checklist/SKILL.md) | 적용 항목과 주석 근거, 추가 검토 사항 |
| 공시 전후 주가 반응 분석 | [disclosure-event-study](../../data/agent_skills/disclosure-event-study/SKILL.md) | 사건일, 비교 집단, 거래일별 수익률 |
| 국내 상장 종목 검색 | [korean-stock-search](../../data/agent_skills/korean-stock-search/SKILL.md) | 종목코드, 시장 구분과 조회 기준일 |
| 공시 관련 보도 확인 | [naver-news-search](../../data/agent_skills/naver-news-search/SKILL.md) | 기사 날짜와 원문 링크, 공시와 다른 부분 |

종목·뉴스 검색 지침은 외부 조회 서비스를 사용합니다. 공개 자료로 먼저 점검하고 기사 내용은 공시 원문과 대조하세요.

## Claude Code에서 공시 조사를 시작하는 방법

1. [KINDart 실행 파일](https://github.com/nKiNk/openKINDart/releases/latest)을 열고 [Claude Code를 연결](claude-chatgpt.md)합니다. OpenDART 조회에는 본인 인증키를 등록합니다.
2. 새 리서치에서 비교할 회사와 기간을 정합니다. 예를 들어 다음과 같이 요청하세요.

> 두 회사의 최근 사업보고서에서 매출채권 손실충당금 산정 근거를 찾아 줘. 연결 기준으로 접수번호, 주석 번호, 금액 단위와 원문 링크를 표로 만들고 별도 기준은 섞지 마.

3. 원문에서 회사별 한 항목씩 확인합니다. 다음 조사에서는 [이전 자료를 자동으로 찾는 절차](work-history.md)를 활용해 기간을 늘리거나 비교 회사를 추가할 수 있습니다.

## SKILL.md 하나만 복사해도 실행되나요?

KINDart는 [작업 폴더에 스킬을 준비](../../server/agent_skills.py)할 때 함께 필요한 스크립트, OpenDART 클라이언트와 점검표 서식도 배치합니다. 지침 파일만 복사하면 이런 의존 자료가 빠질 수 있습니다.

[내장 MCP 서버](../../server/api/mcp_tools.py)는 실행 중인 KINDart의 작업 ID와 폴더를 사용합니다. 독립 실행용 MCP 패키지로 배포하지 않습니다. 별도 조회 도구가 필요하면 [외부 OpenDART MCP 서버 연결 방법](dart-mcp-guide.md)을 확인하세요.

[DSD 편집 예시](../EXAMPLES.md#dsd-edit) · [공시 전후 주가 분석](../EXAMPLES.md#event-study) · [공시 도구 비교](../DART_OPEN_SOURCE.md)

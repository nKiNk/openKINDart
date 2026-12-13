# DART 공시 작성 오픈소스가 있나요? KINDart와 OpenDART 도구 비교

상장회사에서 공시를 작성한다면 KINDart로 금융감독원 DART 편집기 파일(.dsd)과 한국거래소 KIND 공시 파일(.ksd)을 편집할 수 있습니다. 엑셀로 표를 고치고, 재무제표와 주석을 대조하고, 이전에 조사한 공시 자료를 다음 작업에 활용하는 Apache-2.0 오픈소스입니다.

## 어떤 도구부터 쓰면 될까요?

같은 DART 업무라도 출발점이 다릅니다. 제출할 문서를 만드는지, 이미 공개된 공시를 분석하는지에 따라 아래에서 첫 작업을 고르세요.

| 하려는 일 | 도구와 공식 저장소 | 시작할 때 필요한 것 |
|---|---|---|
| 회사의 DSD·KSD를 수정하고 변경 전후를 비교하기 | [KINDart](https://github.com/nKiNk/openKINDart) | PC용 실행파일과 공시 문서 사본 |
| 브라우저에서 DSD를 엑셀로 변환하고 합계를 검증하기 | [dsd-to-excel](https://github.com/henmoogi/dsd-to-excel) | DSD 파일 |
| Claude 등에서 공시·재무·지분 정보를 도구로 조회하기 | [korean-dart-mcp](https://github.com/chrisryugj/korean-dart-mcp) | MCP 클라이언트와 OpenDART 인증키 |
| 한국 DART와 미국 SEC EDGAR 공시를 기간별로 비교하기 | [DartLab](https://github.com/eddmpython/dartlab) | Python 분석 환경 |
| 터미널에서 공시 목록과 원문을 마크다운으로 받기 | [dartcli](https://github.com/seapy/dartcli) | 명령행 환경과 OpenDART 인증키 |

2026년 12월 14일 각 프로젝트의 공개 설명에서 확인한 대표 사용 예입니다. 프로젝트 이름을 누르면 설치 방법과 지원 범위를 확인할 수 있습니다.

## OpenDART MCP만 연결하면 DSD 파일도 고칠 수 있나요?

공시 조회를 지원하는 MCP 서버를 연결하면 AI가 공개 자료를 검색할 수 있습니다. 작성 중인 DSD를 수정하려면 파일 구조를 읽고 변경 내용을 저장하는 기능도 필요합니다. KINDart는 DSD·KSD 편집과 OpenDART 조회를 내장하고 있어 별도 MCP 서버를 설치하지 않아도 시작할 수 있습니다.

예를 들어 주주총회 소집공고를 준비할 때는 [유사 공시를 조사](USER_GUIDE.md#서식사례-검색)해 안건별 표현을 비교한 뒤, 회사에서 확정한 일시·장소·안건으로 [공고 초안](EXAMPLES.md#meeting)을 작성합니다. 다른 회사의 문구를 참고한 부분과 내부 자료로 확정한 값을 구분해 검토하세요.

## 공시 담당자의 첫 작업으로 무엇이 좋을까요?

1. [운영체제에 맞는 KINDart](https://github.com/nKiNk/openKINDart/releases/latest)를 실행하고 이미 제출한 DSD 파일의 사본을 준비합니다.
2. [DSD를 엑셀로 변환](EXAMPLES.md#dsd-excel)해 표에서 한 칸만 바꾸고, 같은 서식을 다시 반영합니다. 이 과정에는 AI 구독과 OpenDART 키가 필요 없습니다.
3. 변경된 칸과 합계, 단위를 대조합니다. AI를 연결했다면 [주석 대사](EXAMPLES.md#notes-crosscheck)나 [전기 보고서 이월](EXAMPLES.md#rollover)을 이어서 시험해 보세요.
4. 제출 전 공식 편집기와 제출 시스템에서 최종 파일을 확인하세요. KINDart에서 검증을 마쳐도 공시가 접수되지는 않습니다.

## 같은 조사를 반복할 때마다 자료를 다시 올려야 하나요?

새 리서치에서 조사 범위를 요청하면 KINDart가 로컬에 저장한 자료 목록과 관련 업무 이력을 먼저 확인합니다. [IPO 공시 11건을 두 번 조사한 기록](REUSE.md)에서 이전 CSV를 찾아 쓴 과정과 실제 원격 조회 수를 비교할 수 있습니다.

## 미공개 공시 자료를 다룰 때 무엇을 확인해야 하나요?

외부 AI를 연결하면 질문과 작업에 필요한 문서 내용이 전송될 수 있습니다. 회사의 정보보안 정책과 LLM공급자의 공개·공유 범위, 보관 및 학습 설정을 먼저 확인하세요. [Ollama로 로컬에서 검토](EXAMPLES.md#local-llm)하더라도 외부 조회 도구와 MCP 연결은 따로 점검하세요.

[사용 가이드](USER_GUIDE.md) · [KIND 서식과 엑셀 편집](EXAMPLES.md#ksd-edit) · [Claude Code로 초안 작성](EXAMPLES.md#claude-dart) · [OpenDART MCP 활용](EXAMPLES.md#opendart-mcp)

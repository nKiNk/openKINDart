# OpenDART MCP와 KINDart의 차이

공시를 조회하는 MCP 서버는 AI가 사용할 검색 도구를 제공합니다. KINDart는 PC에서 실행하는 공시 업무 프로그램으로, OpenDART 조회와 DSD·KSD 문서 편집, 작업 이력 관리를 함께 제공합니다. 기본 공시 조회에는 별도 MCP 서버 설치가 필요하지 않습니다.

## Claude Code 스킬과 MCP 서버를 모두 설치해야 하나요?

KINDart가 작업 폴더에 [기본 스킬 6개](agent-skills.md)를 준비합니다. 공시 작성 절차는 스킬에서 확인하고, 외부 MCP 서버는 내장 기능에 없는 도구를 쓸 때 연결하세요.

## 어떤 경우에 MCP를 추가하나요?

| 필요한 결과 | 먼저 쓸 기능 |
|---|---|
| 공시 목록과 접수번호 | KINDart 내장 OpenDART 조회 또는 사용 중인 MCP 서버의 검색 도구 |
| 우리 회사 보고서의 수정본 | 문서 작업에서 DSD 또는 KSD 사본 열기 |
| 기관이나 조직에서 별도 제공하는 조회 도구 | 승인된 외부 MCP 서버 등록 |

## MCP 연결을 시험하는 방법

환경설정에서 사용할 서버를 등록하고 Claude Code에서 읽기 도구 이름을 확인합니다. 먼저 공개된 접수번호 한 건을 조회해 DART 원문의 회사명, 보고서명, 정정 여부와 일치하는지 확인하세요.

KINDart가 작업별로 사용하는 내부 도구 연결은 실행 중인 작업 폴더와 작업 ID에 의존합니다. GitHub 릴리스에서는 Windows·macOS·Linux용 앱을 받습니다. 독립 MCP 패키지 설치를 전제로 하지 않습니다.

[서버 연결 실습](../EXAMPLES.md#mcp) · [정정공시 조회 실습](../EXAMPLES.md#opendart-mcp) · [공시 프로그램 비교](../DART_OPEN_SOURCE.md)

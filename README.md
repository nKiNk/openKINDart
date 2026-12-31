# KINDart — DART·KIND 공시 자동화 AI

**KINDart**는 한국거래소 KIND와 금융감독원 DART에서 이름을 딴 오픈소스 공시 도구입니다. PC에서 공시 문서를 작성하고 엑셀과 재무제표를 대조하거나 OpenDART로 공시 사례와 기업을 조사할 수 있습니다.

KINDart의 공식 GitHub 저장소는 [nKiNk/openKINDart](https://github.com/nKiNk/openKINDart)입니다.

**상장회사 공시 담당자와 회계·재무 실무자를 위한 공시 자동화 프로그램입니다.** 금융감독원 전자공시시스템 DART의 편집기 파일(.dsd)과 한국거래소 KIND 공시 파일(.ksd)을 직접 편집합니다. 전기 보고서와 당기 엑셀 정산표로 사업보고서 초안을 만들고 재무제표 본문과 주석을 대조할 수 있습니다.

**쓸수록 업무 경험이 자산으로 쌓입니다.** 새 리서치를 시작하면 AI가 이전 조사 자료와 점검 사항을 먼저 확인합니다. 전에 만든 파일을 직접 찾아줄 필요가 없습니다. [IPO 11건을 조사한 시험](docs/REUSE.md)에서 첫 조사 때 22건이었던 OpenDART 전송은 같은 근거 표를 다시 만들 때 0건이었습니다.

**어떤 지침 때문에 결과가 달라졌는지 확인할 수 있습니다.** 설정 → 고급 → 업무 지식 및 변경 이력에서 제안을 승인하거나 반려하고, 이전 버전을 복원하거나 실행별 지침과 답변을 비교하세요.

**Claude Code로 DART 공시를 조사하고 편집할 수 있습니다.** [기본 에이전트 스킬 6개와 내장 MCP 서버](docs/guides/agent-skills.md)의 역할과 필요한 자료를 확인하세요. OpenDART 조회에는 본인 인증키를 사용합니다.

[DSD·KSD 변환 시험 결과와 한계](docs/guides/verification.md) · [DSD를 엑셀로 변환하기](docs/EXAMPLES.md#dsd-excel) · [전기 보고서 이월하기](docs/EXAMPLES.md#rollover) · [DART 공시 작성 도구와 OpenDART MCP 비교](docs/DART_OPEN_SOURCE.md)

[![최신 버전](https://img.shields.io/github/v/release/nKiNk/openKINDart)](https://github.com/nKiNk/openKINDart/releases/latest)
[![전체 다운로드](https://img.shields.io/github/downloads/nKiNk/openKINDart/total)](https://github.com/nKiNk/openKINDart/releases)
[![GitHub Stars](https://img.shields.io/github/stars/nKiNk/openKINDart)](https://github.com/nKiNk/openKINDart/stargazers)
[![Apache 2.0](https://img.shields.io/badge/license-Apache_2.0-blue)](LICENSE)
[![Windows · macOS · Linux](https://img.shields.io/badge/Windows%20%7C%20macOS%20%7C%20Linux-supported-167568)](https://github.com/nKiNk/openKINDart/releases/latest)

[무료 다운로드](https://github.com/nKiNk/openKINDart/releases/latest) · [공식 홈페이지](https://nkink.github.io/openKINDart/) · [43가지 업무 사례](docs/EXAMPLES.md)

[English](README.en.md) · [사용 가이드](docs/USER_GUIDE.md) · [업무별 예시 요청](docs/EXAMPLES.md) · [FAQ](docs/FAQ.md)

Open-source AI for Korean corporate disclosure automation, financial reporting and company analysis

## 공시업무 AI로 어떤 일부터 시작할까요?

| 하고 싶은 일 | 시작 가이드 |
|---|---|
| 반복해서 조사한 자료와 지침 활용 | [업무 이력이 재작업을 줄이는 방식](docs/guides/work-history.md) · [주간 공시 조회 자동화](docs/guides/disclosure-automation.md) |
| 제출할 공시 문서 준비 | [상장회사 공시 담당자의 도구 선택](docs/guides/disclosure-team.md) · [DART 사업보고서 작성 자동화](docs/guides/dart-annual-report.md) |
| 결산 수치와 주석 검토 | [회계·재무 실무자를 위한 AI](docs/guides/accounting-ai.md) · [로컬 AI로 미공개 자료 검토 준비](docs/guides/local-disclosure.md) |
| AI와 공시 조회 도구 연결 | [ChatGPT·Claude 연결](docs/guides/claude-chatgpt.md) · [OpenDART MCP와 KINDart의 차이](docs/guides/dart-mcp-guide.md) |

**이런 일을 합니다**

문서 작성
- DART 편집기 파일(.dsd)을 편집하고 엑셀파일과 연결
- 빈 칸, 합계 불일치, 전기 대비 급변동을 AI 점검표로 확인
- 사업·분기·반기보고서를 다음 회차로 밀고 전기와 대조
- 거래소 공시 서식을 찾아 작성
- 한국공인회계사회 공시사항 점검표로 주석 점검
- 작업 전과 후의 문서 차이 비교
- 한글(.hwpx) 양식 자동 작성

리서치와 분석
- 전자공시를 기간·유형·회사별로 집계하고 분석
- 공시 서식과 사례를 특정 일자 또는 이벤트 뒤 경과 기간 기준으로 검색
- 공시 전후 주가 반응 비교
- 공시 서식의 개정 전후 수정 사항 비교
- 작성기준·해설서·거래소 규정을 근거로 공시 필요 사항 점검
- 현행 법령 조문, 법령해석례, 판례 조회
- 세법 해석례와 조세심판 결정 분석
- 재무제표와 사채 발행 내역을 표와 차트로 정리

반복 업무
- 자주 하는 공시 업무를 자동 작업으로 등록해 다시 실행
- 스킬과 MCP 서버를 더해 AI 에이전트가 쓸 도구 확장

KINDart가 업무에 도움이 되셨다면 [GitHub에서 ⭐ Star로 응원해 주세요](https://github.com/nKiNk/openKINDart).

## 공시업무 사용 사례

| 하고 싶은 일 | 시작 메뉴 | 예시 요청과 확인 방법 |
|---|---|---|
| 분기보고서 본문과 재무제표 주석 대조 | 문서 작업 → 검증 | [연결·별도, 금액 단위, 누락 확인](docs/EXAMPLES.md#quarterly) |
| 주주총회 소집공고 초안 작성 | 문서 작업 → 작성 | [확정 안건과 일시·장소 반영](docs/EXAMPLES.md#meeting) |
| 사업보고서와 분기보고서의 기재 항목 비교 | 문서 작업 → 조사 | [기준일과 적용 근거 확인](docs/EXAMPLES.md#report-scope) |
| 경쟁사 실적과 수익성 비교 | 리서치 | [영업이익률 검산](docs/EXAMPLES.md#peer-analysis) |
| 전환사채 희석률 분석 | 리서치 | [잔여 원금과 전환가액 확인](docs/EXAMPLES.md#cb-dilution) |
| 자기주식 취득 예정금액 조사 | 서식·사례 검색 → 유사사례 | [산정 근거와 정정 이력 비교](docs/EXAMPLES.md#treasury) |
| 재무제표 수치 비교 | 리서치 | [별도 기준으로 비교표 만들기](docs/EXAMPLES.md#financials) |
| 상장예비심사 청구 결과 분석 | 리서치 | [청구 연도별 집계와 차트](docs/EXAMPLES.md#listing) |
| 상장 트랙별 평균 소요기간 비교 | 리서치 | [예비심사 청구부터 승인·상장까지](docs/EXAMPLES.md#listing-duration) |
| 신규 상장사 규모별 주관사 수수료 비교 | 리서치 | [공모금액 구간별 수수료와 수수료율](docs/EXAMPLES.md#ipo-fees) |
| 공시 서식별 외부평가의견서 확인 | 리서치 | [첨부 현황표와 원문 목록 만들기](docs/EXAMPLES.md#attachments) |
| DSD와 엑셀 사이에서 표 수정 | 변환 | [수정 전후 대조](docs/EXAMPLES.md#dsd-excel) |
| 정기보고서를 다음 회차로 이월 | 문서 작업 | [기간·수치 구분](docs/EXAMPLES.md#rollover) |
| 공시 전후 주가 반응 비교 | 리서치 | [거래일 기준 수익률](docs/EXAMPLES.md#event-study) |
| XBRL 제출 전 자체 점검 | XBRL | [계정 매핑과 금액](docs/EXAMPLES.md#xbrl) |
| 거래소 공시 초안 작성 | 서식·사례 검색 | [KIND 서식과 첨부 자료](docs/EXAMPLES.md#kind-form) |
| 반복 공시 조회 자동화 | 자동 작업 | [조회 기간과 중복 확인](docs/EXAMPLES.md#automation) |
| AI 에이전트에 조회 도구 연결 | 환경설정 | [MCP 연결 확인](docs/EXAMPLES.md#mcp) |

## 화면

| 서식·사례 검색: 분류 탭 · 업무 트리 · 서식과 첨부 |
|---|

| ![서식·사례 검색](docs/images/02-search.png) |

| 문서 작업: DART 편집기와 동일하게 셀을 눌러 편집 | 시작: 진행 중 작업 · 사용량 |
|---|---|
| ![문서 작업](docs/images/05-viewer.png) | ![시작](docs/images/01-home.png) |

| 문서 작업 목록: 기존 공시 URL · 서식으로 작업 시작 | 환경설정: 연결 · 기준정보 |
|---|---|
| ![문서 작업 목록](docs/images/03-works.png) | ![환경설정](docs/images/04-settings.png) |

## 설계 원칙

1. **로컬 실행**: 운영체제에 맞는 실행파일을 열고 필요한 서비스에 본인의 API 키를 등록합니다.
2. **편집 기능은 에이전트 없이 실행**: 변환·편집·재대사·엑셀 서식·XBRL 이 LLM 없이 동작하는
   것을 보장합니다. 물론 에이전트가 있으면 문서 작성이 훨씬 편해집니다.
3. **데이터는 개인 컴퓨터에**: 문서·백데이터는 **로컬 디렉터리**("워크스페이스")에
   저장됩니다. 문서 편집 이력은 애플리케이션이 관리하고, 연구 저장소는 로컬 git에
   완료 시점을 기록합니다. 업데이트 확인과 자료 조회 등에는 외부 서비스를 이용합니다.
   미공개 자료를 입력하기 전에 LLM공급자 계정에서 대화와 파일의 공개·공유 범위를 확인하세요. 데이터 사용 설정과 이용 정책에서 보관 기간과 모델 학습에 사용되는지도 확인하세요. [자료와 보안](docs/FAQ.md#자료와-보안)
4. **교체 가능 에이전트**: LLM(모델·실행 방식)을 자유롭게 선택할 수 있습니다.

## 주요 특징

### 문서 작업

- **DART DSD와 거래소 KSD 모두 지원**: 정기·주요사항보고(DART 편집기 .dsd)와
  거래소 공시(KIND 제출 .ksd, 거래소 서식 파일)를 AI를 통해 처리합니다. 서식은 공식 서버에서 
  직접 다운로드합니다. 자주 사용되는 법령, 거래소 서식(ksd), 상장사 목록 등
  일부 자료는 KINDart 서버에서 중계합니다. DART 편집기처럼 서식 분류표로 서식을 찾고,
  **미리보기**로 확인한 뒤 작업을 시작할 수 있습니다.
- **문서 화면에서 바로 편집**: DART 편집기 화면 그대로 보면서 셀을 눌러 수정합니다.
  문서 내 검색, 개별단위서식 추가, 주석의 새 표, 표준 재무제표의 계정 행 추가를 AI가 수행합니다.
- **수정 이력 관리**: 모든 편집은 검증(XML 정합·이미지 보존)을 통과해야 적용하고,
  이전 값·새 값·수정자·시각을 활동 기록에 남깁니다. **작업 전과 비교**로 실행 전
  문서와 달라진 부분을 확인합니다.
- **백데이터 단일 정본(SSOT)과 재대사**: 문서의 숫자를 정본과 자동 대조해(단위를
  읽고 ±1 단수차 허용) 불일치를 찾고, 문서와 정본 중 하나로 일괄 정리합니다.
- **엑셀 서식 왕복**: 문서를 엑셀 서식으로 받아 엑셀에서 채우고, 다시 올리면 .dsd 로
  복원합니다(수식 셀은 Excel 계산 값 사용, 원본을 함께 담아 무손실 변환).
- **기존 공시에서 시작**: DART 공시 URL이나 접수번호로 문서를 가져오고, 직전
  보고서의 서식이 업데이트된 경우 새로운 서식을 적용합니다.

### 리서치와 조회

- **공시 실무 리서치**: 질문과 자료 파일을 주면 AI 에이전트가 조사해 답변·출처·산출물을
  남깁니다. 규모가 큰 조사는 완료 기준을 먼저 보여 주고, 끝나면 그 기준으로 채점합니다.
- **조회 자료**: DART 공시 목록과 원문, 거래소 상장 목록, 현행 법령 조문,
  법령해석례·판례, 국세청·재정경제부 세법해석, 조세심판원 재결례를 조회합니다.
- **작성안내 지식베이스**: 받아 둔 서식의 기재요령·작성지침, 거래소 규정 본문,
  감독기관 안내서(기업공시서식 작성기준·실무안내·공시상장관리해설서)를 색인합니다.
  AI 에이전트는 **추측 대신 출처를 인용해** 답합니다(서식 코드·버전·쪽수).
- **문서 양식 지원**: LLM이 일반적으로 처리하는 MS office, MD 파일 외에도 한글(.hwpx), 
  DSD, KSD 파일로 결과물을 만들 수 있습니다.

### 자동 작업과 스킬

- **자동 작업**: 반복할 절차를 프로그램으로 등록해 수동 또는 주기(매일·매주·매월)로
  실행합니다. 만들고 고칠 때는 AI 에이전트를 사용하고, 실제 실행은 코드만으로 수행합니다.
- **스킬**: 끝난 리서치의 절차를 스킬로 남겨 다음 작업에 다시 사용합니다. 기본 스킬이
  들어 있고, 외부 스킬은 GitHub 주소나 파일로 설치합니다. MCP 서버도 등록할 수 있습니다.

### 실행 환경

- **AI 에이전트 선택**: LLM이 없어도 변환과 수동 편집은 동작합니다. LLM
  연결 방식은 구독(Claude Code·Codex·Antigravity CLI), API 키(Claude·Gemini·GPT·Solar),
  로컬(Ollama)을 지원합니다. 대략적인 토큰 사용량과 요금을 작업별로 기록합니다.
- **다중 DART 키 지원**: 키를 여러 개 등록하면 한도를 넘을 때 돌려가며 사용합니다.
- **KINDart 창**: Windows와 macOS는 실행파일을 켜면 KINDart 창이 열립니다(Linux는
  브라우저). 새 작업창과 분할 보기를 지원하고, 작업이 끝나면 운영체제 알림을 보냅니다.
- **업데이트**: 새 버전이 나오면 화면에 업데이트 사항과 내역을 보여 줍니다.


## 기능별 지원 범위

| 영역 | 상태 |
|---|---|
| 코어 라이브러리 | ✅ codec·splice·locator·revision·form·body_edit·ksd·backdata·xbrl |
| 변환 (dsd↔엑셀 서식) | ✅ API + UI 동작(왕복) |
| 작업 (생성·지시·활동) | ✅ API + UI 동작. 메타·활동은 LocalStore, 문서는 워크스페이스 디렉터리 |
| AI 에이전트 실행 | ✅ 구독 CLI(Claude Code·Codex·Antigravity) · API(Claude·Gemini·GPT·Solar) · Ollama · 사용 안 함(대기 큐) |
| 편집·재대사 | ✅ 문서 등록·셀 편집(검증 게이트+이력) · 재대사(문서×정본 대조) · 불일치 양방향 일괄 정리 |
| 문서 뷰어·편집기 | ✅ HTML 렌더 + 셀 편집 · 문서 안 찾기 · 작업 전과 비교 · 배율 |
| 문서 구조 편집 | ✅ 단위서식 추가·삭제 · 주석 새 표 · 표준 재무제표 계정 행 · 이월 · 공시 URL 문서 가져오기 |
| 리서치 | ✅ 질문+자료 파일 → 계획 검토 → 조사 → 답변·산출물 · 완료 기준과 채점 · 후속 질문 |
| 조회 도구 | ✅ DART 공시·원문 · 거래소 상장 목록 · 법령·해석례·판례 · 세법해석·조세심판 재결례 |
| 자동 작업 | ✅ 후보 등록 · 시험 실행 후 등록 · 주기 실행(프로그램이 켜져 있는 동안) · 실행 기록 |
| 스킬·MCP | ✅ 사용자 생성 스킬 · 기본 스킬 · 외부 스킬 설치 · MCP 서버 등록 |
| 한글 양식 | ✅ .hwpx 양식 채우기(.hwp 는 .hwpx 로 저장한 뒤 사용) |
| XBRL (실험실) | ✅ 재무제표·주석 조회와 제출 전 자체 검사(제출 파일 생성은 DART 편집기에서) |
| 서식 | ✅ 거래소 서식 분류표 469건 · 미리보기 · 엑셀 서식/문서 파일 받기 · 첨부·단위서식 트리 |
| 서식·사례 검색 | ✅ 분류 탭·업무 트리 통합 검색 · DART 유사사례 |
| 거래소(KSD) | ✅ ksd↔엑셀·내용 확인 |
| 지식베이스 | ✅ 기재요령·규정·안내서 색인(sqlite FTS5) · 에이전트 도구 `search_guide` |
| 첫 실행 | ✅ 기준정보를 배경에서 자동으로 받아 색인 |
| 실행파일·창 | ✅ Windows·macOS·Linux 실행파일 · KINDart 창(Windows·macOS) · 화면에서 업데이트 |
| `kindart init` / `doctor` | ✅ 설정 생성·헬스체크 |

## 빠른 시작 (One-Command 실행)

Node.js, npm, Webpack 등 프론트엔드 빌드 도구가 **필요 없습니다** (100% Pure Python + Vanilla Web Stack).

**실행파일 (권장)**

[릴리스](https://github.com/nKiNk/openKINDart/releases/latest)에서 받아 실행합니다.
파이썬이 없는 PC 에서도 실행가능합니다. 새 버전이 나오면 화면에서 알려 줍니다.

| 운영체제 | 파일 |
| --- | --- |
| Windows x64 | `kindart.exe` |
| macOS Apple Silicon | `KINDart-mac.zip` (앱) 또는 `kindart` (받은 뒤 `chmod +x kindart`) |
| Linux x64 | `kindart-linux` (받은 뒤 `chmod +x kindart-linux`) |

macOS 앱의 Developer ID 서명과 Apple 공증 여부는 [버전별 릴리스 안내](https://github.com/nKiNk/openKINDart/releases)에서 확인하세요.

Windows와 macOS는 KINDart 창이 열리고, Linux는 브라우저가 열립니다. 열리지 않으면
실행 창에 표시된 주소(기본 `http://127.0.0.1:8899`)로 접속하세요. 처음 켜면 설치 폴더를
고르고(기본 위치는 Windows `C:\KINDart`, macOS·Linux는 홈 폴더의 `KINDart`), **시작 준비**에서
AI 에이전트 연결·DART 키·기준정보 상태를 확인합니다. 자세한 사용법은
[사용 가이드](docs/USER_GUIDE.md)를 보세요.

설정(회사·AI 에이전트·API 키)은 화면의 **환경설정**에서도 바꿀 수 있습니다.

## 아키텍처 (요약)

- 코어: 코덱·자료 수집·지식 검색·설정·저장. 서버 계층을 import하지 않습니다.
- 서버: API·스케줄·계획 감리·LLM공급자 어댑터. 시작과 종료는 FastAPI lifespan에서 관리합니다.
- 실행: 작업·리서치·즉답·자동 작업을 공통 실행 서비스로 접수하고 실행 ID·상태를 기록합니다.
- 저장: 문서·작업 JSON은 로컬 파일 정본, 조회 색인·새 사용량·실행 기록은 SQLite입니다.
- UI: HTML, CSS, 기능별 JavaScript 정적 파일. LLM공급자별 API 형식은 어댑터에서만 번역합니다.
- 연구 저장소는 로컬 git을 사용하며 원격 push나 외부 호스팅은 자동으로 하지 않습니다.
- 현재 실행 서비스는 단일 서버 프로세스를 대상으로 합니다. 

## 자주 묻는 질문

### OpenDART API와 무엇이 다른가요?

OpenDART API는 공개된 공시와 재무정보를 조회하는 수단입니다. KINDart는 조회한 근거를 보관하고, DSD·KSD 파일 사본 편집과 엑셀 반영, 재무제표 대사까지 지원합니다. [도구별 비교](docs/DART_OPEN_SOURCE.md)

### ChatGPT나 Claude를 쓰려면 MCP 서버가 필요한가요?

기본 조회에는 별도 MCP 서버가 필요 없습니다. 구독 방식은 Codex CLI 또는 Claude Code에 로그인하고 AI 에이전트 설정에서 연결을 확인하세요. [연결 순서](docs/guides/claude-chatgpt.md)

### 미공개 자료를 로컬에서 검토할 수 있나요?

Ollama로 로컬 모델을 사용할 수 있습니다. 외부 검색 도구와 별도 검토 모델은 각각 설정을 확인하세요. [공개 자료로 먼저 시험하기](docs/guides/local-disclosure.md)

### 과거 작업을 직접 찾아야 하나요?

새 조사에서 기존 자료를 자동으로 확인합니다. 지침과 스킬 제안은 검토 후 승인하거나 반려할 수 있습니다. [업무 이력 활용 사례](docs/guides/work-history.md)

## 문서

[개발자가 소개하는 KINDart의 제작 배경과 사용 사례](https://wikidocs.net/blog/%40JNCD/40680/)

| 문서 | 내용 |
|---|---|
| [docs/USER_GUIDE.md](docs/USER_GUIDE.md) | 사용 가이드: 처음 사용하기 · 메뉴별 사용법 · 자주 묻는 질문 |
| [지원 범위와 데이터 처리](docs/SUPPORT.md) | 입력·출력 형식과 외부 서비스 이용 범위 |
| [업무별 사용 사례](docs/EXAMPLES.md) | 문서 작성·검증과 리서치에 쓸 예시 요청 및 결과 확인 방법 |
| [docs/FAQ.md](docs/FAQ.md) | 자주 묻는 질문: 시작하기 · 문서 작업 · 리서치와 분석 · 자료와 보안 · 확장 |
| [server/ui/updates.md](server/ui/updates.md) | 버전별 업데이트 내역(사용자용) |

## 면책

이 도구는 공시 서류 작성을 돕는 보조 수단입니다. **제출 서류의 최종 책임은 제출인에게
있으며**, 법령 해석·기한 계산·자동 작성 결과의 정확성을 보증하지 않습니다. 제출 전
반드시 직접 검토하세요.

## 라이선스

- 코드: **Apache-2.0** ([LICENSE](LICENSE))
- [제3자 자료 출처 및 라이선스](THIRD_PARTY_NOTICES.md)

## 디렉터리

| 경로 | 내용 |
|---|---|
| `core/` | codec(DSD·엑셀 서식·ksd) · revision(편집·검증) · backdata(SSOT 재대사) · dart·law(조회) · knowledge(지식베이스) · xbrl · automations · skills |
| `server/` | app(조립) · api(라우터) · ui · adapters(agent·storage·auth·vcs) · cli(init/doctor) |
| `data/` | 기본 스킬 · 기준정보(거래소 서식 분류표·법령·상장사 목록) |
| `deploy/` | Dockerfile · docker-compose · 설치 목록 |
| `docs/` | 사용 가이드 · 화면 그림 · 기능 구조도 |
| `workspace-template/` | 워크스페이스 템플릿(백데이터 스키마 예시 등) |

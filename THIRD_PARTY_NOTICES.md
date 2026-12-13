# 제3자 자료 출처 및 라이선스

KINDart에 포함된 아래 공시·법령·회계 참고자료의 원자료는 모두 공적인 목적으로 공개된 자료입니다. KINDart는 공시 작성과 검토, 공개 정보의 검색·분석을 돕기 위해 이 자료를 수록하거나 가공해 제공합니다. 각 원자료의 권리와 이용 조건은 해당 발행기관의 안내를 따릅니다. KINDart 자체 코드의 라이선스는 [Apache-2.0](LICENSE)입니다.

## 공시·법령·회계 참고자료

| 발행기관 및 출처 | 자료와 용도 | 수록 위치 |
|---|---|---|
| 금융감독원 [OpenDART](https://opendart.fss.or.kr/) | 공시 대상 기업의 고유번호와 종목코드 대조 | [기업 고유번호 자료](data/reference/corp_codes.json.gz) |
| 금융감독원 [DART](https://dart.fss.or.kr/) 및 한국거래소 [KIND](https://kind.krx.co.kr/) | 기업 고유번호, 상장법인 목록, 공모·상장 정보를 결합한 기업 검색 자료 | [상장기업 자료](data/reference/listed_companies.json) |
| 한국거래소 [KIND](https://kind.krx.co.kr/) | 공시 서식의 업무 분류, 서식명, 코드와 제출처 | [서식 분류표](data/reference/krx_taxonomy.json) |
| 법제처 [국가법령정보센터](https://www.law.go.kr/) | 상법, 자본시장과 금융투자업에 관한 법률, 두 법률의 시행령, 증권의 발행 및 공시 등에 관한 규정과 시행세칙 | [법령·행정규칙 목록과 시행일](data/reference/law/index.json) |
| 한국공인회계사회 [2026 감사조서서식(예시) 배포안내](https://kicpa.or.kr/board/read.brd?boardId=acc1202&bltnNo=11787817915991&cmd=READ) | K-IFRS 및 일반기업회계기준의 공시사항점검표·연결공시사항점검표, 소규모기업용 공시사항점검표 등 엑셀 원본 5종 | [원본 파일명과 기준일](data/agent_skills/disclosure-checklist/SOURCE.md) · [수록판 정보](data/agent_skills/disclosure-checklist/forms/edition.json) |

[공시 일정 참고자료](data/reference/disclosure_rules.json)는 일정 계산에 필요한 휴일, 사건 유형, 판단 기준과 DART 공시 예시를 정리한 자료입니다. 개별 공시의 내용은 [DART](https://dart.fss.or.kr/), 거래소 공시 자료는 [KIND](https://kind.krx.co.kr/)에서 확인할 수 있습니다.

배포본에 포함된 자료와 실행 후 갱신한 자료의 기준일은 다를 수 있습니다. 과거 공시를 검토할 때는 해당 보고기간에 적용되는 판과 시행일을 확인하세요.

## 글꼴과 소프트웨어

- **Pretendard Variable** — Kil Hyung-jin, SIL Open Font License 1.1. [프로젝트](https://github.com/orioncactus/pretendard) · [동봉된 저작권 표시와 라이선스](server/ui/static/fonts/LICENSE-Pretendard.txt)
- **차트 및 관련 라이브러리** — contourpy, cycler, fonttools, kiwisolver, matplotlib, NumPy, packaging, Pillow, pyparsing, python-dateutil, six의 저작권 표시와 이용 조건은 [동봉된 라이선스 모음](data/reference/third_party)에서 확인할 수 있습니다.
- **국내 주식 검색 스킬** — 설계에 [jjlabsio/korea-stock-mcp](https://github.com/jjlabsio/korea-stock-mcp)를 참고했습니다. [스킬 설명과 데이터 출처](data/agent_skills/korean-stock-search/SKILL.md)

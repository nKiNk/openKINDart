---
id: qt.재무비교
type: 질문유형
title: 한 회사 N개년 재무제표 비교·변화 설명
aliases: ["손익계산서", "재무상태표", "현금흐름표", "개년", "재무제표", "비교식", "증감", "변동 원인", "매출", "영업이익"]
links: [api.financial_brief, fin.변동원인위치, fin.손익구조, fin.별도연결, fin.증감률, sec.경영진단, api.news_search, doc.사업보고서, doc.감사보고서, fin.기수회계연도, api.dart_get_financials, api.dart_search_corp]
---

첫 수: financial_brief(company, years, kind, consolidated) 1회 — 요약표(백만원·증감액·증감률·자료 없는 해 열)·
top_changes(많이 변한 과목 → 주석 번호·절 코드·offset)·기사 목록·근거.json 이 한 번에 나온다.
원인 설명은 top_changes 의 주석 offset 을 dart_get_document(code, offset)로 바로 읽고, 사업보고서면 IV-3(D-0-4-3-0) 회사 설명을 더한다.
답변: 요약표 그대로(증감액·증감률 포함) → 해마다 과목별 원인(그해 원문의 company_view 회사 설명 + top_changes 주석 번호·요지, 접수번호·절 코드 표기, 서술은 인용 저장하지 않음) → 기사로 원인 연결('○○ 기사(매체, 날짜)에 따르면 …' 처럼 출처를 붙여 항목 변화와 잇는다, 제목·링크) → 재작성(restated) 여부 → 자료 없는 해와 근거(no_data_reason 그대로).
보통 원격 1~3회.
답변 필수: 연도마다 그해 원문의 근거로 원인(주석 번호·회사 설명·기사), 증감액·증감률, 재작성 여부, 자료 없는 해의 조회 근거.

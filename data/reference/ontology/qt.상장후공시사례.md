---
id: qt.상장후공시사례
type: 질문유형
title: 상장 후 N일 안의 특정 공시 사례 찾기
aliases: ["상장 후", "상장한 회사", "개월 이내", "경과일", "상장 직후"]
links: [api.kind_search, api.krx_listings, kind.자기주식, fin.결정과결과, api.dart_list_disclosures, api.dart_search_corp, api.dart_get_document]
---

경로: kind_search_disclosures(보고서명, 전 기간) 1회 → krx_listings(kind=신규상장, 기간) 1회로 받은 상장일과 결합 → 남은 대상만
dart_list_disclosures(corp_code, 공시일 ±)로 DART 접수번호 확인 → dart_get_document(find)로 목적·수량.
회사마다 목록을 도는 경로(수백~수천 회)는 쓰지 않는다. 받은 신규상장 목록의 날짜 범위 밖은 '자료 없음'.
답변 필수: '1개월'·'공시일'(결정 공시 접수일)·경과일 계산 방식의 정의, 사례가 없는 기간, 상장유형은 원문 기준(스팩합병·이전상장 구분).

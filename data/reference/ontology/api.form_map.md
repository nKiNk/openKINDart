---
id: api.form_map
type: 원천
title: form_map / form_note
aliases: ["서식 지도", "어느 표", "어느 절", "어디서", "어디에", "입력필드", "cell_id", "서식 구조", "항목 위치"]
links: [api.dart_get_document]
---

공시 문서·서식(.dsd)·DART 원문 XML 에서 항목이 어느 절·표·입력필드에 있는지 모델 없이 계산(0.2초). 결과: 표 번호(dsd_inspect 와 같은 번호),
절 경로, 표묶음 종류(ACLASS), 머리행, 입력필드 코드(ACODE)·이름표·cell_id. 찾은 위치는 form_note 로 서식 코드별로 쌓여 다음에 먼저 나온다.
원문 XML 을 정규식으로 뒤지기 전에 이것부터. 예: '자금 사용실적 기준일' → 7-2 절 BASE_DT.

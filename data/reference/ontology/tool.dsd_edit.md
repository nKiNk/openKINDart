---
id: tool.dsd_edit
type: 도구
title: DSD 편집·이월 도구
aliases: ["dsd_edit", "dsd_rollover", "표 교체", "행 추가", "열 추가", "이월 도구", "changes 스키마", "replace_table"]
links: []
---
dsd_edit 의 changes 종류: field(입력필드 값·AUNITVALUE) · text(태그 밖 문자열, expect→new, all) · para(표 밖 문단 index·expect·new) · cell(table·row·col 또는 cell "t-r-c") · repeat(반복 그룹 행 추가) · drop_table(표 통째 삭제, expect) · replace_table(표 b 를 표 a 로: mode copy 는 구조+값, blank 는 구조에 숫자만 비움, carry_opening 이면 기초 := 기말) · add_row / drop_row / add_col(입력필드·서식 표가 아닌 일반 표만) · image · normalize.
dsd_rollover 묶음: table_shift(비교 표 당기→전기) · pair_shift(당기/전기 짝 표 통째 교체) · block_shift(자본변동표) · period_labels(제N기) · period_fields(기간 필드·표지 날짜) · narrative_numbers(서술 속 당기 숫자 → [[*****]]) · year_texts/date_fields/year_texts_old(선택). review 는 못 옮긴 표 전부.
이월 초안(사이드카 .rollover.json 있음)에서는 para·text·글자 칸 변경이 숫자·날짜·기간 표기·토큰만 바뀐 것이어야 통과한다. 문장 추가·문단 비움은 거부된다(rewrite:true 는 사용자 지시가 있을 때만). 표 내용을 문단으로 옮기거나 열을 합치지 않는다. 표 자리는 당기 위·전기 아래. 도구가 검증한 것(applied·checks·sha256)을 스크립트로 다시 대조하지 않는다.

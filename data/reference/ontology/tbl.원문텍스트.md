---
id: tbl.원문텍스트
type: 표
title: 원문을 글로 바꾼 모양과 인용 규칙
aliases: ["인용", "quote", "extract_evidence", "원문 텍스트"]
links: [api.extract_evidence]
---
dart_get_document 의 .txt: 표 한 행 = 한 줄, 셀은 ' | '. 머리 행은 첫 칸이 빈다(' | 제 19 기 | 제 18 기').
quote 는 그 한 줄 안의 글자를 그대로(공백·쉼표·괄호·' | ' 포함). 값은 인용 속 숫자 그대로(억원 환산 금지).
같은 문장이 여러 곳이면 near 에 표 제목. 정형 도구가 이미 저장한 표 값은 다시 뽑지 않는다.

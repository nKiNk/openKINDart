---
id: api.extract_evidence
type: 원천
title: extract_evidence / evidence_export
aliases: ["근거", "근거.json", "evidence"]
links: [tbl.원문텍스트]
---
원문 인용 검증 + 근거 저장. values={필드:{value, quote}} 만 주면 파일 전체에서 자리를 찾는다. 멀리 떨어진 인용은 묶음별로 나눠 저장.
근거.json 은 evidence_export(receipts=접수번호 배열) 한 번. 저장 대상은 도구가 저장하지 않은 **수치**뿐 — 원인·설명 서술은 답변에 접수번호·절 코드·주석 번호로 위치를 적는다(서술 인용 저장은 느리고 자주 거절된다).

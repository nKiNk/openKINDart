---
id: doc.증권신고서
type: 문서종류
title: 증권신고서(지분·채무)·투자설명서
aliases: ["증권신고서", "투자설명서", "공모", "인수인"]
links: [api.dart_list_disclosures, api.krx_listings]
---
공모 구조·인수인·자금 사용목적·요약재무. 비상장 IPO 회사의 감사 전 과거 숫자가 요약재무로만 보이는 곳.
상장(IPO) 때의 투자설명서는 상장일 앞 넉 달 안에 있다(109개사 확인 결과 전부 120일 이내). 상장사 여럿의 상장 때 문서를 찾을 때는
krx_listings 의 상장일을 기준일로 dart_list_disclosures(keyword=투자설명서, anchors_csv=신규상장 CSV, before=120, after=0)를
쓴다: 회사당 요청 1건. 여러 해를 통째로 걸면 상장 뒤의 유상증자·사채 투자설명서까지 섞이고 요청이 3~5배다.

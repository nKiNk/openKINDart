from core.agent_policy import READ_ONLY_TOOLS, ROLES

MAX_EVIDENCE_CHARS = 20_000

TOOLS_SCHEMA = [
    {"name": "calculate", "description": "공시·회계 원본 셀을 직접 읽어 일괄 계산한다. 사전 작업계획의 명세를 따른다. 마지막 성공 호출의 대상 전체를 저장 후 자동 대조한다.",
     "params": {"checks": "계산 대상 배열", "listing": "상장 통계 명세"}, "required": [],
     "schema": {"type": "object", "properties": {
         "checks": {"type": "array", "items": {"type": "object", "properties": {
             "target": {"type": "string"}, "expr": {"type": "array", "items": {}},
             "digits": {"type": "integer"}}, "required": ["target", "expr"]}},
         "listing": {"type": "object", "properties": {
             "sources": {"type": "array", "items": {"type": "string"}}, "target": {"type": "string"},
             "year": {"type": "integer"}, "threshold": {"type": "number"},
             "columns": {"type": "array", "items": {"type": "string"}},
             "extra_fee_columns": {"type": "array", "items": {"type": "string"}},
             "include_fee_amount": {"type": "boolean"},
             "units": {"type": "array", "items": {"type": "string"}}},
             "required": ["sources", "target", "year", "threshold", "columns", "units"]}}}},
    {"name": "guide_bundle", "description": "여러 공시 쟁점의 규정·정의·예외·기재요령을 묶음 검색한다. queries에 필요한 쟁점 검색어를 각각 넣는다. 상위 근거와 같은 문서의 앞뒤 조각, 출처·버전·누락·전체 저장 경로를 반환. 규정 판단이나 완전성 보장은 하지 않는다. 단건 search_guide 반복 전에 우선 사용.",
     "params": {"queries": "쟁점별 검색어 1~8개", "code": "특정 서식 코드로 제한(선택)"},
     "schema": {"type":"object", "properties":{"queries":{"type":"array","items":{"type":"string","minLength":1,"maxLength":160},"minItems":1,"maxItems":8},"code":{"type":"string"}},"required":["queries"],"additionalProperties":False},"required":["queries"]},
    {"name": "research_document_fields", "description": "확정한 한 기업·기간·공시 상세유형을 열거하고 원문 XML의 EXTRACTION ACODE 필드를 일괄 수집·저장한다. fields는 원문에서 확인한 코드. 빈 값·누락·복수 값 구분, 법률·업무 판정 없음. 최대 200건, 한도 도달 명시. 성공 원문은 재사용하며 신규 수집 전 계획 승인 필요.",
     "params": {"corp_code":"확정한 기업코드 8자리", "bgn":"시작 YYYYMMDD", "end":"종료 YYYYMMDD", "detail_ty":"확정한 상세유형 코드", "fields":"원문에서 확인한 ACODE 배열(예 GMSH_DATE)", "limit":"최대 문서 수 1~200, 기본 50"},
     "schema": {"type":"object","properties":{"corp_code":{"type":"string"},"bgn":{"type":"string"},"end":{"type":"string"},"detail_ty":{"type":"string"},"fields":{"type":"array","items":{"type":"string"},"minItems":1,"maxItems":20},"limit":{"type":"integer","minimum":1,"maximum":200}},"required":["corp_code","bgn","end","detail_ty","fields"],"additionalProperties":False},
     "required":["corp_code","bgn","end","detail_ty","fields"]},
    {"name": "research_ipo", "description": "확정한 기업·기간의 지분증권 신고서 이력과 정형표를 한 번에 수집·검증·저장한다. IPO 외 발행도 포함되므로 IPO 여부는 별도 판단. 성공한 조회는 24시간 재사용, 실패 후 같은 명세로 재개. 신규 수집 전 계획 승인 필요.",
     "params": {"spec": "기업코드·기간 명세", "refresh": "24시간 캐시 대신 새로 조회"}, "required": ["spec"],
     "schema": {"type": "object", "properties": {"spec": {"type": "object", "properties": {
         "corp_codes": {"type": "array", "items": {"type": "string", "pattern": "^[0-9]{8}$"}, "minItems": 1, "maxItems": 100},
         "bgn": {"type": "string", "pattern": "^[0-9]{8}$"}, "end": {"type": "string", "pattern": "^[0-9]{8}$"}},
         "required": ["corp_codes", "bgn", "end"], "additionalProperties": False}, "refresh": {"type": "boolean"}}, "required": ["spec"], "additionalProperties": False}},
    {"name": "evidence_query", "description": "재사용할 필드 근거 검색. source_id로 원문 JSON도 조회. 조회키별 최신 저장 버전 반환. 관측시각·기간 중첩·정정 관계·의미는 별도 검증.",
     "params": {"issuer": "기업코드", "field": "정확한 필드명", "receipt": "접수번호", "source_id": "원문 ID(지정 시 원문 조회)", "limit": "최대 200", "offset": "시작 행"}, "required": []},
    {"name": "render_chart", "description": "차트를 만든다. **spec(선언형)으로만 그린다**: {csv, kind(bar|line|barh|gantt), x, series[열…], group(예: 구분), title, ylabel, divide(예: 1e8=억원), out} — CSV 열만 지정하면 코드 없이 그린다(gantt 는 label·start·end). 기준선·사건 표시는 hlines[{y,label}]·vlines[{x,label}], 날짜축 x_is_date, 띠 band{low,high}, 끝점 값 annotate_last, 보조축 secondary{column}, 여러 칸 panels[spec…] (예: 주가 line + 전환가액 hlines + 발행일 vlines). **code 는 spec 으로 안 되는 모양에만 쓰고 code_reason(15자 이상)을 함께 준다** — 사유 없는 code 는 거절한다. 내장 Matplotlib·NumPy로 Python 차트 코드를 실행한다. 별도 Python·패키지 설치 불필요. plt, np, workspace(Path), output_dir(Path)가 준비돼 있다. cwd는 작업 폴더. CSV는 csv 표준 라이브러리로 읽는다(pandas 없음). 열린 figure는 PNG·SVG로 자동 저장하므로 plt.close/show는 호출하지 않는다. 직접 저장은 output_dir에 한다. 시스템 한글 폰트 자동 선택. 매 호출은 새 폴더에 코드·차트를 보존한다. 반환 ok=false면 오류를 수정하고 재호출한다. 실행 상한 120초.",
     "params": {"spec": "선언형 명세 객체(기본 경로)", "code": "Python 차트 코드(spec 으로 안 될 때만)", "code_reason": "code 를 쓰는 이유 — spec 으로 안 되는 점"}, "required": [],
     "schema": {"type": "object", "properties": {"code": {"type": "string"}, "code_reason": {"type": "string"}, "spec": {"type": "object", "properties": {
         "csv": {"type": "string"}, "kind": {"type": "string", "enum": ["bar", "line", "barh", "gantt"]}, "x": {"type": "string"},
         "series": {"type": "array", "items": {"type": "string"}}, "group": {"type": "string"}, "title": {"type": "string"},
         "ylabel": {"type": "string"}, "divide": {"type": "number"}, "out": {"type": "string"}, "label": {"type": "string"},
         "start": {"type": "string"}, "end": {"type": "string"}, "width": {"type": "number"}, "height": {"type": "number"},
         "x_is_date": {"type": "boolean"},
         "hlines": {"type": "array", "items": {"type": "object", "properties": {"y": {"type": "number"}, "label": {"type": "string"}, "color": {"type": "string"}}, "required": ["y"], "additionalProperties": False}},
         "vlines": {"type": "array", "items": {"type": "object", "properties": {"x": {"type": "string"}, "label": {"type": "string"}, "color": {"type": "string"}}, "required": ["x"], "additionalProperties": False}},
         "band": {"type": "object", "properties": {"low": {"type": "string"}, "high": {"type": "string"}, "label": {"type": "string"}}, "required": ["low", "high"], "additionalProperties": False},
         "annotate_last": {"type": "boolean"},
         "secondary": {"type": "object", "properties": {"column": {"type": "string"}, "label": {"type": "string"}, "ylabel": {"type": "string"}}, "required": ["column"], "additionalProperties": False},
         "panels": {"type": "array", "items": {"type": "object"}}},
         "additionalProperties": False}}, "additionalProperties": False}},
    {"name": "task_state", "description": "현재 작업 명세·결정·미해결 쟁점·도구 결과 경로를 읽거나 갱신한다. 긴 작업에서 중요 판단 후 갱신. 배열을 주면 해당 항목 전체 교체.",
     "params": {"requirements": "확정 요구사항", "decisions": "근거가 있는 판단", "unresolved": "미해결 쟁점"}, "required": [],
     "schema": {"type": "object", "properties": {k: {"type": "array", "items": {"type": "string"}, "maxItems": 30} for k in ("requirements", "decisions", "unresolved")}, "additionalProperties": False}},
    {"name": "extract_evidence", "description": ("원문 파일에서 정형 항목을 검증·저장한다. **구독 CLI(claude·codex)면 네가 직접 뽑은 값을 values 로 넘겨라** "
                     "— {필드: {value: 원문 그대로의 값, quote: 그 값이 든 원문 문장 그대로}}. offset·limit 은 주지 않아도 된다: "
                     "도구가 quote 의 자리를 파일 전체에서 찾아 검증하고 근거로 저장한다(공백 차이는 바로잡음, evidence_query 로 재사용). "
                     "같은 인용이 여러 곳이면 near 에 그 표의 제목 같은 기준 문구를 준다. LLM공급자 API에서 values 없이 offset·limit 을 주면 "
                     "작은 모델이 그 범위에서 추출한다. 성공도 의미 검증은 별도 필요. "
                     "**여러 원문의 값은 items 로 한 번에 보내라**(최대 50) — 한 차례에 하나씩 부르지 마라. "
                     "항목마다 따로 판정해 돌려주니 failed 에 든 단위만 다시 보내면 된다."),
     "params": {"path": "원문 텍스트 상대 경로", "fields": "추출할 항목명 배열",
                "items": "여러 원문을 한 번에: [{path, fields, values, context, near}] (최대 50). 주면 path·fields 는 비워도 된다",
                "values": "직접 추출한 값 {필드: {value, quote}} — CLI 에서는 필수. start 는 선택",
                "near": "같은 인용이 여러 곳일 때 고를 기준 문구(그 뒤의 첫 자리를 씀, 선택)",
                "offset": "시작 문자(선택 · 주면 그 범위 안에서만 찾음)", "limit": "원문 범위 최대 20000(선택)",
                "context": "원문에서 확인한 issuer·receipt·period·unit·table 문자열 객체"}, "required": [],
     "required_any": [["path", "fields"], ["items"]],
     "schema": {"type": "object", "properties": {"path": {"type": "string"}, "fields": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 20}, "offset": {"type": "integer", "minimum": 0}, "limit": {"type": "integer", "minimum": 1, "maximum": MAX_EVIDENCE_CHARS},
                "items": {"type": "array", "maxItems": 50, "items": {"type": "object", "properties": {
                    "path": {"type": "string"}, "fields": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 20},
                    "near": {"type": "string"},
                    "context": {"type": "object", "properties": {k: {"type": "string"} for k in ("issuer", "receipt", "period", "unit", "table")}, "additionalProperties": False},
                    "values": {"type": "object", "additionalProperties": {"type": "object", "properties": {"value": {"type": "string"}, "quote": {"type": "string"}, "start": {"type": "integer"}}, "required": ["value", "quote"]}}},
                    "required": ["path", "fields", "values"], "additionalProperties": False}},
                "near": {"type": "string"},
                "context": {"type": "object", "properties": {k: {"type": "string"} for k in ("issuer", "receipt", "period", "unit", "table")}, "additionalProperties": False},
                "values": {"type": "object", "additionalProperties": {"type": "object", "properties": {"value": {"type": "string"}, "quote": {"type": "string"}, "start": {"type": "integer"}}, "required": ["value", "quote"]}}},
                "required": [], "additionalProperties": False}},
    {"name": "read_file", "description": "워크스페이스 안의 텍스트 파일을 읽는다.",
     "params": {"path": "워크스페이스 기준 상대 경로", "offset": "시작 문자 위치(기본 0)",
                "limit": "읽을 문자 수(기본 7800, 최대 7800). 나머지는 반환된 다음 offset으로 이어 읽는다."}, "required": ["path"]},
    {"name": "write_file", "description": "워크스페이스 안에 텍스트 파일을 쓴다(상위 폴더 자동 생성, 덮어씀).",
     "params": {"path": "워크스페이스 기준 상대 경로", "content": "파일 내용"}},
    {"name": "list_dir", "description": "워크스페이스 안의 폴더 목록을 본다.",
     "params": {"path": "워크스페이스 기준 상대 경로(생략 시 최상위)",
                "offset": "시작 항목(기본 0)", "limit": "항목 수(기본 100)"}, "required": []},
    {"name": "run_command", "description": "워크스페이스를 cwd 로 셸 명령을 실행한다(데이터 조회·스크립트 실행용).",
     "params": {"command": "실행할 셸 명령"}},
    {"name": "dart_search_corp", "description": "회사명으로 DART 기업 고유번호(corp_code) 및 주식 종목코드(stock_code)를 조회한다.",
     "params": {"query": "조회할 회사명 (예: 카카오, 삼성전자)"}},
    {"name": "dart_list_disclosures",
     "description": ("DART 공시 보고서 목록을 조회한다. 원격 요청 수: 회사 지정 조회는 그 기간의 공시 100건마다 1건"
                     "(회사 한 곳이 한 해 약 60건이라 7년이면 회사당 3~5건), detail_ty 를 주면 회사당 1건, anchors 는 회사당 1건. "
                     "회사마다 기준일(상장일·결정일)이 있는 조사는 anchors 나 anchors_csv 로 그 주변만 받는 쪽이 가장 적다. "
                     "days 로 한 번에 여러 해를 요청하면 최신 800건에서 잘린다: 여러 해는 bgn/end 로 준다."),
     "params": {"corp_code": "DART 고유번호 8자리 (비우면 전체 상장사, 단 이 경우 기간이 3개월로 제한됨)",
                "corp_codes": "고유번호 배열 — 여러 회사를 같은 조건으로 한 번에(최대 30). 한 차례에 한 회사씩 부르지 마라. 회사마다 따로 결과·실패를 돌려준다",
                "anchors": "회사마다 기준일 주변만 받기 — [{\"corp_code\" 또는 \"stock_code\": \"…\", \"date\": \"YYYYMMDD\"}] 배열(최대 600). bgn/end 대신 before·after 를 쓴다. 결과는 CSV 로 쌓이고, 다 못 받으면 같은 인자로 다시 부를 때 남은 회사만 받는다",
                "anchors_csv": "anchors 를 작업 폴더의 CSV 로 주기(경로). 고유번호(corp_code) 또는 종목코드(stock_code·종목코드) 열과 기준일 열이 있으면 된다. 예: krx_listings 가 저장한 신규상장 CSV",
                "date_column": "anchors_csv 의 기준일 열 이름(생략 시 상장일·기준일·date 순으로 찾음)",
                "before": "기준일 앞 며칠(기본 120)",
                "after": "기준일 뒤 며칠(기본 30). before+after 는 400 이하",
                "keyword": "보고서명 검색 키워드 (예: 배당, 감사보고서)",
                "days": "최근 N일 (bgn/end 를 주면 무시됨)",
                "detail_ty": "상세유형 코드 (선택)",
                "bgn": "조회 시작일 YYYYMMDD (선택)",
                "end": "조회 종료일 YYYYMMDD (선택)",
                "limit": "최대 건수 (기본 50, 최대 200)"},
     "required": ["keyword"]},
    {"name": "kind_search_disclosures",
     "description": ("KIND(한국거래소 공시채널)로 **전체 상장사** 공시를 보고서명으로 검색한다. "
                     "**전체 상장사 대상 검색이 필요하면 이걸 써라** — OpenDART(dart_list_disclosures)는 "
                     "회사(corp_code)를 지정하지 않으면 조회기간이 3개월로 제한되고 시간당 한도에 걸려 "
                     "시장 전수 조사가 사실상 불가능하다. KIND 는 API 키가 없고, 3년이 넘는 기간은 도구가 "
                     "3년 창으로 나눠 한 번에 훑는다(50건이 넘으면 전체를 CSV 로 저장). 결과가 비면 더 짧은 부분 문자열로 재시도하라"
                     "(KIND 의 보고서명 표기가 DART 와 다를 수 있다 — 예: '현금ㆍ현물배당결정' → '배당'). "
                     "결과의 kind_acptno 는 KIND 번호다 — DART 접수번호가 아니라서 dart_get_document 에 넣으면 "
                     "다른 회사 문서가 나온다. DART 원문은 dart_list_disclosures 로 rcept_no 를 구해 받는다."),
     "params": {"report_nm": "보고서명 또는 그 일부 (예: 현금ㆍ현물배당결정, 유상증자, 배당)",
                "bgn": "조회 시작일 YYYYMMDD (선택, 생략 시 최근 120일)",
                "end": "조회 종료일 YYYYMMDD (선택, 생략 시 오늘)",
                "limit": "최대 건수 (기본 100, 최대 10000). 50건이 넘으면 전체를 CSV 로 저장하고 경로를 돌려준다"},
     "required": ["report_nm"]},
    {"name": "dart_get_document",
     "description": ("접수번호(14자리)의 공시 원문을 서버가 직접 받아 워크스페이스 원문/ 에 저장하고 "
                     "절(장·항) 색인을 돌려준다(코드·제목·offset·글자수). section(제목 일부) 또는 "
                     "code(절 코드)를 주면 그 절 본문을 돌려준다 — 길면 offset/limit 으로 넘겨 읽는다. "
                     "결과의 extract_evidence 를 그대로 extract_evidence 도구에 넘기면 정형 추출로 이어진다. "
                     "**원문 안에서 낱말을 찾을 때는 find 를 써라**(예: find='양도제한|가득조건') — 찾은 곳의 "
                     "앞뒤 문맥·절·위치를 한 번에 준다. 받은 원문을 셸(grep·sed·wc)로 다시 읽지 마라. "
                     "별도 스크립트로 원문을 받지 마라(PC 에 따라 별도 파이썬의 외부 연결이 막혀 있다)."),
     "params": {"rcpno": "DART 접수번호 14자리(dart_list_disclosures 의 rcept_no. KIND 번호 kind_acptno 는 안 된다)",
                "rcpnos": "접수번호 배열 — 여러 원문을 같은 find/section/code 로 한 번에(최대 20). 한 차례에 하나씩 부르지 마라. 문서마다 따로 결과·실패를 돌려주고 본문 분량은 문서 수로 나눈다",
                "section": "절 제목 일부(예: 주주에 관한 사항)",
                "code": "절 코드(AASSOCNOTE, 색인에서 얻음)", "offset": "절 본문 시작 글자(기본 0)",
                "limit": "돌려줄 글자 수(최대 20000)", "refresh": "1 이면 저장본 대신 다시 받음",
                "find": "찾을 말(여러 개는 | 로, 최대 8개). section/code 와 함께 주면 그 절 안에서만"},
     "required": [], "required_any": [["rcpno"], ["rcpnos"]]},
    {"name": "law_search",
     "description": ("국가법령정보센터에서 **현행 법령**(법률·시행령·시행규칙)과 **행정규칙**(금융위 고시·금감원 세칙 등)을 "
                     "이름으로 찾는다(이름·ID·시행일). 법령 원문이 필요하면 안내서 검색(guide_bundle)보다 이걸 먼저 써라 — "
                     "받아 둔 안내서에는 법령 원문이 없다. 거래소 공시규정·기업공시서식 작성기준은 여기 없다."),
     "params": {"query": "이름 또는 일부(예: 상법, 증권의 발행 및 공시 등에 관한 규정)",
                "kind": "법령(기본) · 행정규칙 · 전체",
                "limit": "최대 건수(기본 10)"},
     "required": ["query"]},
    {"name": "law_article",
     "description": ("현행 법령의 조문 본문(항·호·목 펼침)과 시행일·공포일·출처를 가져온다. "
                     "조문 번호를 모르면 find 로 낱말이 들어간 조문을 먼저 찾는다(예: law='상법', find='자기주식|소각'). "
                     "답에는 '법령명 제n조(시행 YYYY-MM-DD)'로 출처를 밝힌다. 법령명은 정확한 이름(law_search 결과). "
                     "행정규칙(고시·세칙)도 같은 방식이다(조문 번호 예: 제5-1조)."),
     "params": {"law": "법령·행정규칙 이름(정확히)",
                "articles": "조문 번호(여러 개는 쉼표, 최대 10개). 예: 제341조, 제342조의2, 343, 제5-1조",
                "find": "조문 번호 대신 찾을 말(여러 개는 |). 들어간 조문 번호·제목·발췌를 돌려준다"},
     "required": ["law"]},
    {"name": "law_cases",
     "description": ("법제처 **법령해석례**와 **판례**, 국세청·재정경제부(옛 기획재정부) **세법해석**(질의회신·사전답변), "
                     "**조세심판원 재결례**를 찾고 읽는다. query 로 목록(제목 기준 검색), id 로 본문"
                     "(해석례: 질의요지·회답·이유, 판례: 판시사항·판결요지·전문, 세법해석: 요지·회신·사실관계·관련 법령, "
                     "조세심판: 재결요지·주문·이유·관련법령). 판례는 출처에 따라 본문이 없을 수 있다. "
                     "세법해석·조세심판은 최근 것부터 나오며 where='본문' 이면 본문에서 찾는다. "
                     "검색어의 낱말이 모두 든 것만 걸리니 핵심 낱말 한두 개로 찾는다(낱말을 더하면 오래된 몇 건만 남는다). "
                     "인용할 때는 세법해석은 문서번호와 해석일자, 조세심판은 청구번호와 의결일자를 밝힌다."),
     "params": {"kind": "해석례 · 판례 · 세법해석 · 조세심판", "query": "제목에 들어갈 핵심어(예: 주주총회 결의 취소)",
                "id": "목록의 id(본문 읽기)", "limit": "목록 최대 건수(기본 10)",
                "where": "세법해석·조세심판만: 제목(기본) · 본문",
                "offset": "세법해석·조세심판 본문이 잘렸을 때 이어 읽을 위치(결과의 next_offset)"},
     "required": ["kind"]},
    {"name": "dart_get_section",
     "description": ("dart_get_document 로 특정한 절을 **다른 원문들**에서 같은 자리로 가져온다 "
                     "(연도별·회사별 비교). rcpnos 는 접수번호 배열, code 는 절 코드(우선), section 은 "
                     "제목 일부. 실물 사업보고서는 일부 절(회사의 개요·이사회·임원 및 직원)에 코드가 없으니 "
                     "그때는 section 으로 준다. 한 번에 12건. 처리 목록 processed·미처리 pending·실패 failed를 반환하며 pending은 다음 요청으로 보낸다. 문서마다 저장 경로·offset·본문을 준다."),
     "params": {"rcpnos": "접수번호 배열", "code": "절 코드(AASSOCNOTE)", "section": "절 제목 일부",
                "limit": "문서당 본문 글자 수(기본 6000)"},
     "required": ["rcpnos"]},
    {"name": "dart_get_financials",
     "description": "OpenDART 정형 재무제표를 지정 사업연도·별도/연결별로 묶음 조회한다. 전체 계정 CSV·원시 JSON·필드 근거를 저장하고 주요 손익을 반환한다. 금액·통화·접수번호·당기/누적을 보존한다. API 수치는 이미 evidence_query로 조회할 수 있으며 같은 값의 재추출은 필요 없다. 주석·전환사채 조건은 원문 별도 확인. 자료 없음은 0이 아니다.",
     "schema": {"type": "object", "properties": {
         "corp_code": {"type": "string", "pattern": "^[0-9]{8}$"},
         "years": {"type": "array", "items": {"type": "integer", "minimum": 2015}, "minItems": 1, "maxItems": 10},
         "report_code": {"type": "string", "enum": ["11011", "11012", "11013", "11014"], "description": "11011 사업보고서(기본), 11012 반기, 11013 1분기, 11014 3분기"},
         "fs_divs": {"type": "array", "items": {"type": "string", "enum": ["CFS", "OFS"]}, "minItems": 1, "maxItems": 2, "description": "CFS 연결, OFS 별도. 기본 둘 다"},
         "refresh": {"type": "boolean", "description": "24시간 조회 캐시를 사용하지 않고 새로 받기"}},
         "required": ["corp_code", "years"]}},
    {"name": "dart_get_bond_issues",
     "description": "OpenDART 전환사채 발행결정 정형표를 조회하고 금액·이율·만기·전환가액·기간 등 원문 필드 근거를 저장한다. 저장된 API 값은 재추출하지 않는다. 최초접수일 기준 조회이며 과거 스냅샷·상환잔액 원장이 아니다. 실제 발행, 전환·상환·리픽싱·주식병합·풋콜 일정은 공시목록과 원문으로 추가 확인한다.",
     "schema": {"type": "object", "properties": {
         "corp_code": {"type": "string", "pattern": "^[0-9]{8}$"},
         "bgn": {"type": "string", "pattern": "^[0-9]{8}$"},
         "end": {"type": "string", "pattern": "^[0-9]{8}$"},
         "refresh": {"type": "boolean"}}, "required": ["corp_code", "bgn", "end"]}},
    {"name": "naver_stock_info", "description": "네이버 증권 API를 통한 상장사 종목 정보 및 시세/재무 요약을 조회한다.",
     "params": {"query": "종목코드 6자리(영문 섞인 신규 코드 포함) 또는 상장사 이름"}},
    {"name": "stock_price_series", "description": "종목의 일별 시세(종가·시가·고가·저가·거래량)를 기간으로 받아 작업 폴더에 CSV 로 저장하고 요약(행 수·첫/끝 종가·최고/최저)을 돌려준다. 주가 추이·전환가액 비교는 이 도구로 받고 직접 수집 스크립트를 짜지 않는다. 수정주가 여부는 미확인이라 액면분할·병합 전후는 원문으로 확인한다.",
     "params": {"code": "종목코드 6자리(영문 섞인 신규 코드 포함) 또는 상장사 이름", "start": "시작일 YYYYMMDD", "end": "종료일 YYYYMMDD", "out": "저장 파일명(선택)"},
     "required": ["code", "start", "end"]},
    {"name": "krx_listings", "description": "거래소 신규상장현황(시장·상장일·상장유형·공모가·공모금액·최초상장주식수·종목코드) 또는 상장예비심사(청구일·심사결과·주선인, 상장 전 회사 포함) 목록을 기간으로 한 번에 받아 CSV 로 저장한다. 상장일·공모가·상장유형이 필요하면 신규상장 공시와 원문을 회사마다 받지 말고 이 도구를 먼저 쓴다. 로컬 거래소 표가 없는 PC 에서도 된다. 신규상장 목록에는 종목코드로 확정한 DART 고유번호 열이 함께 온다(갓 상장한 회사 포함): 회사마다 dart_search_corp 로 다시 찾지 않는다.",
     "params": {"kind": "신규상장(기본) 또는 예비심사", "bgn": "시작일 YYYYMMDD(상장일·청구일 기준, 기본 1년 전)", "end": "종료일 YYYYMMDD(기본 오늘)"},
     "required": []},
    {"name": "evidence_export", "description": "이 작업에서 저장된 필드 근거(extract_evidence·정형 수집)를 접수번호·발행사 기준으로 모아 작업 폴더에 근거.json 으로 쓴다. 근거 JSON 을 손으로 조립하지 말고 이 도구를 쓴다. 값·인용 위치·상태를 그대로 옮기며 의미 검증은 하지 않는다.",
     "params": {"receipts": "접수번호 목록(배열). receipts·issuer 중 하나는 반드시 준다", "issuer": "발행사 고유번호 또는 이름. receipts·issuer 중 하나는 반드시 준다", "out": "저장 파일명(기본 근거.json)"}, "required": []},
    {"name": "search_guide",
     "description": ("보유 중인 공시서식의 작성안내(거래소 기재요령·DART 작성지침)를 "
                     "검색한다. 항목에 무엇을 어떻게 적어야 하는지 확인할 때 반드시 "
                     "이 도구로 확인하고, 답변에 출처(서식코드·버전)를 함께 적는다. "
                     "결과가 비면 '보유 자료에 없음'이라고 말하고 추측하지 않는다."),
     "params": {"query": "찾을 내용 (예: 자기주식 취득예정금액 기재 방법)",
                "code": "특정 서식으로 한정할 때 서식코드 (선택)"},
     "required": ["query"]},
    {"name": "form_deadline",
     "description": ("서식의 제출 기한 근거를 찾는다. 규정·기재요령에서 그 서식에 대해 "
                     "적힌 문장을 출처와 함께 돌려준다. 기한을 묻는 질문에는 기억에 "
                     "의존하지 말고 이 도구로 확인하라. 날짜 계산이 필요하면 근거 문장을 "
                     "그대로 인용하고 계산 근거를 밝혀라."),
     "params": {"code": "서식코드 (예: 70953)"},
     "required": ["code"]},
    {"name": "convert_doc",
     "description": ".dsd/.ksd 문서를 엑셀(.xlsx)로 변환해 워크스페이스에 저장한다. "
                    "데이터용 공시 문서에서 값을 읽을 때 쓴다(작업용 문서는 해체하지 말 것).",
     "params": {"path": "워크스페이스 안의 .dsd 또는 .ksd 경로"}},
    {"name": "search_forms",
     "description": ("서식 카탈로그 검색 — 거래소(KIND)·DART 서식을 이름으로 찾는다. "
                     "문서가 없는 작업에서 서식으로 만들 문서라면 이걸로 먼저 찾아라. "
                     "정확히 1건이면 register_form 으로 등록하고, 여럿이면 _질문.json "
                     "홀더 규약대로 사용자에게 물어라."),
     "params": {"query": "서식 이름 또는 키워드 (예: 주주총회소집공고)",
                "limit": "최대 건수 (기본 10)"},
     "required": ["query"]},
    {"name": "register_form",
     "description": ("서식 코드로 이 작업에 빈 문서를 등록한다(엑셀 서식까지 생성). "
                     "search_forms 결과의 kind 와 code 를 그대로 넘겨라. "
                     "이미 문서가 있는 작업에는 쓸 수 없다."),
     "params": {"code": "서식 코드 (search_forms 결과의 code)",
                "kind": "krx 또는 dart (search_forms 결과의 kind)"},
     "required": ["code", "kind"]},
    {"name": "use_skill",
     "description": ("지난 작업에서 검증된 절차서를 꺼낸다. 시스템 프롬프트의 "
                     "[쓸 수 있는 스킬] 목록에 해당하는 일이면 **먼저 이 도구로 본문을 "
                     "읽고 그대로 따르라** — 방법을 처음부터 더듬으면 같은 시간을 다시 쓴다."),
     "params": {"name": "스킬 이름(목록에 적힌 그대로)"},
     "required": ["name"]},
    {"name": "hwpx_inspect",
     "description": ("한글(.hwpx) 양식의 표와 칸을 열거한다 — 칸 번호(표-행-열), 칸 크기, 그 칸에 들어가는 분량(몇 줄·약 몇 자), "
                     "지금 적힌 글자, 표가 쪽을 넘을 수 있는지. 한글 양식을 채우기 전에 먼저 불러 칸마다 쓸 분량을 정한다. "
                     ".hwpx 를 zip 으로 풀어 XML 을 직접 고치는 스크립트를 짜지 않는다."),
     "schema": {"type": "object",
                "properties": {"path": {"type": "string", "description": "워크스페이스 안의 .hwpx 경로(이름만 줘도 찾는다)"},
                               "table": {"type": "integer", "description": "이 번호의 표만(생략하면 전부)"},
                               "empty_only": {"type": "boolean", "description": "빈 칸만"}},
                "required": ["path"]}},
    {"name": "hwpx_fill",
     "description": ("한글(.hwpx) 양식의 칸을 채워 다른 이름으로 저장한다. 원본은 그대로 둔다. "
                     "칸마다 들어가는 줄 수를 재서 넘치면 저장하지 않고 칸별 분량을 돌려준다: 그 분량 안으로 글을 줄여 다시 부른다. "
                     "칸이 늘어나도 되는 양식이면 grow=true(표가 쪽에 담기지 않으면 그때도 거절). "
                     "글의 줄바꿈은 문단이 된다. 안내 글(회색 예시)이 든 칸은 style_from 으로 본문 칸의 글자 모양을 빌린다. "
                     "표 밖 글자나 한 번만 나오는 짧은 글자는 replace 로 바꾼다."),
     "schema": {"type": "object",
                "properties": {"path": {"type": "string", "description": "채울 원본 .hwpx 경로"},
                               "out": {"type": "string", "description": "저장할 새 파일 이름(.hwpx, 원본과 달라야 한다)"},
                               "cells": {"type": "array", "description": "채울 칸들",
                                         "items": {"type": "object",
                                                   "properties": {"cell": {"type": "string", "description": "칸 번호 표-행-열(예: 0-8-2)"},
                                                                  "text": {"type": "string", "description": "넣을 글(줄바꿈 = 문단)"},
                                                                  "style_from": {"type": "string", "description": "글자·문단 모양을 빌릴 칸 번호(선택)"}},
                                                   "required": ["cell", "text"]}},
                               "replace": {"type": "array", "description": "본문에 한 번만 나오는 글자 바꾸기",
                                           "items": {"type": "object",
                                                     "properties": {"old": {"type": "string"}, "new": {"type": "string"}},
                                                     "required": ["old", "new"]}},
                               "grow": {"type": "boolean", "description": "칸이 늘어나는 것을 받아들인다(기본 false)"}},
                "required": ["path", "out"]}},
    {"name": "dsd_inspect",
     "description": ("공시 문서(.dsd)의 편집 가능한 자리를 열거한다 — 입력필드(코드·등장순·"
                     "현재값), 표 밖 문단, 반복표 그룹, 표지 텍스트. 거래소 서식(.ksd)은 "
                     "항목(locator k1…·라벨·현재값·선택지)을 돌려준다. dsd_edit 전에 반드시 "
                     "호출해 locator 와 sha256 을 얻는다. .dsd·.ksd 를 zip 으로 직접 풀어 고치거나 다시 압축하지 않는다."),
     "params": {"path": "워크스페이스 안의 .dsd 또는 .ksd 경로",
                "what": "all|fields|paragraphs|repeats|cover|anchors|slots (기본 all). anchors=상호참조 앵커와 편집기 열기 문제, slots=단위서식 슬롯(번호·자리·든 단위서식·여러 벌 여부·넣을 수 있는 단위서식 파일)",
                "query": "코드·값·문장으로 좁히기 (선택)"},
     "required": ["path"]},
    {"name": "dsd_edit",
     "description": ("공시 문서(.dsd)를 한 트랜잭션으로 직접 고친다. 이미지도 {kind:image,image:상대경로,after_text:고유문장}으로 같은 changes에 넣는다. 엑셀 서식은 요청 시 생성. "
                     "changes 는 JSON 배열: "
                     '[{"kind":"field","code":"ACODE","occ":1,"value":"…","expect":"현재값"},'
                     '{"kind":"text","expect":"현재 문자열","new":"새 문자열"},'
                     '{"kind":"para","index":3,"new":"…","expect":"…"},'
                     '{"kind":"repeat","group":21,"rows":[{"CODE1":"값","CODE2":"값"}]},'
                     '{"kind":"drop_table","table":12,"expect":"표 안 글자 일부"},'
                     '{"kind":"replace_table","table":31,"from_table":28,"mode":"copy|blank","expect":"원본 표 글자"}(표 통째 교체·blank 는 숫자만 비움, 기초:=기말),'
                     '{"kind":"add_row","table":5,"after_row":2,"cells":["항목","",""]},{"kind":"drop_row","table":5,"row":3,"expect":"첫 칸 글자"},'
                     '{"kind":"add_col","table":5,"after_col":1,"head":"열 제목"}(입력필드·서식 표가 아닌 일반 표만. 행은 세로 병합 안에서도 되고 병합 수·높이는 도구가 맞춘다),'
                     '{"kind":"fin_rows","table":8,"after_row":1,"rows":[["Ⅰ. 유동자산","","709,851,555","","633,006,018"],{"name":"현금및현금성자산","level":2,"values":["103,636,724","","72,234,813"]}],"drop_rows":[2]}'
                     "(표준 재무제표 표(ACLASS=FINANCE: 재무상태표·손익계산서·현금흐름표·자본변동표)에 계정 행 넣기. 계정마다 한 행이고 값은 금액 칸 순서대로. "
                     "한 칸에 줄바꿈으로 계정 여럿을 넣는 변경은 거부된다. 수준·계정코드·열 폭은 도구가 맞추고 drop_rows 로 빈 견본 행을 지운다),"
                     '{"kind":"fin_split"}(이미 한 칸에 몰린 계정을 행으로 풀기. table 을 주면 그 표만),'
                     '{"kind":"add_para","after":3,"new":"…","expect":"문단 3 의 글자"}(문단 3 뒤에 새 문단),{"kind":"drop_para","index":3,"expect":"문단 3 의 글자"}(문단 통째로 삭제),'
                     '{"kind":"add_table","after":3,"expect":"문단 3 의 글자","unit":"(단위: 원)","head":[[{"text":"구분","rowspan":2},{"text":"당기말","colspan":2}],["유동","비유동"]],"rows":[["현금","1,000","200"]],"widths":[40,30,30]}'
                     "(주석 등 서식에 표 자리가 없는 곳에 새 일반 표. 칸은 글자 또는 {text,colspan,rowspan}, 행마다 열 수가 같아야 한다. 표를 '|' 문단으로 넣지 않는다),"
                     '{"kind":"para_to_table","first":4,"last":9,"expect":"문단 4 의 글자","head_rows":1,"unit":"(단위: 원)"}(이미 넣은 \'A | B | C\' 연속 문단을 표 하나로),'
                     '{"kind":"unit","slot":7,"unit":"단위서식 파일 이름"}(슬롯에 단위서식 넣기, 번호·파일은 dsd_inspect what=slots. multi=true 슬롯은 여러 벌을 뒤에 붙이고 아니면 한 벌만 받는다),{"kind":"normalize"}]. '
                     "이월 초안(.rollover.json 이 있는 문서)에서는 para·text·글자 칸 변경이 숫자·날짜·기간 표기·토큰만 바뀐 것이어야 통과한다. "
                     "문장 추가·문단 비움은 거부된다(사용자가 문구 수정을 지시했을 때만 rewrite:true 와 reason). "
                     "편집기가 '(Adx)'로 열기를 거부하면 상호참조 표가 두 벌이거나 짝이 없는 것이다: dsd_inspect what=anchors 로 "
                     "찾고 drop_table 로 남는 한 벌을 뺀다. normalize 는 내용 그대로 BOM·meta 크기만 편집기 저장본 꼴로 맞춘다. "
                     "expect 가 현재값과 다르거나 locator 가 애매하면 전체가 거부되고 파일은 "
                     "바뀌지 않는다. 표지(COVER)·문단·반복행 추가는 이 도구로 한다. "
                     '거래소 서식(.ksd)은 [{"locator":"k12","value":"…"}] 로 값만 바꾸고(선택지는 코드나 라벨) KINDart 엑셀 서식이 따라 갱신된다.'),
     "params": {"path": "워크스페이스 안의 .dsd 또는 .ksd 경로",
                "changes": "변경 묶음 JSON 배열",
                "sha256": "dsd_inspect 가 준 sha256 (문서가 그 사이 바뀌면 거부)",
                "strict": "true 이면 백데이터 정본과 다른 값이 있을 때 적용 거부 (기본 false)"},
     "required": ["path", "changes", "sha256"]},
    {"name": "dsd_readiness",
     "description": ("공시 문서(.dsd) 완료 점검표: 빈 입력필드 수·코드, 비교 표의 빈 당기 칸(홀더) 수, "
                     "서식 홀더 토큰(XX·(단위 : )), 합계 행 산술 불일치, 전기 대비 급변동 칸, 이월 review "
                     "미처리 항목, 짝 표 순서(pair_order: 전기 표가 당기 표보다 앞 — 당기 표가 위여야 한다), "
                     "본문의 비운 자리 토큰([[*****]] 숫자·[[OOOOO]] 문구)과 넣으면 안 되는 안내 문구, 토큰만 남은 문단(placeholders), "
                     "편집기(cp949)가 못 읽는 글자(editor_encoding), 표준 재무제표 표에서 한 칸에 몰린 계정(finance_crammed: fin_split 으로 푼다)과 표준 계정과목에 없는 이름(finance_nonstandard: 편집기 재무제표검사에서 같은 이름이 걸리므로 보고서에 적는다), 공시 URL 에서 옛 판을 현재 서식으로 옮긴 문서의 새 서식에만 있는 절·표·슬롯(port_new_parts, filled=false 가 남은 것). 문서를 '완료'라고 보고하기 전에 반드시 부르고, 남은 항목을 보고서에 "
                     "그대로 적는다(ready 가 false 면 완료가 아니다)."),
     "params": {"path": "워크스페이스 안의 .dsd 경로"},
     "required": ["path"]},
    {"name": "document_tables",
     "description": "저장된 DART XML·DSD의 비정형 표(증자 이력·주식 변동 등)를 공통 파서로 JSON·CSV 추출. 원문 사본·셀 문자 위치·병합 보존. 빈 칸·열 누락·단위 표기 변화 우선 미리보기. 업무 판단·수치 환산 없음. query는 절 제목·표묶음·첫 두 행 검색 후 결과가 없으면 본문까지 확장해 후보를 표시. 전체 자료는 반환 파일에 보존.",
     "params": {"path": "작업 폴더의 XML·DSD 경로", "query": "절·표 머리행 우선 검색어(공백으로 나눈 모든 낱말 포함, 생략 시 모든 표)"},
     "schema": {"type": "object", "properties": {"path": {"type": "string", "minLength": 1}, "query": {"type": "string"}}, "required": ["path"], "additionalProperties": False},
     "required": ["path"]},
    {"name": "dart_statements",
     "description": ("감사보고서·사업보고서 원문의 재무제표 표(손익계산서·재무상태표·현금흐름표·자본변동표)를 연도별 비교표 "
                     "CSV 로 한 번에 만든다(원문 3건 0.1초). 비상장사처럼 dart_get_financials 에 자료가 없을 때 쓴다. 여러 해 "
                     "원문을 주면 연도별로 합치고(그 해가 당기인 원문 값 우선, 없으면 다음 해 원문의 전기 값), 주석 번호가 "
                     "달라도 같은 과목으로 묶는다. 과목·연도별 근거(접수번호·기간·원문 행 위치)도 자동 저장돼 근거.json 은 "
                     "evidence_export(receipts) 한 번으로 나온다. 숫자를 extract_evidence 로 다시 뽑거나 표를 "
                     "스크립트로 파싱하지 마라."),
     "params": {"rcpnos": "원문 접수번호 배열(감사보고서·사업보고서)",
                "kind": "손익계산서|재무상태표|현금흐름표|자본변동표 (기본 손익계산서)",
                "consolidated": "true 면 연결재무제표 (기본 별도)",
                "out": "저장할 CSV 이름(선택)"},
     "required": ["rcpnos"]},
    {"name": "run_automation",
     "description": ("등록된 자동 작업(LLM 없이 도는 프로그램)을 돌린다. name 을 비우면 목록(이름·설명·인자·마지막 실행)을 준다. "
                     "지난 조사에서 굳힌 수집기가 있으면 같은 수집을 처음부터 다시 하지 말고 이것으로 돌린다. 결과 파일은 자동 작업의 "
                     "작업 폴더에 남고 경로를 돌려준다. 인자의 기간은 -7d·today 같은 상대값도 된다."),
     "params": {"name": "자동 작업 이름(비우면 목록)", "params": "인자 객체(선택, 노출된 인자만)"},
     "required": []},
    {"name": "consult_expert",
     "description": ("자료 구조·조회 방식·재무 지식을 가진 전문가에게 묻는다. 도구 결과가 예상과 다를 때(빈 결과·오류·형식 불일치), "
                     "계획에 없는 조회가 필요할 때, 어느 문서·절·보고서명·기간을 써야 할지 모를 때 혼자 탐색하기 전에 쓴다. "
                     "상황(쓴 도구·인자·결과 요지)을 함께 적으면 다음 수를 구체적으로 답한다."),
     "params": {"question": "물을 것과 상황(도구·인자·결과 요지)"},
     "required": ["question"]},
    {"name": "financial_brief",
     "description": ("한 회사의 여러 해 재무제표 비교와 관련 기사를 한 번에 준비한다: 회사 찾기 → 사업보고서·감사보고서 목록 → "
                     "재무제표 표 CSV(자료 없는 해는 '자료 없음' 열) → 전년 대비 증감률·매출 대비 비율 → 기사(날짜·언론사·링크) → "
                     "근거.json. '○○의 N개년 손익(재무상태표·현금흐름표) 비교·변화 설명' 질문은 이 도구 한 번으로 시작하고, "
                     "결과를 다시 조회·계산하지 말고 바로 답변을 쓴다. 상장사·비상장사 모두 된다."),
     "params": {"company": "회사 이름 또는 고유번호(8자리)", "years": "몇 개년(기본 5)",
                "kind": "손익계산서|재무상태표|현금흐름표|자본변동표 (기본 손익계산서)",
                "consolidated": "true 면 연결 (기본 별도)", "news": "false 면 기사 검색 생략 (기본 true)",
                "news_queries": "기사 검색어 배열(선택, 주면 기본 검색어 대신)"},
     "required": ["company"]},
    {"name": "news_search",
     "description": ("네이버 뉴스 검색을 검색어 여러 개(최대 8)로 한 번에 동시에 돌려 같은 기사를 합치고, must 낱말이 하나라도 "
                     "들어간 기사만 날짜순으로 짧게(날짜·언론사·제목·요약·링크) 돌려준다. 기사를 손질·재검색하는 셸 호출을 "
                     "여러 번 하지 말고 이 도구 한두 번으로 끝낸다. 요약은 API 글 그대로라 사실로 단정하지 않는다. 기간 거르기가 API 에 없어 과거 기사는 검색어에 연도를 넣는다(예: '업스테이지 2023 매출')."),
     "params": {"queries": "검색어 배열(2글자 이상, 최대 8개). 예: ['업스테이지 매출', '업스테이지 영업손실', '업스테이지 투자 유치']",
                "must": "이 낱말 중 하나라도 제목·요약에 있는 기사만(선택). 예: ['매출', '적자', '손실', '투자']",
                "since": "이 날짜 이후 기사만 YYYYMMDD(선택)", "until": "이 날짜 이전 기사만 YYYYMMDD(선택)",
                "display": "검색어마다 받을 건수(기본 30, 최대 100)", "limit": "돌려줄 최대 건수(기본 20)",
                "out": "기사 목록 CSV 파일명(사용자가 파일을 요청했을 때만)"},
     "required": ["queries"]},
    {"name": "form_map",
     "description": ("서식 지도: 공시 문서·서식(.dsd/.dst)이나 DART 원문 XML 안에서 항목이 어느 절·표·입력필드에 "
                     "있는지 바로 찾는다(모델 없이 문서 구조로 계산, 0.2초). 결과는 표 번호(dsd_inspect cell_id 의 t번호), "
                     "절 경로, 표묶음 종류(ACLASS), 머리행, 입력필드 코드·이름표·cell_id. 서식 코드별로 쌓인 '찾은 위치' "
                     "메모가 있으면 먼저 나온다. contents.xml 을 풀어 정규식으로 표를 뒤지기 전에 이것부터 부른다."),
     "params": {"path": "워크스페이스 안의 .dsd/.dst/.xml 경로",
                "query": "찾을 항목(예: '자금 사용실적 기준일', '최대주주 소유주식')"},
     "required": ["path", "query"]},
    {"name": "form_note",
     "description": ("서식 지도에 '찾은 위치'를 남긴다. 한 번에 못 찾고 여러 번 뒤져서 찾은 항목은 반드시 남겨, 다음 "
                     "작업이 바로 찾게 한다. 서식 코드(문서의 DOCUMENT-NAME ACODE)별로 쌓인다."),
     "params": {"path": "그 서식을 쓰는 워크스페이스 문서 경로(.dsd/.dst/.xml)",
                "item": "항목 이름(예: '7-2 자금 사용실적 기준일')",
                "where": "위치(예: '7-2 절 FUND 표 위 기준일 표, 입력필드 BASE_DT')",
                "note": "주의할 점(선택)"},
     "required": ["path", "item", "where"]},
    {"name": "dsd_add_image",
     "description": ("공시 문서(.dsd)에 이미지를 넣는다: 워크스페이스의 PNG/JPEG/GIF 파일을 문서 zip "
                     "엔트리로 덧붙이고(DART 편집기 규약: CP949 파일명·플래그 0), 지정한 자리 뒤에 "
                     "<IMAGE> 블록(가로 600 이내로 축소, 캡션 선택)을 넣는다. 자리는 after_text(문서 안 "
                     "고유한 문장) 또는 after_para(dsd_inspect 의 문단 index) 중 하나. 대표이사 확인서·"
                     "차트·조직도 같은 그림에 쓴다. 가드가 참조↔엔트리를 대조하므로 이름 불일치는 거부된다."),
     "params": {"path": "워크스페이스 안의 .dsd 경로",
                "image": "워크스페이스 안의 이미지 파일 경로(.png/.jpg/.gif)",
                "after_text": "이 문장이 든 요소 뒤에 넣는다(고유해야 함)",
                "after_para": "또는 문단 index(dsd_inspect paragraphs)",
                "caption": "그림 설명(선택)",
                "width": "표시 가로 픽셀(선택, 기본 원본과 600 중 작은 값)",
                "sha256": "dsd_inspect 가 준 sha256"},
     "required": ["path", "image"]},
    {"name": "work_messages", "description": "현재 문서 작업과 연결된 작업·공유 범위·전달 요청·답변을 조회한다. before로 이전 30건을 조회한다.",
     "params": {"before": "이전 페이지의 before 값(선택)"}, "required": []},
    {"name": "send_work_message", "description": "연결된 작업의 에이전트에게 변경 요청을 전달한다. 현재 문서·엑셀 서식 사본이 함께 전달된다. 상대 파일을 직접 편집하지 않는다. 연결 요청을 처리 중이면 원래 보낸 작업에 답변만 전달하며 새 실행을 만들지 않는다.",
     "params": {"peer": "연결된 대상 작업 tid", "text": "변경 내용·적용 범위·확인할 사항", "mode": "review(기본): 받는 작업에서 확인. immediate: 사용자가 이번 요청에서 바로 반영을 지시한 경우만", "files": "함께 전달할 추가 자료의 현재 작업 폴더 상대 경로 배열(선택)"}, "required": ["peer", "text"],
     "schema": {"type": "object", "properties": {"peer": {"type": "string"}, "text": {"type": "string", "maxLength": 12000}, "mode": {"type": "string", "enum": ["review", "immediate"]}, "files": {"type": "array", "items": {"type": "string"}}}, "required": ["peer", "text"], "additionalProperties": False}},
    {"name": "set_work_document",
     "description": "저장한 DSD 결과를 화면과 후속 요청의 작업 문서로 선택한다. 원본 파일과 기존 엑셀은 보존한다. 파일을 새로 만든 것만으로는 화면의 작업 문서가 바뀌지 않는다.",
     "params": {"path": "작업 폴더 바로 아래 저장한 결과 .dsd 경로"}, "required": ["path"]},
    {"name": "dsd_rollover",
     "description": ("회차 이월(전기 문서 → 이번 회차 초안) 변경 묶음을 알고리즘이 제안한다: "
                     "제N기 표기 승계, 보고 기간 필드, 비교 표의 당기→전기 열 이동(당기 열은 빈 칸, "
                     "입력필드 본표 포함), 〈당기〉/〈전기〉·(당분기)/(전분기) 짝 표(꼬리표가 작은 표에 있어도 읽음), "
                     "행 블록 표(자본변동표), 연도 텍스트. 분기·반기 표기(당분기말·당반기)도 읽되 '당분기말|전기말'처럼 "
                     "기간이 안 맞는 비교는 당기만 비우고 전기 열은 review 로 돌린다(직전 사업보고서 값). "
                     "표 자리는 바꾸지 않는다(당기 표가 위). 결과는 묶음(groups)별 건수·표본과 review(못 옮긴 표 전부·"
                     "판단 대상)로 온다. 먼저 apply 없이 불러 review 를 읽고 판단한 뒤, 적용할 "
                     "묶음만 groups 에 적어 apply=true 로 다시 부른다(적용은 dsd_edit 와 같은 6단 "
                     "게이트를 거친다). 적용 성공 시 결과를 화면의 작업 문서로 선택한다. 당기를 비우는 요청이면 빈 칸은 정상이며 rollover_ready로 이월 완료를 확인한다."),
     "params": {"path": "워크스페이스 안의 전기 .dsd 경로(사본에서 작업할 것)",
                "groups": "적용 묶음(콤마): table_shift,pair_shift,block_shift,period_labels,period_fields,narrative_numbers (기본 6개). "
                          "pair_shift 는 짝 표 통째 교체(전기 := 옛 당기 표, 당기 := 숫자 비움·기초:=기말), narrative_numbers 는 서술 속 당기 숫자 → [[*****]]. "
                          "year_texts,date_fields,year_texts_old는 날짜·과거 사실을 바꿀 수 있어 개별 확인 후 선택",
                "apply": "true이면 적용, false 또는 생략이면 제안만",
                "sha256": "적용 때 dsd_inspect/제안이 준 sha256",
                "delta": "기수 증분(기본 1)"},
     "required": ["path"]},
    {"name": "run_steps",
     "description": ("여러 조회 단계를 한 번에 돈다(그래프 실행). 독립인 단계는 병렬로, 앞 단계 결과를 받는 단계는 기계 참조로 잇는다. "
                     "참조 꼴: args 값에 \"$<id>.<경로>\"(JSON 결과, 목록은 [*], 예 \"$1.results[*].rcpno\") 또는 "
                     "\"$<id> ~ <정규식>\"(글 결과에서 일치 전부, 예 \"$1 ~ \\\\d{14}\"). "
                     "실패한 단계의 후속만 건너뛰고 나머지는 돈다. 결과는 단계마다 따로(steps[].ok, failed[].reason) — 실패한 단계만 고쳐 다시 보낸다. "
                     "한 번에 12단계, 읽기·조회 도구만(변경 도구는 순서를 지켜 직접 부른다). "
                     "여러 후보 중 맞는 것을 고르는 판단은 참조로 못 한다 — 그때는 단계를 나눠 결과를 보고 고른다."),
     "params": {"steps": "단계 목록 [{id, tool, args}] — id 를 비우면 1,2,3…"},
     "required": ["steps"],
     "schema": {"type": "object",
                "properties": {"steps": {"type": "array", "maxItems": 12,
                                         "items": {"type": "object",
                                                   "properties": {"id": {"type": "string"}, "tool": {"type": "string"},
                                                                  "args": {"type": "object"}},
                                                   "required": ["tool", "args"], "additionalProperties": False}}},
                "required": ["steps"], "additionalProperties": False}},
    {"name": "submit_plan",
     "description": ("연구 계획을 제출해 감리를 받는다. 연구 저장소 리서치에서는 "
                     "**카탈로그·tools/ 확인 직후, 수집·저장을 시작하기 전에** 반드시 "
                     "호출한다 — 승인 전에는 run_command 와 write_file 이 막힌다. "
                     "반려되면 사유를 반영해 다시 제출한다."),
     "params": {"reuse": "재사용할 카탈로그 자산 (없으면 '없음'과 확인 근거)",
                "tools": "쓸 tools/ 도구 (예: dart_전수열거.py, dart_원문수집.py)",
                "collect": "신규 수집 범위와 규모 (기간·건수, 없으면 '없음')",
                "routes": "조회 경로 후보 둘 이상과 각각의 예상 원격 조회 수, 끝에 고른 경로를 '→ (ㄱ)' 꼴로. 예: '(ㄱ) 목록 2회 + 원문 3건 = 약 5회 (ㄴ) 연도별 7회 = 약 12회 → (ㄱ)' (신규 수집이 없으면 '없음')",
                "steps": "선택 경로의 실행 순서. 확정된 조회 도구와 인자를 순서대로 입력한다.",
                "outputs": "예상 산출물 파일 목록"},
     "required": ["reuse", "tools", "collect", "routes", "outputs"]},
]

OPEN_TOOLS = tuple(t["name"] for t in TOOLS_SCHEMA
                   if t["name"] not in {"read_file", "write_file", "list_dir", "run_command"})

def tools_for(role: str) -> list[dict]:
    spec = ROLES.get(str(role or "").strip())
    if spec is None:
        allowed = READ_ONLY_TOOLS
    else:
        allowed = spec["tools"]
    if allowed is None:
        return list(TOOLS_SCHEMA)
    return [t for t in TOOLS_SCHEMA if t["name"] in allowed]

def parameters(tool):
    if "schema" in tool:
        return {"required": [], **tool["schema"]}
    props = {}
    for key, description in tool["params"].items():
        p = {"type": "string", "description": description}
        if key in {"days", "limit", "offset", "width", "after_para", "delta", "display", "years"} or (
                tool.get("name") == "dart_list_disclosures" and key in ("before", "after")):
            p["type"] = "integer"
        elif key in {"strict", "apply", "consolidated", "news"}:
            p["type"] = "boolean"
        elif key == "steps" and tool["name"] == "submit_plan":
            p.update(type="array", minItems=1, maxItems=GRAPH_CAP, items={
                "type": "object", "properties": {
                    "tool": {"type": "string", "enum": sorted(GRAPH_ALLOW)},
                    "args": {"type": "object"}},
                "required": ["tool", "args"], "additionalProperties": False})
        elif key in ("changes", "anchors"):
            p.update(type="array", items={"type": "object"})
        elif key in ("groups", "rcpnos", "corp_codes", "fields", "receipts", "queries", "must", "news_queries"):
            p.update(type="array", items={"type": "string"})
        props[key] = p
    return {"type": "object", "properties": props,
            "required": tool.get("required", list(tool["params"]))}


GRAPH_ALLOW = ((READ_ONLY_TOOLS | {"extract_evidence"}) & set(OPEN_TOOLS)) - {"calculate", "read_file", "list_dir", "use_skill", "consult_expert", "run_steps"}
GRAPH_PARALLEL = {"dart_get_document", "dart_list_disclosures", "dart_get_section", "dart_search_corp", "guide_bundle", "law_search",
                                     "law_article", "law_cases", "news_search", "evidence_query",
                                     "search_guide", "search_forms", "naver_stock_info", "stock_price_series", "krx_listings",
                                     "kind_search_disclosures", "dart_get_financials", "task_state"}
GRAPH_CAP = 12
COLLECTION_TOOLS = {
    "dart_list_disclosures", "dart_get_document", "dart_get_section", "dart_get_financials",
    "dart_get_bond_issues", "dart_statements", "financial_brief", "kind_search_disclosures",
    "krx_listings", "research_ipo", "research_document_fields", "stock_price_series",
}


def step_errors(steps):
    from jsonschema import Draft202012Validator
    catalog = {t["name"]: t for t in TOOLS_SCHEMA}
    schema = parameters(catalog["submit_plan"])["properties"]["steps"]
    errors = [e.message for e in Draft202012Validator(schema).iter_errors(steps)]
    if errors:
        return errors
    for number, step in enumerate(steps, 1):
        tool = catalog[step["tool"]]
        args = step["args"]
        schema = {**parameters(tool), "additionalProperties": False}
        for error in Draft202012Validator(schema).iter_errors(args):
            errors.append(f"{number}단계 {tool['name']} — {error.message}")
        groups = tool.get("required_any")
        if groups and not any(all(args.get(k) for k in group) for group in groups):
            errors.append(f"{number}단계 {tool['name']} 필수 인자 조합 누락")
    return errors

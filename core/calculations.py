"""Run-scoped, source-bound arithmetic for research and document workflows."""
from __future__ import annotations

import csv
import hashlib
import io
import re
import threading
import zipfile
from fractions import Fraction
from collections import defaultdict
from contextlib import contextmanager
from copy import deepcopy
from datetime import date, datetime
from decimal import Decimal as D, ROUND_HALF_UP, localcontext
from pathlib import Path

from openpyxl.utils import get_column_letter

from core import execution

_METRIC = re.compile(
    r"계산(?!서)|단위.{0,15}(?:변환|변경|반영)|(?:원|만원|억원)으로 변환|산출(?!물|\s*(?:폴더|경로|디렉터리|파일명|위치))|산정|검산|합계|총계|합산|평균|중앙값|소요\s*(?:기간|일)|일수|경과일|"
    r"(?:전년|전기|전분기|지난해|작년|직전).{0,12}(?:대비|얼마나|증가|감소|늘|줄)|"
    r"퍼센트|몇\s*(?:%|프로|배|일|개월)|백분율|합쳐|합치면|더하면|나누면|차감|분기별\s*누적|"
    r"비율|비중|증감|증가율|감소율|성장률|변동률|수익률|이익률|부채율|배당률|지분율|"
    r"수수료율|주당|환산|차액|차이액|가중치|회전율|배수|분모|누계|상각액|"
    r"(?:금액|수량|잔액|총액|매출|자산|부채|자본|세액|손익|비용|수수료|단위).{0,14}(?:대사|일치|더해|나눠|구해|구하|검증)|"
    r"\b(?:EPS|BPS|ROE|ROA|CAGR|EBITDA|calculate|average|ratio|total|sum|growth)\b", re.I)
_PLAN = """계산 작업 필수 순서: 대상·정정·기간·단위·분모·결측 확정 → calculate 도구로 일괄 계산 → 결과 저장 → 서버가 원본으로 재계산해 모든 수치 대조.
암산 금지. 산출 폴더 상대경로 사용. calculate에 checks 배열을 보낸다. 예 [{"target":"결과.csv!B2","expr":["growth","원본.csv!C2","원본.csv!B2"],"digits":2}].
파일은 CSV 또는 XLSX, 머리행 다음의 모든 숫자 셀을 지정하고 계산값은 수식 없이 기록. 시트 지정은 파일.xlsx!시트!B2, DSD는 파일.dsd!코드#순번.
파일 없는 답변은 target에 답변!항목명을 쓰고 '항목명 = 숫자'를 각 줄에 표기. 파일 결과는 답변에 수치를 반복하지 말고 근거·제외 사유만 설명.
expr은 원본 셀 참조 또는 중첩 배열. sum,mean,median,count,sub(앞-뒤),mul,div,pct(분자,분모),growth(당기,전기),days(종료,시작),abs,unit(셀,원단위,목표단위) 지원. 숫자 상수 금지. digits 기본 2, 반올림.
상장 트랙별 평균 기간과 공모규모별 평균 수수료율 동시 집계는 checks 대신 listing 객체 사용. sources는 정정 포함 모든 원본 파일명 배열, target은 결과 파일명, year는 상장연도, threshold는 공모액 단위 경계(미만·이상), columns는 식별자·버전·트랙·청구일·상장일·공모액·수수료 순 실제 열 이름 배열, units는 공모액·수수료 단위 배열. 공동주관 등 추가 인수대가 열은 extra_fee_columns 배열로 지정(같은 단위, 단순 인수회사 제외). 규모별 평균 수수료 금액도 요청하면 include_fee_amount=true로 지정하여 fee_krw 행 추가. 결과 열 metric,group,n,mean,ids. 계산 불가 시 미확인으로 보고.
원본 TXT는 한 줄에 숫자 하나만 있을 때 파일.txt!L행번호로 참조하고 화폐 단위가 있으면 반드시 unit을 쓴다.
서버 검산은 답변 종료 후 자동 진행된다. 파일 결과의 답변에 중간값·다른 반올림값·예상 수치·추정 검산 결과를 적지 않는다. 원본 수치 인용은 출처와 단위를 확인한다."""
_UNITS = {"원": 1, "천원": 1000, "만원": 10000, "백만원": 10**6, "억원": 10**8, "조원": 10**12}
_ACTIVE = {}
_LOCK = threading.Lock()


def required(question):
    q = question or ""
    if re.search("정의|뜻|무엇|산식 설명|계산법|계산 방법|계산서 작성", q) and not re.search(
            r"구해|산출해|계산해|계산하|산정해|검산|집계|\.csv|\.xlsx", q, re.I):
        return False
    return bool(_METRIC.search(q))


def instruction(question):
    if not required(question):
        return ""
    plan = _PLAN
    if not re.search("상장|공모|주관사", question):
        plan = "\n".join(line for line in plan.splitlines() if not line.startswith("상장 트랙별"))
    return plan


def number(value):
    s = str(value).strip()
    if not re.fullmatch(r"[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?", s) or len(s) > 64:
        raise ValueError("빈칸·수식·숫자 형식 또는 단위 확인 필요")
    return D(s.replace(",", ""))


def rounded(value, digits):
    if type(digits) is not int or not 0 <= digits <= 12:
        raise ValueError("반올림 자릿수 확인 필요")
    return value.quantize(D(1).scaleb(-digits), rounding=ROUND_HALF_UP)


def day(value):
    if isinstance(value, datetime):
        return value.date()
    return date.fromisoformat(str(value))


def reduce_values(op, values):
    if op == "days" and len(values) == 2:
        return D((day(values[0]) - day(values[1])).days)
    if not values:
        raise ValueError("피연산자 없음")
    v = [x if isinstance(x, D) else number(x) for x in values]
    if op == "sum":
        return sum(v)
    if op == "count":
        return D(len(v))
    if op == "mean":
        return sum(v) / len(v)
    if op == "median":
        import statistics
        return statistics.median(v)
    if op == "abs" and len(v) == 1:
        return abs(v[0])
    if len(v) == 2:
        a, b = v
        if op == "sub":
            return a - b
        if op == "mul":
            return a * b
        if op in {"div", "pct", "growth"}:
            if not b or (op == "growth" and b < 0):
                raise ValueError("0 또는 음수 기준의 증감률·분모 확인 필요")
            if op == "growth":
                return (a - b) * 100 / b
            return a * (100 if op == "pct" else 1) / b
    raise ValueError("연산 또는 인자 수 확인 필요")


def read_tables(path, raw):
    if path.suffix.lower() == ".txt":
        return {"": {f"L{i}": line for i, line in enumerate(raw.decode("utf-8-sig").splitlines(), 1)}}
    if path.suffix.lower() == ".csv":
        return {"": list(csv.reader(io.StringIO(raw.decode("utf-8-sig")), strict=True))}
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if sum(i.file_size for i in z.infolist()) > 64 * 1024**2:
            raise ValueError("압축 해제 크기 초과")
    if path.suffix.lower() == ".dsd":
        from core.codec import dsd_codec
        xml = dsd_codec.extract_dsd_bytes(raw)["contents"]
        fields = dsd_codec.scan_fields(dsd_codec.decode_contents(xml)[0])
        return {"": {f"{f['code']}#{f['occ']}": f["value"] for f in fields}}
    import openpyxl
    book = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, keep_links=False)
    try:
        tables = {}
        for sheet in book:
            if (sheet.max_row or 0) * (sheet.max_column or 0) > 500000:
                raise ValueError("시트 범위 초과")
            tables[sheet.title] = list(sheet.values)
        return tables
    finally:
        book.close()


class Tables:
    def __init__(self, base, stamps):
        self.base, self.stamps = base, stamps
        self.cache = {}
        self.inputs = set()

    def load(self, name):
        if name not in self.cache:
            path = self.base / name
            if (name not in self.stamps or not path.resolve().is_relative_to(self.base)
                    or path.suffix.lower() not in {".csv", ".xlsx", ".dsd", ".txt"}
                    or not path.is_file() or path.stat().st_size > 20 * 1024**2):
                raise ValueError(f"{name} 원본 또는 산출물 경로 확인 필요")
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != self.stamps[name]:
                raise ValueError(f"{name} 변경 감지")
            self.cache[name] = read_tables(path, raw)
        return self.cache[name]

    def ref(self, address):
        from openpyxl.utils.cell import coordinate_to_tuple
        name, *sheet, cell = address.split("!")
        tables = self.load(name)
        table = tables[sheet[0]] if sheet else next(iter(tables.values()))
        if isinstance(table, dict):
            return table[cell]
        row, col = coordinate_to_tuple(cell)
        if row < 1 or col < 1 or len(sheet) > 1:
            raise ValueError("셀 주소 확인 필요")
        value = table[row-1][col-1]
        try:
            self.inputs.add(number(value))
        except ValueError:
            pass
        return value

    def evaluate(self, expr, depth=0, exact=False):
        if depth > 16:
            raise ValueError("계산식 깊이 초과")
        if isinstance(expr, str):
            return self.ref(expr)
        if not isinstance(expr, list) or len(expr) < 2:
            raise ValueError("원본 셀을 지정하세요")
        op, *args = expr
        if op == "unit":
            source, old, new = args
            raw = self.evaluate(source, depth+1, exact)
            if isinstance(source, str) and source.lower().split("!")[0].endswith(".txt"):
                match = re.fullmatch(r"[^\d+\-()]*?([+\-]?\d[\d,.]*)\s*(백만원|천원|만원|억원|조원|원)\s*", raw)
                if not match or match[2] != old:
                    raise ValueError("원문 금액 또는 단위 불일치")
                raw = match[1]
            if exact:
                return Fraction(raw if isinstance(raw, Fraction) else number(raw)) * Fraction(_UNITS[old], _UNITS[new])
            return number(raw) * _UNITS[old] / _UNITS[new]
        values = [self.evaluate(x, depth+1, exact) for x in args]
        return reconcile(op, values) if exact else reduce_values(op, values)


def reconcile(op, values):
    """Independent rational arithmetic for the saved result, without Decimal context rounding."""
    if op == "days":
        end, start = values
        return Fraction(day(end).toordinal() - day(start).toordinal())
    items = [v if isinstance(v, Fraction) else Fraction(number(v)) for v in values]
    if op == "median":
        sorted_values = sorted(items)
        return (sorted_values[(len(items)-1)//2] + sorted_values[len(items)//2])/2
    if op == "sum":
        return sum(items)
    if op == "mean":
        return sum(x / len(items) for x in items)
    if op == "count":
        return Fraction(len(items))
    if op == "abs":
        return abs(items[0])
    a, b = items
    if op == "growth" and b <= 0:
        raise ValueError("전기 분모 확인 필요")
    return {"growth": lambda: 100*(a/b - 1), "pct": lambda: 100*(a/b),
            "mul": lambda: a*b, "sub": lambda: a-b, "div": lambda: a/b}[op]()


def exact_round(value, digits):
    scaled = abs(value) * (10 ** digits)
    units, remainder = divmod(scaled.numerator, scaled.denominator)
    return D((units + (2*remainder >= scaled.denominator)) * (-1 if value < 0 else 1)).scaleb(-digits)

def listing_rows(source, spec, question, exact=False):
    """Latest filing per issuer, with independent missing-value masks."""
    year, threshold = int(spec["year"]), number(spec["threshold"])
    offer_unit, fee_unit = spec["units"]
    columns = spec["columns"]
    if len(set(columns)) != 7 or len(columns) != 7 or threshold <= 0:
        raise ValueError("열 또는 기준금액 확인 필요")
    extras = spec.get("extra_fee_columns", [])
    with_amount = spec.get("include_fee_amount", False)
    if not isinstance(extras, list) or len(set(columns + extras)) != 7 + len(extras):
        raise ValueError("추가 수수료 열 중복")
    if not isinstance(with_amount, bool) or ("fee_krw" in question and not with_amount):
        raise ValueError("수수료 금액 집계 확인 필요")
    for column in extras:
        if column in question and column not in columns:
            continue
        raise ValueError("추가 수수료 열을 요청에 명시하세요")
    years = set(re.findall(r"(?:19|20)\d{2}(?=년)", question))
    if years and years != {str(year)}:
        raise ValueError("상장 연도 불일치")
    for amount, unit in re.findall(r"([\d,]+)\s*(억원|만원|백만원|천원|조원|원)\s*(?:미만|이상)", question):
        if number(amount)*_UNITS[unit] != threshold*_UNITS[offer_unit]:
            raise ValueError("공모규모 경계 불일치")
    for column, unit in zip(columns[-2:] + extras, spec["units"] + [fee_unit] * len(extras)):
        match = re.search(r"(백만원|억원|만원|천원|조원|원)\)?$", column)
        if match and match[1] != unit:
            raise ValueError("금액 열 단위 불일치")
    if not isinstance(spec["sources"], list) or len(set(spec["sources"])) != len(spec["sources"]):
        raise ValueError("중복 입력")
    for filename in source.stamps:
        if filename in question and filename.endswith((".csv", ".xlsx")) and filename not in spec["sources"] and filename != spec["target"]:
            raise ValueError("지정 원본 또는 정정 파일 누락")
    latest = {}
    for name in spec["sources"]:
        header, *rows = next(iter(source.load(name).values()))
        if any(header.count(c) != 1 for c in columns + extras):
            raise ValueError("원본 열 중복 또는 누락")
        indexes = [header.index(c) for c in columns + extras]
        for row in rows:
            if not any(row):
                continue
            key, revision, *values = [row[i] for i in indexes]
            if not key or not str(revision).isdigit():
                raise ValueError("식별자·정정 순서 확인 필요")
            version = int(revision)
            if key in latest:
                old, previous = latest[key]
                if version == old and values != previous:
                    raise ValueError("동일 버전 원문 충돌")
                if version <= old:
                    continue
            latest[key] = version, values
    groups = defaultdict(dict)
    for key, (_, (track, start, end, amount, *fees)) in latest.items():
        if not end or day(end).year != year:
            continue
        if start:
            duration = day(end).toordinal()-day(start).toordinal() if exact else (day(end)-day(start)).days
            if not track or duration < 0:
                raise ValueError("트랙 또는 날짜 순서 확인 필요")
            groups["days", track][str(key)] = Fraction(duration) if exact else D(duration)
        if all(v not in ("", None) for v in fees) and amount not in ("", None):
            fee = sum(number(v) for v in fees)
            if fee < 0:
                raise ValueError("음수 수수료 확인 필요")
            offer = number(amount)
            if offer <= 0:
                raise ValueError("공모액 확인 필요")
            if exact:
                fee = sum(Fraction(number(v)) for v in fees)
            won = fee * _UNITS[fee_unit]
            rate = won * 100 / (Fraction(offer) * _UNITS[offer_unit] if exact else offer * _UNITS[offer_unit])
            band = "미만" if offer < threshold else "이상"
            groups["fee_pct", band][str(key)] = rate
            if with_amount:
                groups["fee_krw", band][str(key)] = won
    if not {"days", "fee_pct"}.issubset({k[0] for k in groups}):
        raise ValueError("집계 근거 부족")
    rounding = exact_round if exact else rounded
    return [[metric, label, len(group), str(rounding(sum(group.values())/len(group), 2)), "|".join(sorted(group))]
            for (metric, label), group in groups.items()]


def check_rows(tables, expected):
    if len(tables) != 1:
        raise ValueError("집계표 외 시트 검산 필요")
    header, *rows = next(iter(tables.values()))
    if list(header) != ["metric", "group", "n", "mean", "ids"]:
        raise ValueError("집계표 머리행 불일치")
    def normalize(rows):
        return sorted((metric, group, number(n), number(mean), sorted(ids.split("|")))
                      for metric, group, n, mean, ids in rows)
    if normalize(rows) != normalize(expected):
        raise ValueError("집계 대상·건수·평균 불일치")


def output_cells(output, original):
    cells = {}
    for path in output.stamps:
        suffix = Path(path).suffix.lower()
        if suffix not in {".csv", ".xlsx", ".dsd"}:
            raise ValueError(f"{path} 결과 형식은 별도 검산 필요")
        tables = output.load(path)
        for index, (sheet, rows) in enumerate(tables.items()):
            if isinstance(rows, dict):
                before = original.get(path, {})
                if path in original and set(before) != set(rows):
                    raise ValueError("DSD 원본 필드 구조 변경")
                for code, value in rows.items():
                    if before.get(code) != value and (re.search(r"\d", value) or re.search(r"\d", before.get(code, ""))):
                        cells[f"{path}!{code}"] = value
                continue
            for i, row in enumerate(rows, 1):
                for j, value in enumerate(row, 1):
                    if value is None or value == "":
                        continue
                    if str(value).startswith("="):
                        raise ValueError("엑셀 수식은 계산값으로 대조 필요")
                    if re.search(r"\d", str(value)) and (i > 1 or re.fullmatch(r"[-+.,\d]+", str(value))):
                        prefix = f"{path}!{sheet}!" if index else f"{path}!"
                        cells[prefix + get_column_letter(j) + str(i)] = value
    return cells


class Audit:
    def __init__(self, base, question, before):
        self.base, self.question = Path(base).resolve(), question
        self.before = dict(before)
        self.original = {}
        self.spec = None
        if required(question):
            for sub in ("소스", "원문"):
                for path in (self.base / sub).rglob("*"):
                    if (path.suffix.lower() in {".xlsx", ".csv", ".dsd", ".txt"} and path.is_file()
                            and path.resolve().is_relative_to(self.base)):
                        with path.open("rb") as stream:
                            self.before[path.relative_to(self.base).as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()
            for name in self.before:
                if name.lower().endswith(".dsd"):
                    try:
                        self.original[name] = Tables(self.base, self.before).load(name)[""]
                    except Exception:
                        continue

    def compute(self, spec, exact=False):
        source = Tables(self.base, self.before)
        with localcontext() as ctx:
            ctx.prec = 60
            if spec.get("listing"):
                return listing_rows(source, spec["listing"], self.question, exact)
            results = {}
            if not spec.get("checks") or len(spec["checks"]) > 5000:
                raise ValueError("계산 대상 1~5000개 필요")
            for item in spec["checks"]:
                target = item["target"]
                if target in results or "!" not in target:
                    raise ValueError("대상 주소 중복 또는 누락")
                if not isinstance(item["expr"], list):
                    raise ValueError("원본 참조와 연산을 함께 지정하세요")
                value = source.evaluate(item["expr"], exact=exact)
                rounding = exact_round if exact else rounded
                results[target] = str(rounding(value, item.get("digits", 2)))
            if exact:
                self.inputs = source.inputs
            return results

    def validate_scope(self, spec):
        if spec.get("listing"):
            if not re.search("상장|공모|주관사", self.question):
                raise ValueError("상장 통계 요청 범위 확인 필요")
            return
        def operations(expr):
            if isinstance(expr, list):
                yield expr[0]
                for child in expr[1:]:
                    yield from operations(child)
        used = {op for item in spec["checks"] for op in operations(item["expr"])}
        for pattern, allowed in (
            ("평균", {"mean", "div"}), ("중앙값", {"median"}),
            ("증감률|성장률|증가율", {"growth", "pct", "div"}),
            ("지분율|이익률|비율|수수료율|비중", {"pct", "div"}),
            ("합계|총계|합산", {"sum"}), ("주당", {"div"}),
            ("환산|단위.{0,15}변환", {"unit"}),
            ("달력일|날짜 차이|경과일", {"days"}),
        ):
            if re.search(pattern, self.question) and not used.intersection(allowed):
                raise ValueError(f"계산 항목 누락 또는 연산 확인 필요 ({pattern})")

    def calculate(self, spec):
        self.spec = None
        if bool(spec.get("listing")) == bool(spec.get("checks")):
            raise ValueError("listing 또는 checks 한 종류를 사용하세요")
        values = self.compute(spec)
        self.validate_scope(spec)
        self.spec = deepcopy(spec)
        execution.record("계산 근거 " + str(spec)[:3000], "gate")
        return {"ok": True, "values": values, "note": "이번 호출이 전체 검산 명세입니다. 모든 대상을 한 번에 지정하세요."}

    def verify(self, summary, files):
        if not self.spec:
            return ["calculate 실행 근거 없음. 원본과 계산 결과 검산 필요"]
        try:
            expected = self.compute(self.spec, exact=True)
            output = Tables(self.base, {f["path"]: f["sha256"] for f in files})
            if self.spec.get("listing"):
                name = self.spec["listing"]["target"]
                if set(output.stamps) != {name}:
                    raise ValueError("집계 산출물 범위 불일치")
                check_rows(output.load(name), expected)
                numbers = {number(r[i]) for r in expected for i in (2, 3)}
            else:
                cells = output_cells(output, self.original)
                numbers = set()
                for address, value in expected.items():
                    if address.startswith("답변!"):
                        label = re.escape(address.split("!", 1)[1])
                        matches = re.findall(rf"(?m)^{label}\s*=\s*([-+\d,.]+)\s*%?\s*$", summary)
                        if len(matches) != 1:
                            raise ValueError(f"{address} 답변 근거 누락")
                        actual = matches[0]
                    else:
                        parts = address.split("!")
                        if len(parts) == 3 and parts[1] == next(iter(output.load(parts[0]))):
                            address = parts[0] + "!" + parts[-1]
                        actual = cells.pop(address)
                    if number(actual) != number(value):
                        raise ValueError(f"{address} 재계산 불일치")
                    numbers.add(number(value))
                if output.stamps and not any(not key.startswith("답변!") for key in expected):
                    raise ValueError("파일 결과에 대한 계산 근거 누락")
                if cells:
                    raise ValueError(f"{next(iter(cells))} 등 검산 누락")
            summary = re.sub(r"(?<!\d)(?:19|20)\d{2}[-./]\d{1,2}[-./]\d{1,2}(?!\d)", " ", summary)
            calendar_day = r"(?:0?[1-9]|[12]\d|3[01])일"
            summary = re.sub(r"(?<!\d)(?:0?[1-9]|1[0-2])월\s*" + calendar_day
                             + r"(?:\s*[~∼–-]\s*" + calendar_day + r")?", " ", summary)
            claims = r"(?<![\w.])[-+]?\d[\d,]*\.\d+|(?<![\w.])[-+]?\d[\d,]*(?=\s*(?:%|일\b|원\b|주\b|배\b))"
            for match in re.finditer(claims, summary):
                value = number(match[0])
                if value in numbers:
                    continue
                context = summary[max(0,match.start()-24):match.start()]
                listing = self.spec.get("listing")
                if listing and summary[match.end():].lstrip().startswith("원"):
                    boundary = number(listing["threshold"]) * _UNITS[listing["units"][0]]
                    nearby = summary[max(0, match.start()-22):match.end()+14]
                    if value == boundary and re.search(
                            r"미만|이상|경계|기준|구분|\b(?:above|below|threshold|cutoff|boundary)\b", nearby, re.I):
                        continue
                if (re.search(r"(?:원본|분모|발행주식|보유주식|분자)[^.\n]{0,18}$", context)
                        and value in getattr(self, "inputs", set())):
                    continue
                raise ValueError(f"답변 수치 {match[0]}와 검산 결과 대조 필요")
            execution.record(f"원본 재계산 및 결과 대조 통과 ({len(expected)}개)", "gate")
            return []
        except Exception as exc:
            return [f"수치 검산 실패 — {str(exc)[:140]}"]


@contextmanager
def session(tid, base, question, before):
    audit = Audit(base, question, before)
    with _LOCK:
        if tid in _ACTIVE:
            raise ValueError("동일 작업의 계산 세션 진행 중")
        _ACTIVE[tid] = audit
    try:
        yield audit
    finally:
        with _LOCK:
            _ACTIVE.pop(tid, None)


def calculate(tid, args):
    with _LOCK:
        audit = _ACTIVE.get(tid)
    if not audit:
        raise ValueError("활성 작업에서만 계산 가능")
    return audit.calculate(args)

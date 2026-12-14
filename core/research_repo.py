from __future__ import annotations

import re
import subprocess
import time
from pathlib import Path

from core.agent_policy import BASE_POLICY, RESEARCH_POLICY
import hashlib as _hashlib

GUIDE_STAMP = "지침판 " + _hashlib.sha256((BASE_POLICY + RESEARCH_POLICY).encode("utf-8")).hexdigest()[:10]
GUIDE = "# 작업지침 — 연구 저장소 규약\n<!-- " + GUIDE_STAMP + " -->\n" + BASE_POLICY + RESEARCH_POLICY

SEED_MARK = "# 씨앗판 v10"

SEED_TOOL = r'''#!/usr/bin/env python3
# 씨앗판 v10
"""DART 공시 전수 열거 — 기간을 하루 단위로 쪼개 목록 API 를 동시에 긁는다.

**왜 하루 단위인가**: list.json 한 페이지 응답 시간이 조회 기간 폭에
비례한다 — 1일 0.1초 · 7일 0.28초 · 30일 0.8초 · 90일 1.6초. 예전 90일 창은 315회를
차례로 불러 11분 넘게 걸렸다. 하루 창은 호출 수가 조금 늘지만 건당 0.1초라 동시에
돌리면 수십 초면 끝난다. 속도는 호스트 공유 카운터(분당 999건·초당 40건)가 지킨다.

지난 날짜의 목록은 연구 저장소 data/목록캐시 에 남겨 다음 조사가 다시 부르지 않는다
(최근 3일은 늦게 올라오는 공시가 있어 남기지 않는다).

사용:  <KINDART_PYTHON> tools/dart_전수열거.py --bgn 20250101 --end 20260827 \\
         --pblntf-ty I --out 열거.csv
키:    환경변수 OPENDART_API_KEY (KINDart 가 넣어 준다. 없으면 --key)
"""
import argparse
import concurrent.futures as cf
import csv
import json
import os
import sys
import threading
import time
import urllib.parse
from datetime import date, timedelta


from _kindart_dart.client import request_url, keys, DartError
from _kindart_dart.hold import check as _hold_check, OpenDartHeld

COLS = ["rcept_dt", "corp_name", "corp_code", "stock_code", "corp_cls",
        "report_nm", "rcept_no", "rm", "flr_nm"]
CALLS = [0]
LOCK = threading.Lock()
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "목록캐시")


def days(bgn: str, end: str):
    b = date(int(bgn[:4]), int(bgn[4:6]), int(bgn[6:8]))
    e = date(int(end[:4]), int(end[4:6]), int(end[6:8]))
    while b <= e:
        yield b
        b += timedelta(days=1)


def fetch(params: dict) -> dict:
    with LOCK:
        CALLS[0] += 1
    url = "https://opendart.fss.or.kr/api/list.json?" + urllib.parse.urlencode(params)
    for attempt in range(3):
        try:
            return request_url(url)
        except OpenDartHeld:
            raise
        except DartError as e:
            # 연결 실패만 잠깐 쉬고 다시 — 강제 종료(차단)는 공통 클라이언트가 정지 표시로 막는다
            if e.status != "transport" or attempt == 2:
                raise
            time.sleep(2 + attempt * 3)
            _hold_check()


def one_day(d: date, base: dict, key: str, use_cache: bool) -> list:
    tag = base.get("pblntf_detail_ty") or base.get("pblntf_ty") or "전체"
    path = os.path.join(CACHE, tag, d.strftime("%Y%m%d") + ".json")
    if use_cache and os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    rows, page, total = [], 1, 1
    while page <= total:
        q = dict(base, crtfc_key=key, bgn_de=d.strftime("%Y%m%d"), end_de=d.strftime("%Y%m%d"),
                 page_no=str(page), page_count="100")
        r = fetch(q)
        st = r.get("status")
        if st == "013":
            break
        if st != "000":
            raise RuntimeError(f"API 오류 {st}: {r.get('message')} ({d})")
        total = int(r.get("total_page") or 1)
        rows.extend([it.get(c, "") for c in COLS] for it in r.get("list") or [])
        page += 1
    if use_cache and d < date.today() - timedelta(days=3):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False)
        os.replace(tmp, path)
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bgn", required=True, help="시작일 YYYYMMDD")
    ap.add_argument("--end", required=True, help="종료일 YYYYMMDD")
    ap.add_argument("--pblntf-ty", default="", help="공시유형 A~J (예: 주요사항보고 B)")
    ap.add_argument("--detail-ty", default="",
                    help="상세유형 (예: C001 증권신고(지분증권)). 주면 --pblntf-ty 는 무시된다"
                         " — OpenDART 가 둘을 함께 받으면 상세유형을 버린다")
    ap.add_argument("--out", default="열거.csv")
    ap.add_argument("--workers", type=int, default=12,
                    help="동시 수(기본 12, 상한 24). 속도는 공유 카운터가 조절한다")
    ap.add_argument("--no-cache", action="store_true", help="저장된 날짜 목록을 쓰지 않고 다시 받는다")
    ap.add_argument("--key", default="")
    a = ap.parse_args()
    key = ",".join(keys(a.key or None))
    if not key:
        sys.stderr.write("OPENDART_API_KEY 가 없습니다\n")
        sys.exit(1)
    _hold_check()
    # **함정**: pblntf_ty 와 pblntf_detail_ty 를 함께 주면 상세유형이
    # 조용히 무시된다(C+C001 = C 전체 7,061건, C001 단독 = 299건). 상세유형이
    # 있으면 그것만 보낸다 — 범위가 스무 배 어긋나는 것을 막는다.
    base = {}
    if a.detail_ty:
        base["pblntf_detail_ty"] = a.detail_ty
    elif a.pblntf_ty:
        base["pblntf_ty"] = a.pblntf_ty
    targets = list(days(a.bgn, a.end))
    started = time.time()
    results = {}
    with cf.ThreadPoolExecutor(max_workers=max(1, min(a.workers, 24))) as ex:
        futs = {ex.submit(one_day, d, base, key, not a.no_cache): d for d in targets}
        last = 0.0
        for n, fut in enumerate(cf.as_completed(futs), 1):
            results[futs[fut]] = fut.result()      # 하루라도 실패하면 멈춘다 — 빠진 목록은 전수가 아니다
            if time.time() - last > 10 or n == len(targets):
                last = time.time()
                rows_n = sum(len(v) for v in results.values())
                print(f"{n}/{len(targets)}일 · 누적 {rows_n:,}건 · API {CALLS[0]:,}회 · "
                      f"{time.time() - started:.0f}초", flush=True)
    rows = [r for d in sorted(results) for r in results[d]]
    seen, out = set(), []
    for r in rows:
        if r[6] not in seen:
            seen.add(r[6])
            out.append(r)
    with open(a.out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(COLS)
        w.writerows(out)
    print(f"저장: {a.out} · {len(out):,}건 · API {CALLS[0]:,}회 · {time.time() - started:.0f}초")


if __name__ == "__main__":
    main()
'''


SEED_TOOL2 = r'''#!/usr/bin/env python3
# 씨앗판 v10
"""DART 공시 원문 병렬 수집 — 접수번호 목록의 원문(zip→xml)을 동시에 받는다.

받은 원문은 연구 저장소 공용 폴더(data/원문)에 한 벌만 두고 --out 폴더에는 그 파일을
잇는다(같은 디스크면 하드 링크, 아니면 복사). 다음 조사가 같은 공시를 다시 받지 않는다.

**함정**: 사업보고서 원문 zip 에는 본문과 첨부(감사보고서 등)가 함께
들어 있다. 첫 파일을 쓰면 421건이 본문 대신 감사보고서로 저장됐다. 접수번호와 같은
이름을 먼저, 없으면 가장 큰 XML 을 고른다.

건별 실패(014 파일 없음·일시 끊김)는 건너뛰고 기록한다 — 한 건 때문에 만 건 수집이
죽지 않는다. 연결 강제 종료(차단)면 정지 표시가 서고 남은 건은 받지 않는다.

사용:  <KINDART_PYTHON> tools/dart_원문수집.py --csv 열거.csv --out 원문
       (--csv 에 rcept_no 열이 있어야 한다. --col 로 열 이름 지정 가능)
결과:  <out>/<rcept_no>.xml, 실패 목록은 <out>/_수집로그.csv
       종료 코드 0 = 전부 받음(파일 없음 014 포함) · 2 = 일부 실패(다시 실행하면 이어 받음)
       · 3 = 차단으로 정지(1시간 뒤 다시)
키:    환경변수 OPENDART_API_KEY (없으면 --key)
"""
import argparse
import concurrent.futures as cf
import csv
import io
import os
import shutil
import sys
import threading
import time
import zipfile


from _kindart_dart.client import request_url, keys, DartError
from _kindart_dart.hold import check as _hold_check, OpenDartHeld

SHARED = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "원문"))
STOP = threading.Event()
LOCK = threading.Lock()
COUNT = {"받음": 0, "캐시": 0, "없음": 0, "실패": 0, "중단": 0}


def pick(zf: zipfile.ZipFile, rcp: str) -> str:
    names = [i.filename for i in zf.infolist() if not i.is_dir()]
    xmls = [n for n in names if n.lower().endswith(".xml")] or names
    same = [n for n in xmls if os.path.splitext(os.path.basename(n))[0] == rcp]
    return same[0] if same else max(xmls, key=lambda n: zf.getinfo(n).file_size)


def place(src: str, dst: str) -> None:
    if os.path.abspath(src) == os.path.abspath(dst) or os.path.exists(dst):
        return
    try:
        os.link(src, dst)
    except OSError:
        shutil.copyfile(src, dst)


def fetch_one(rcp: str, key: str, out: str):
    dst = os.path.join(out, rcp + ".xml")
    if os.path.isfile(dst) and os.path.getsize(dst) > 0:
        return "캐시", ""
    shared = os.path.join(SHARED, rcp + ".xml")
    if os.path.isfile(shared) and os.path.getsize(shared) > 0:
        place(shared, dst)
        return "캐시", ""
    if STOP.is_set():
        return "중단", ""
    url = f"https://opendart.fss.or.kr/api/document.xml?crtfc_key={key}&rcept_no={rcp}"
    for attempt in range(3):
        try:
            _hold_check()
            raw = request_url(url)
            break
        except OpenDartHeld as e:
            STOP.set()
            return "중단", str(e)[:120]
        except DartError as e:
            if e.status == "014":
                return "없음", "014 파일 없음(첨부정정 등은 원본 접수번호로)"
            if e.status != "transport" or attempt == 2:
                return "실패", str(e)[:120]
            time.sleep(2 + attempt * 3)
    if not zipfile.is_zipfile(io.BytesIO(raw)):
        import xml.etree.ElementTree as ET
        try:
            status = ET.fromstring(raw).findtext("status")
        except ET.ParseError:
            status = "invalid"
        if status == "013":
            return "없음", "013 DART 원문 없음. 거래소 공시이면 KIND에서 원문 확인"
        return "실패", f"DART 원문 응답 형식 오류(status={status})"
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        name = pick(zf, rcp)
        data = zf.read(name)
    tmp = shared + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, shared)
    place(shared, dst)
    return "받음", ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", required=True, help="rcept_no 열이 있는 CSV")
    ap.add_argument("--col", default="rcept_no")
    ap.add_argument("--out", default="원문")
    ap.add_argument("--workers", type=int, default=16,
                    help="동시 수(기본 16, 상한 24). 속도는 공유 카운터(75초 999건·초당 13건 균등 전송)가 조절한다")
    ap.add_argument("--key", default="")
    a = ap.parse_args()
    key = ",".join(keys(a.key or None))
    if not key:
        sys.stderr.write("OPENDART_API_KEY 가 없습니다\n")
        sys.exit(1)
    _hold_check()
    os.makedirs(a.out, exist_ok=True)
    os.makedirs(SHARED, exist_ok=True)
    with open(a.csv, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    krx_only = {str(r.get(a.col) or "").strip() for r in rows
                if str(r.get("document_source") or "").strip().lower() in ("kind", "krx", "거래소")}
    rcps = list(dict.fromkeys(str(r.get(a.col) or "").strip() for r in rows))
    for k in COUNT:
        COUNT[k] = 0
    STOP.clear()
    rcps = [r for r in rcps if r]
    failed = []
    started, last = time.time(), 0.0

    def run(r):
        if r in krx_only:
            return r, ("없음", "거래소 원문 대상(document_source=KIND/KRX). KIND에서 원문 확인")
        return r, fetch_one(r, key, a.out)

    with cf.ThreadPoolExecutor(max_workers=max(1, min(a.workers, 24))) as ex:
        for i, (rcp, (res, memo)) in enumerate(ex.map(run, rcps), 1):
            with LOCK:
                COUNT[res] += 1
            if res in ("없음", "실패", "중단"):
                failed.append((rcp, res, memo))
            now = time.time()
            if now - last > 15 or i == len(rcps):
                last = now
                got = COUNT["받음"]
                rate = got / max(1e-6, now - started) * 60
                left = len(rcps) - i
                eta = f" · 남은 약 {left / max(rate, 1):.0f}분" if left and got else ""
                print(f"{i:,}/{len(rcps):,} · 받음 {got:,} · 캐시 {COUNT['캐시']:,} · 없음 {COUNT['없음']}"
                      f" · 실패 {COUNT['실패']} · 분당 {rate:.0f}건{eta}", flush=True)
    log = os.path.join(a.out, "_수집로그.csv")
    with open(log, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["rcept_no", "결과", "메모"])
        w.writerows(failed)
    print(f"완료: {len(rcps):,}건 · 받음 {COUNT['받음']:,} · 캐시 {COUNT['캐시']:,} · 없음 {COUNT['없음']}"
          f" · 실패 {COUNT['실패']} · 중단 {COUNT['중단']} · {time.time() - started:.0f}초 · 폴더 {a.out}"
          + (f" · 실패 목록 {log}" if failed else ""))
    if COUNT["중단"]:
        import json
        from _kindart_dart.hold import path as hold_path
        try:
            diagnostics = json.loads(hold_path().read_text(encoding="utf-8"))
            print("OpenDART 정지 진단: " + json.dumps(diagnostics, ensure_ascii=False), flush=True)
        except (OSError, ValueError):
            pass
        sys.exit(3)
    if COUNT["실패"]:
        sys.exit(2)


if __name__ == "__main__":
    main()
'''


def repo_root() -> Path:
    from core.runtime import home
    return home() / "research-repo"


SEED_TOOL3 = r'''#!/usr/bin/env python3
# 씨앗판 v10
"""OpenDART 지분공시 정형 전수 — 5%(majorstock)·임원(elestock)을 회사별로 긁는다.

원문을 뒤지기 전에 이것부터: 5% 보고는 보고사유(report_resn), 임원 보고는
증감 수량이 정형 필드로 와서 '증여취소' 같은 사유나 (+/-) 반전쌍을 원문
없이 거를 수 있다. 제공 범위는 대략 최근 2년 — 그 밖은 전수열거+원문수집.

사용:  <KINDART_PYTHON> tools/dart_지분보고.py --api majorstock --out 5pct.csv
       <KINDART_PYTHON> tools/dart_지분보고.py --api elestock --out 임원보고.csv
대상:  기본 전 상장사(카탈로그 corp_codes 중 종목코드 있는 회사). --corps CSV(corp_code 열)로 축소.
       호출 수 = 회사 수(전 상장사 약 4,000회) — 한도를 계획에 반영하라.
       속도는 호스트 공유 분당 카운터(999건/분)가 조절한다. 연결이 끊기면(차단) 멈추고
       정지 표시를 남긴다 — 재시도하지 말고 1시간 뒤.
키:    환경변수 OPENDART_API_KEY (없으면 --key)
"""
import argparse
import concurrent.futures as cf
import csv
import gzip
import json
import os
import sqlite3
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from _kindart_dart.client import request_url, keys
from _kindart_dart.hold import check as _hold_check


CALLS = [0]

def corps_from_catalog():
    home = os.environ.get("KINDART_HOME") or os.path.join(os.path.expanduser("~"), ".kindart")
    p = os.path.join(home, "catalog", "corp_codes.json.gz")
    if not os.path.isfile(p):
        return []
    with gzip.open(p, "rt", encoding="utf-8") as f:
        # 5%·임원 보고는 상장사에만 있다 — 종목코드 없는 11만 곳을 돌면 호출만 태운다
        return [r["c"] for r in (json.load(f).get("rows") or [])
                if r.get("c") and str(r.get("s") or "").strip()]


def fetch(api, key, corp):
    CALLS[0] += 1
    url = ("https://opendart.fss.or.kr/api/" + api + ".json?"
           + urllib.parse.urlencode({"crtfc_key": key, "corp_code": corp}))
    d = request_url(url)
    st = d.get("status")
    if st == "000":
        return d.get("list") or []
    if st in ("013", "014"):
        return []
    raise RuntimeError("API 오류 " + str(st) + ": " + str(d.get("message")))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="majorstock", choices=["majorstock", "elestock"])
    ap.add_argument("--out", default="지분보고.csv")
    ap.add_argument("--corps", default="", help="corp_code 열이 있는 CSV (생략 시 전 상장사)")
    ap.add_argument("--workers", type=int, default=12,
                    help="동시 수(기본 12, 상한 24). 속도는 공유 카운터(75초 999건·초당 13건 균등 전송)가 조절한다")
    ap.add_argument("--key", default="")
    a = ap.parse_args()
    key = ",".join(keys(a.key or None))
    if not key:
        print("OPENDART_API_KEY 가 없습니다", file=sys.stderr)
        sys.exit(1)
    _hold_check()
    if a.corps:
        rows = list(csv.DictReader(open(a.corps, encoding="utf-8-sig")))
        corps = [c for c in (str(r.get("corp_code") or "").strip() for r in rows) if c]
    else:
        corps = corps_from_catalog()
    if not corps:
        print("대상 회사가 없습니다 - corp_codes 카탈로그나 --corps 확인", file=sys.stderr)
        sys.exit(1)
    out_rows, errs = [], [0]

    def one(c):
        try:
            return [dict(r, corp_code_req=c) for r in fetch(a.api, key, c)]
        except Exception as e:
            errs[0] += 1
            if errs[0] <= 5:
                print(str(c) + ": " + str(e), file=sys.stderr)
            return []

    with cf.ThreadPoolExecutor(max_workers=max(1, min(a.workers, 24))) as ex:
        for i, part in enumerate(ex.map(one, corps), 1):
            out_rows.extend(part)
            if i % 200 == 0:
                print(str(i) + "/" + str(len(corps)) + " 회사 · 누적 "
                      + format(len(out_rows), ",") + "행", flush=True)
    if errs[0]:
        sys.exit("일부 회사 조회 실패. 기존 결과 파일은 보존했습니다.")
    cols = []
    for r in out_rows:
        for k in r:
            if k not in cols:
                cols.append(k)
    with open(a.out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in out_rows:
            w.writerow([r.get(c, "") for c in cols])
    print("저장: " + a.out + " · " + format(len(out_rows), ",") + "행 · 회사 "
          + format(len(corps), ",") + "곳 · API " + format(CALLS[0], ",")
          + "회 · 오류 " + str(errs[0]) + "곳")


if __name__ == "__main__":
    main()
'''


def _git(*args, cwd: Path) -> bool:
    try:
        r = subprocess.run(["git", *args], cwd=cwd, capture_output=True,
                           text=True, encoding="utf-8", errors="replace",
                           timeout=30)
        return r.returncode == 0
    except Exception:
        return False


def ensure_repo() -> Path:
    r = repo_root()
    for d in ("analysis", "reports", "tools", "data"):
        (r / d).mkdir(parents=True, exist_ok=True)
    g = r / "작업지침.md"
    cur = g.read_text(encoding="utf-8", errors="replace") if g.is_file() else ""
    if GUIDE_STAMP not in cur:
        extra = ""
        i = cur.find("## 사용자 추가 지침")
        if i >= 0:
            extra = "\n" + cur[i:]
        from core import fsatomic
        if cur:
            fsatomic.write_text(r / ".guide-history" / (time.strftime("%Y%m%dT%H%M%S") + ".md"), cur)
        from core.knowledge_history import record
        record("research","기본")
        fsatomic.write_text(g, GUIDE + extra)
        record("research","기본","기본 정책 버전 갱신","시스템")
    from core.dart.bundle import export_client
    export_client(r / "tools" / "_kindart_dart")
    for fname, body3 in (("dart_전수열거.py", SEED_TOOL),
                         ("dart_원문수집.py", SEED_TOOL2),
                         ("dart_지분보고.py", SEED_TOOL3)):
        t = r / "tools" / fname
        try:
            if t.is_file() and SEED_MARK in t.read_text(encoding="utf-8",
                                                        errors="replace"):
                continue
        except Exception:
            pass
        from core import fsatomic
        if t.is_file():
            fsatomic.write_text(r / ".tool-history" / (fname + "." + time.strftime("%Y%m%dT%H%M%S")),
                                t.read_text(encoding="utf-8"))
        fsatomic.write_text(t, body3)
    gi = r / ".gitignore"
    if not gi.is_file():
        gi.write_text("data/research.db\n.cache/\n원문/\n", encoding="utf-8")
    if not (r / ".git").is_dir():
        if _git("init", "-q", cwd=r):
            _git("add", "-A", cwd=r)
            _git("-c", "user.email=kindart@local", "-c", "user.name=kindart",
                 "commit", "-q", "-m", "연구 저장소 시작", cwd=r)
    refresh_catalog()
    return r


def next_analysis_dir(title: str) -> Path:
    base = repo_root() / "analysis"
    base.mkdir(parents=True, exist_ok=True)
    mx = 0
    for d in base.iterdir():
        m = re.match(r"^(\d+)_", d.name)
        if m:
            mx = max(mx, int(m.group(1)))
    slug = re.sub(r"[^0-9A-Za-z가-힣]+", "-", (title or "조사")).strip("-")[:40] or "조사"
    p = base / f"{mx + 1:02d}_{slug}"
    n = 1
    while True:
        try:
            p.mkdir()
            return p
        except FileExistsError:
            p = base / f"{mx + 1:02d}_{slug}_{n}"
            n += 1


def refresh_catalog() -> None:
    from core import research_store
    lines = ["# 데이터 카탈로그 (자동 갱신 — 손으로 고치지 마라)", ""]
    cat = research_store.catalog_text(limit=100)
    lines.append(cat or "(아직 등재된 조사 데이터가 없다)")
    try:
        from core.agent_canon import canon_note, repo_note
        note = canon_note()
        if note:
            lines += ["", note]
        held = repo_note()
        if held:
            lines += ["", held]
    except Exception:
        pass
    try:
        (repo_root() / "데이터카탈로그.md").write_text("\n".join(lines) + "\n",
                                                  encoding="utf-8")
    except OSError:
        pass


def commit_research(title: str, base: Path) -> None:
    r = repo_root()
    if not (r / ".git").is_dir():
        return
    relative = Path(base).resolve().relative_to(r.resolve()).as_posix()
    if not relative.startswith("analysis/"):
        raise ValueError("조사 폴더만 기록할 수 있습니다")
    _git("add", "-A", "--", relative, cwd=r)
    _git("-c", "user.email=kindart@local", "-c", "user.name=kindart",
         "commit", "--only", "-q", "-m", f"조사: {title[:60]}", "--", relative, cwd=r)


def is_repo_work(base: Path) -> bool:
    try:
        return Path(base).resolve().is_relative_to(repo_root().resolve())
    except Exception:
        return False

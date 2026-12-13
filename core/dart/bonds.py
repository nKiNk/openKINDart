from datetime import date
import json
from pathlib import Path
import re
import time

from core import evidence as ev
from core.fsatomic import write_text

VERSION = 'convertible-issues-1'
UNITS = {'bd_fta': '원', 'cv_prc': '원', 'act_mktprcfl_cvprc_lwtrsprc': '원',
         'bd_intr_ex': '%', 'bd_intr_sf': '%', 'cv_rt': '%', 'cvisstk_cnt': '주', 'cvisstk_tisstk_vs': '%'}


def collect(workspace, corp_code, bgn, end, *, env=None, refresh=False, fetch=None, task_id=""):
    if not isinstance(corp_code, str) or not re.fullmatch(r'\d{8}', corp_code):
        raise ValueError('DART 고유번호 8자리가 필요합니다')
    if any(not isinstance(d, str) or not re.fullmatch(r'\d{8}', d) for d in (bgn, end)):
        raise ValueError('기간은 YYYYMMDD입니다')
    start_date, end_date = date.fromisoformat(bgn), date.fromisoformat(end)
    if not date(2015, 1, 1) <= start_date <= end_date <= date.today():
        raise ValueError('2015년 이후부터 오늘까지의 유효한 기간이 필요합니다')
    from core.dart.client import request
    params = {'corp_code': corp_code, 'bgn_de': bgn, 'end_de': end}
    key = 'cvbdIsDecsn:' + ev.canonical(params)
    base = Path(workspace) / 'bond-issues' / ev.digest(VERSION + ev.canonical(params))[:20]
    if not base.resolve().is_relative_to(Path(workspace).resolve()):
        raise ValueError('결과 경로가 작업 폴더 밖입니다')
    started = time.perf_counter()
    cache_key = ev.task_request_key(workspace, task_id, VERSION, key)
    cached = ev.cached_request(cache_key) if cache_key and not refresh else None
    if cached:
        body, sid = cached['body'], cached['id']
    else:
        body = fetch(params) if fetch else request('cvbdIsDecsn.json', params, env=env)
        if not isinstance(body, dict) or body.get('status') not in {'000', '013'}:
            raise ValueError('OpenDART 전환사채 발행결정 응답 실패')
        if body['status'] == '000':
            if not isinstance(body.get('list'), list) or not body['list']:
                raise ValueError('정상 응답의 발행결정 자료가 비었습니다')
            for row in body['list']:
                if not isinstance(row, dict) or row.get('corp_code') != corp_code or not re.fullmatch(r'\d{14}', str(row.get('rcept_no', ''))):
                    raise ValueError('응답 기업 또는 접수번호 불일치')
        sid = ev.put_source(key, body)
        if cache_key:
            ev.cache_request(cache_key, sid, time.time() + 86400)
    raw = base / (sid[:12] + '.json')
    if not raw.exists():
        write_text(raw, json.dumps(body, ensure_ascii=False, sort_keys=True, indent=2))
    rows = []
    for i, item in enumerate(body.get('list', [])):
        facts = [{'issuer': corp_code, 'receipt': item['rcept_no'], 'field': field,
                  'value': value, 'unit': UNITS.get(field, ''), 'period': bgn + '~' + end,
                  'locator': f'/list/{i}/{field}', 'status': 'api_value'}
                 for field, value in item.items() if value not in (None, '', '-')]
        ids = ev.put_facts(sid, VERSION, facts)
        rows.append({'data': item, 'source_id': sid, 'locator': f'/list/{i}', 'evidence_ids': ids})
    write_text(base / 'evidence.json', json.dumps(rows, ensure_ascii=False, indent=2))
    preview_fields = ('rcept_no', 'bd_tm', 'bd_fta', 'bd_intr_ex', 'bd_intr_sf', 'bd_mtd',
                      'cv_prc', 'cvrqpd_bgd', 'cvrqpd_edd', 'pymd', 'act_mktprcfl_cvprc_lwtrsprc')
    result = {'ok': True, 'status': body['status'], 'params': params, 'cache_hit': bool(cached),
              'seconds': time.perf_counter() - started, 'source_id': sid,
              'raw': raw.relative_to(workspace).as_posix(), 'directory': base.relative_to(workspace).as_posix(),
              'issues': [{k: r['data'].get(k, '') for k in preview_fields} for r in rows],
              'limitations': ['발행결정 정형정보이며 실제 발행·전환·상환·전환가액 조정 이력을 대신하지 않습니다.',
                              '조회 기간은 최초접수일 기준입니다. 현재 관측값이며 과거 시점 스냅샷이 아닙니다.',
                              '누락된 회차·풋/콜 일정·변경 조건은 공시목록 및 원문으로 확인하세요. 자료 없음은 잔액 0이 아닙니다.']}
    write_text(base / 'state.json', json.dumps(result, ensure_ascii=False, indent=2))
    return result

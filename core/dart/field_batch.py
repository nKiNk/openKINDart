import csv
from datetime import datetime
import html
import io
import json
from pathlib import Path
import re
import uuid

from core.dart import document
from core.fsatomic import write_text
import hashlib


def extract(xml, fields):
    result = {field: [] for field in fields}
    for match in re.finditer(r'<EXTRACTION\b([^>]*?)(?:/\s*>|>(.*?)</EXTRACTION\s*>)', xml, re.S | re.I):
        code = re.search(r'\bACODE\s*=\s*([\'"])(.*?)\1', match[1], re.S | re.I)
        if code and code[2] in result:
            value = html.unescape(re.sub(r'<[^>]*>', '', match[2] or '')).strip()
            result[code[2]].append({'value': value, 'quote': match[0], 'xml_offset': match.start()})
    return [{'field': field, 'status': 'missing' if not values else 'multiple' if len(values)>1 else 'empty' if not values[0]['value'] else 'present',
             'matches': values} for field, values in result.items()]


def default_fetch(api, params):
    from core.dart.client import request
    params = dict(params)
    key = params.pop('crtfc_key', None)
    return request(api + '.json', params, api_keys=key)


def run(workspace, args, env=None, cancelled=lambda: False):
    from core.dart.tools import _get_api_key
    from core import execution
    if not isinstance(args, dict) or set(args) - {'corp_code','bgn','end','detail_ty','fields','limit'}:
        raise ValueError('지원하지 않는 수집 인자입니다')
    if not re.fullmatch(r'\d{8}', str(args.get('corp_code', ''))):
        raise ValueError('확정한 8자리 기업코드가 필요합니다')
    bgn, end = (str(args.get(k, '')) for k in ('bgn', 'end'))
    if not all(re.fullmatch(r'\d{8}', v) for v in (bgn,end)):
        raise ValueError('날짜는 YYYYMMDD입니다')
    dates = [datetime.strptime(v, '%Y%m%d').date() for v in (bgn,end)]
    if dates[0] > dates[1]:
        raise ValueError('조회 시작일이 종료일보다 늦습니다')
    detail = str(args.get('detail_ty', ''))
    if not re.fullmatch(r'[A-Z]\d{3}', detail):
        raise ValueError('확정한 공시 상세유형 코드가 필요합니다')
    fields = args.get('fields')
    if not isinstance(fields,list) or not 1 <= len(fields) <= 20 or any(not isinstance(f,str) or not re.fullmatch(r'[A-Z0-9_]{1,64}', f) for f in fields):
        raise ValueError('fields는 원문에서 확인한 ACODE 1~20개입니다')
    fields = list(dict.fromkeys(fields))
    limit = int(args.get('limit', 50))
    if not 1 <= limit <= 200:
        raise ValueError('limit은 1~200입니다')
    folder = Path('수집결과') / uuid.uuid4().hex
    root = Path(workspace)
    key = _get_api_key(env)
    if not key:
        raise ValueError('OpenDART API 키가 없습니다')
    hits, seen, total = [], set(), None
    page = 1
    while True:
        if cancelled():
            break
        body = default_fetch('list', {'crtfc_key': key, 'corp_code':args['corp_code'],
                'pblntf_detail_ty':detail, 'bgn_de':bgn, 'end_de':end, 'page_no':page,'page_count':100})
        write_text(root/folder/('list-'+str(page)+'.json'),json.dumps(body,ensure_ascii=False))
        if body.get('status') == '013' and page == 1:
            total = 0
            break
        if body.get('status') != '000':
            raise RuntimeError('목록 조회 미완료: '+str(body.get('status')))
        if not body.get('list') or int(body.get('total_page',0)) < 1:
            raise RuntimeError('정상 목록 응답에 행 또는 페이지 정보가 없습니다')
        count = int(body['total_count'])
        if total is not None and total != count:
            raise RuntimeError('조회 중 전체 건수가 바뀌었습니다. 저장된 목록을 보존했습니다')
        total = count
        for hit in body.get('list',[]):
            receipt = str(hit.get('rcept_no',''))
            if not re.fullmatch(r'\d{14}',receipt) or receipt in seen:
                raise ValueError('목록 접수번호가 없거나 중복되었습니다')
            seen.add(receipt); hits.append(hit)
        if len(hits) >= limit or page >= int(body['total_page']):
            break
        page += 1
    if not cancelled() and total is not None and len(hits) < min(total,limit):
        raise RuntimeError('목록 건수가 전체 건수와 다릅니다')
    rows, errors = [], []
    selected = hits[:limit]
    interrupted = cancelled()
    for index, hit in enumerate(selected):
        if cancelled():
            interrupted = True
            break
        receipt = hit['rcept_no']
        execution.record(f'공시 요약 필드 수집 {index+1}/{len(selected)} · {receipt}', 'tool')
        try:
            path, xml, fetched = document.fetch_xml(receipt, root, env)
            item = {'receipt': receipt, 'listing': hit, 'xml_path': path.relative_to(root).as_posix(),
                    'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'fetched': fetched, 'fields': extract(xml, fields)}
            write_text(root/folder/(receipt+'.json'), json.dumps(item,ensure_ascii=False,indent=2))
            rows.append(item)
        except Exception as error:
            errors.append({'receipt': receipt, 'error': type(error).__name__ + ': 원문 취득·필드 저장 실패'})
    result = {'query': args, 'documents': rows, 'errors': errors, 'limited': (total or 0)>limit,
              'cancelled': interrupted, 'processed': len(rows)+len(errors), 'selected': len(selected)}
    write_text(root/folder/'results.json',json.dumps(result,ensure_ascii=False,indent=2))
    buf=io.StringIO();writer=csv.writer(buf)
    writer.writerow(['receipt','field','status','value','xml_path','xml_offset'])
    for item in rows:
        for field in item['fields']:
            for match in field['matches'] or [{}]:
                writer.writerow([item['receipt'],field['field'],field['status'],match.get('value',''),item['xml_path'],match.get('xml_offset','')])
    write_text(root/folder/'fields.csv',buf.getvalue())
    counts = {s: sum(f['status']==s for r in rows for f in r['fields']) for s in ('present','empty','missing','multiple')}
    summary = {'saved': (folder/'results.json').as_posix(), 'csv': (folder/'fields.csv').as_posix(),
               'complete':not errors and not interrupted and not result['limited'],
               'documents':len(rows),'errors':len(errors),'field_status':counts,'limited':result['limited'],'cancelled':interrupted,
               'note':'필드 원문과 XML 위치를 저장했습니다. 값의 업무상 의미·날짜 관계는 별도 판단하세요. 한도 도달 시 기간을 나눠 조회하세요.'}
    summary['report'] = (folder/'summary.md').as_posix()
    report = f"# 공시 요약 필드 수집\n\n조회 기간: {bgn} ~ {end} · 공시 유형: {detail}\n\n"
    report += f"원문 {len(rows)}건 저장 · 오류 {len(errors)}건\n\n"
    report += '| 필드 상태 | 건수 |\n| --- | ---: |\n'
    for status, label in [('present','값 있음'),('empty','빈 값'),('missing','필드 없음'),('multiple','복수 값')]:
        report += f'| {label} | {counts[status]} |\n'
    if summary['limited']:
        report += '\n지정한 문서 수 한도에 도달했습니다. 전체 기간의 완료 결과가 아닙니다.\n'
    if interrupted:
        report += '\n사용자가 중단했습니다. 완료한 원문과 필드는 보존했습니다.\n'
    report += '\n[필드 CSV](fields.csv) · [인용·위치·오류 상세](results.json)\n\n필드의 업무상 의미와 날짜 관계는 별도 검토가 필요합니다.\n'
    write_text(root/folder/'summary.md',report)
    return summary

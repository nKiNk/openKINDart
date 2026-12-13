from __future__ import annotations

import csv
import hashlib
import html
import io
import json
import re
import uuid
from pathlib import Path

from core.codec import dsd_rollover as ro
from core.forms import form_map
from core.fsatomic import write_text


def _plain(value: str) -> str:
    value = re.sub(r'<(?:BR\b[^>]*|/P)>', '\n', value)
    return html.unescape(re.sub(r'<[^>]+>', '', value).replace('&amp;cr;', '\n').replace('&cr;', '\n')).strip()


def extract(text: str, query: str = '', *, include_body: bool = False) -> dict:
    marks = form_map._scopes(text)
    needles = re.findall(r'\S+', query.casefold())
    tables, exceptions = [], []
    previous_end = 0
    previous_units = None
    for table in ro.scan_tables(text):
        scope = form_map._scope_at(marks, table['start'] + 1)
        heading = ' '.join(c['text'] for r in (table['rows'] if include_body else table['rows'][:2]) for c in r['cells'])
        searchable = ' '.join([*scope['section'], scope['group'], heading]).casefold()
        prefix = text[max(previous_end, table['start'] - 500):table['start']]
        previous_end = table['end']
        if needles and not all(n in searchable for n in needles):
            continue
        ti = table['index']
        whole = text[table['start']:table['end']]
        if re.search(r'<TABLE(?=[\s>])', whole[1:]):
            exceptions.append({'table': ti, 'kind': 'nested_table', 'reason': '중첩 표는 자동 추출하지 않습니다. 원문 범위를 확인하세요.',
                               'source_range': [table['start'], table['end']]})
            continue
        rows = table['rows']
        height = len(rows)
        width = max((c['col'] + c['colspan'] for r in rows for c in r['cells']), default=0)
        if width > 1000 or width * height > 1_000_000:
            exceptions.append({'table': ti, 'kind': 'invalid_dimensions', 'reason': '표 크기 또는 병합 범위가 비정상입니다.'})
            continue
        grid = [[None] * width for _ in rows]
        cells = []
        for row in rows:
            for c in row['cells']:
                value = _plain(c['inner'])
                cells.append({k: c[k] for k in ('row', 'col', 'rowspan', 'colspan', 'tag', 'start', 'end')} | {'value': value})
                if not value:
                    exceptions.append({'table': ti, 'row': c['row'], 'col': c['col'], 'kind': 'empty_cell'})
                if min(c['rowspan'], c['colspan']) < 1 or c['row'] + c['rowspan'] > height:
                    exceptions.append({'table': ti, 'row': c['row'], 'kind': 'invalid_span'})
                for ri in range(c['row'], min(height, c['row'] + c['rowspan'])):
                    for ci in range(c['col'], min(width, c['col'] + c['colspan'])):
                        if grid[ri][ci] is not None:
                            exceptions.append({'table': ti, 'row': ri, 'col': ci, 'kind': 'overlap'})
                        grid[ri][ci] = value
        for ri, row in enumerate(grid):
            missing = [i for i, value in enumerate(row) if value is None]
            if missing:
                exceptions.append({'table': ti, 'row': ri, 'kind': 'missing_columns', 'columns': missing})
        units = list(dict.fromkeys(re.findall(r'\(\s*단위\s*[:：]\s*([^)]*)\)', _plain(prefix + whole))))
        if previous_units is not None and units != previous_units:
            exceptions.append({'table': ti, 'kind': 'unit_label_changed', 'before': previous_units, 'after': units})
        previous_units = units
        tables.append({'table': ti, 'section': scope['section'], 'group': scope['group'],
                       'source_range': [table['start'], table['end']], 'unit_labels': units,
                       'rows': height, 'columns': width, 'cells': cells, 'grid': grid})
    return {'source_sha256': hashlib.sha256(text.encode('utf-8')).hexdigest(),
            'offset_unit': 'BOM을 제거한 원문 XML의 문자 위치. start 포함, end 제외.',
            'query': query, 'match_rule': ('머리행 검색 결과 없음. 절 제목·표묶음·본문 전체에 검색어가 모두 포함된 후보 표'
                                           if include_body else '절 제목·표묶음·첫 두 행에 검색어가 모두 포함된 표'),
            'tables': tables, 'exceptions': exceptions}


def collect(path: Path, workspace: Path, query: str = '') -> dict:
    text = form_map.text_of(path)
    result = extract(text, query)
    if query.strip() and not result['tables'] and not result['exceptions']:
        result = extract(text, query, include_body=True)
    result['source_path'] = str(path.relative_to(workspace))
    folder = workspace / '.agent-results' / ('tables-' + uuid.uuid4().hex)
    folder.mkdir(parents=True)
    write_text(folder / 'source.xml', text)
    result['source_snapshot'] = str((folder / 'source.xml').relative_to(workspace))
    files = []
    for table in result['tables']:
        buf = io.StringIO(newline='')
        csv.writer(buf).writerows(table['grid'])
        target = folder / f"table-{table['table']}.csv"
        write_text(target, '\ufeff' + buf.getvalue())
        table['csv'] = str(target.relative_to(workspace))
        files.append(table['csv'])
    write_text(folder / 'tables.json', json.dumps(result, ensure_ascii=False, indent=1))
    selected = []
    by_index = {t['table']: t for t in result['tables']}
    seen = set()
    for issue in result['exceptions']:
        key = (issue['table'], issue.get('row', 0))
        t = by_index.get(key[0])
        if t and key not in seen and key[1] < t['rows']:
            selected.append({'table': key[0], 'row': key[1], 'values': t['grid'][key[1]], 'reason': issue['kind']})
            seen.add(key)
        if len(selected) == 6:
            break
    for t in result['tables']:
        for ri, row in enumerate(t['grid'][:2]):
            if (t['table'], ri) not in seen and len(selected) < 8:
                selected.append({'table': t['table'], 'row': ri, 'values': row, 'reason': 'normal_sample'})
    unsupported = [e for e in result['exceptions'] if e['kind'] in ('nested_table', 'invalid_dimensions', 'invalid_span', 'overlap')]
    hint = ''
    if unsupported:
        hint = '자동 추출할 수 없는 표가 있습니다. unsupported_preview의 위치를 원문에서 확인하세요.'
    elif not result['tables']:
        hint = '조건에 맞는 표가 없습니다. 검색어를 줄이거나 생략해 표 목록을 확인하세요.' if query.strip() else '원문에서 표를 찾지 못했습니다.'
    return {'ok': bool(result['tables']) and not unsupported,
            'hint': hint, 'unsupported_count': len(unsupported), 'unsupported_preview': unsupported[:6],
            'table_count': len(result['tables']),
            'row_count': sum(t['rows'] for t in result['tables']), 'exception_count': len(result['exceptions']),
            'preview_rule': '빈 칸·열 누락/겹침·단위 표기 변화가 있는 행 최대 6개 우선, 이후 첫 두 행 표본. 업무상 오류 판정 아님.',
            'preview': selected, 'exceptions': result['exceptions'][:12],
            'exceptions_omitted': max(0, len(result['exceptions']) - 12),
            'json': str((folder / 'tables.json').relative_to(workspace)),
            'csv_preview': files[:8], 'csv_count': len(files), 'csv_omitted': max(0, len(files) - 8),
            'source_snapshot': result['source_snapshot'], 'match_rule': result['match_rule'],
            'note': '병합 칸은 CSV 격자에서 반복됩니다. 빈 칸·누락은 0으로 바꾸지 않습니다. 전체 표·검토 항목·병합·원문 위치는 JSON에 보존됩니다.'}

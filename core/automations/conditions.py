from __future__ import annotations

import ast
import json
from datetime import datetime

from core.automations import dates


def constants(code):
    result = {}
    for n in ast.parse(code).body:
        if isinstance(n, (ast.Assign, ast.AnnAssign)):
            targets = n.targets if isinstance(n, ast.Assign) else [n.target]
            for target in targets:
                if isinstance(target, ast.Name):
                    try:
                        result[target.id] = ast.literal_eval(n.value)
                    except (ValueError, TypeError):
                        if target.id == 'AUTOMATION_SPEC':
                            raise ValueError('실행 조건 명세는 정적인 데이터로 정의하세요.')
    return result


def _enrich(files, params):
    declarations = [(name, c['AUTOMATION_SPEC']) for name, code in files.items()
                    if name.endswith('.py') and 'AUTOMATION_SPEC' in (c := constants(code))]
    if not declarations:
        return params, {}
    if len(declarations) != 1:
        raise ValueError('대표 실행기의 실행 조건 명세는 하나여야 합니다.')
    name, spec = declarations[0]
    if not isinstance(spec, dict) or set(spec) - {'scope', 'fields', 'ordered_pairs'}:
        raise ValueError('실행 조건 명세 형식을 확인하세요.')
    fields = spec.get('fields', {})
    if not isinstance(fields, dict) or set(fields) != {p['key'] for p in params}:
        raise ValueError('실행 조건 명세와 실제 입력 인자가 일치하지 않습니다.')

    def source(ref):
        from pathlib import PurePosixPath
        path = (PurePosixPath(name).parent / ref['file']).as_posix()
        values = constants(files.get(path, '')).get(ref['constant'])
        if not isinstance(values, dict) or not values:
            raise ValueError('선택지의 원본 정의를 찾을 수 없습니다: ' + path)
        return values

    scope = dict(spec.get('scope', {}))
    if set(scope) - {'label', 'note', 'source'}:
        raise ValueError('기본 처리 범위 명세를 확인하세요.')
    if scope.get('source'):
        scope['choices'] = list(source(scope.pop('source')))
    merged = []
    for original in params:
        m = fields[original['key']]
        if not isinstance(m, dict) or set(m) - {'label', 'group', 'stage', 'empty_label', 'empty_default', 'note', 'primary', 'date', 'choices_source', 'choices', 'depends_on'}:
            raise ValueError('입력 의미 명세를 확인하세요: ' + original['key'])
        p = {**original, **m, 'semantics': True}
        if ref := p.pop('choices_source', None):
            values = source(ref)
            column = ref.get('column')
            p['choices'] = list(dict.fromkeys(v[column] for v in values.values())) if column is not None else list(values)
            if ref.get('group_column') is not None:
                p['choice_groups'] = {k: v[ref['group_column']] for k, v in values.items()}
        if original.get('choices') is not None and original['choices'] != p.get('choices'):
            raise ValueError('코드와 명세의 선택지가 다릅니다: ' + p['key'])
        if 'empty_default' in p:
            if original.get('default') not in (None, '', str(p['empty_default'])):
                raise ValueError('코드와 명세의 기본값이 다릅니다: ' + p['key'])
            p['default'] = str(p['empty_default'])
        merged.append(p)
    contract = {'scope': scope, 'ordered_pairs': spec.get('ordered_pairs', [])}
    for pair in contract['ordered_pairs']:
        if not isinstance(pair, list) or len(pair) != 2 or any(k not in fields for k in pair):
            raise ValueError('범위 검사의 필드가 실제 입력과 일치하지 않습니다.')
    if any(p.get('depends_on') and p['depends_on'] not in fields for p in merged):
        raise ValueError('선택지 그룹의 기준 필드를 찾을 수 없습니다.')
    resolve([{**p, 'required': False} for p in merged], {}, contract)
    return merged, contract


def enrich(files, params):
    try:
        return _enrich(files, params)
    except (KeyError, TypeError, IndexError, AttributeError) as exc:
        raise ValueError('실행 조건 명세의 필드와 선택지 참조를 확인하세요.') from exc


def resolve(params, values, contract=None, today=None):
    result, typed = {}, {}
    for p in params:
        key = p['key']
        if p.get('secret'):
            if key in values:
                result[key] = values[key]
            continue
        v = values.get(key, p.get('default', ''))
        v = '' if v is None else str(v)
        if not v.strip() and 'empty_default' in p:
            v = str(p['empty_default'])
        if not v.strip():
            if p.get('required'):
                raise ValueError(p.get('label', key) + ': 필수값을 입력하세요.')
            continue
        v = dates.resolve(v, today) if p.get('date') or not p.get('semantics') else v
        try:
            if p.get('date'):
                if len(v) != 8 or not v.isdigit():
                    raise ValueError('날짜 형식은 YYYYMMDD입니다.')
                datetime.strptime(v, '%Y%m%d')
            multi = p.get('nargs') not in (None, '?')
            items = json.loads(v) if multi else [v]
            if not isinstance(items, list):
                raise ValueError('여러 값을 선택하세요.')
            if multi and not items:
                if p.get('nargs') == '+':
                    raise ValueError('항목을 하나 이상 선택하거나 기본 대상 모두 포함을 선택하세요.')
                continue
            for x in items:
                x = int(x) if p.get('type') == 'int' else float(x) if p.get('type') == 'float' else x
                if p.get('choices') is not None and x not in p['choices']:
                    raise ValueError('지원하지 않는 값: ' + str(x))
            kind = p.get('type')
            typed[key] = items if multi else float(v) if kind in {'int', 'float'} else v
            if kind == 'bool' and v.lower() not in {'true', 'false', '0', '1'}:
                raise ValueError('예 또는 아니요를 선택하세요.')
        except (ValueError, TypeError) as e:
            raise ValueError(p.get('label', key) + ': ' + str(e)) from e
        result[key] = v
    for p in params:
        parents = typed.get(p.get('depends_on'))
        if parents and (groups := p.get('choice_groups')):
            if any(groups[x] not in parents for x in typed.get(p['key'], [])):
                raise ValueError('서식 구분과 세부 서식의 선택이 서로 맞지 않습니다.')
    for low, high in (contract or {}).get('ordered_pairs', []):
        if low in typed and high in typed and typed[low] > typed[high]:
            label = next(p['label'] for p in params if p['key'] == low)
            raise ValueError(label + ': 시작값은 끝값보다 클 수 없습니다.')
    return result


def preview(params, values, contract=None, today=None):
    resolved = resolve(params, values, contract, today)
    rows = []
    for p in params:
        if p.get('secret'):
            continue
        value = resolved.get(p['key'], '')
        if not value:
            text = p.get('empty_label') or (p.get('label', p['key']) + ': 코드·지침 분석 필요')
        elif p.get('type') == 'bool':
            text = '예' if str(value).lower() in {'true', '1'} else '아니요'
        elif p.get('nargs') not in (None, '?'):
            text = ' · '.join(str(x) for x in json.loads(value))
        else:
            text = str(value)
        rows.append({'label': p.get('label', p['key']), 'value': text,
                     'stage': p.get('stage', '코드 입력'), 'note': p.get('note', '')})
    return {'resolved': {k: v for k, v in resolved.items() if not next((p.get('secret') for p in params if p['key'] == k), False)},
            'scope': (contract or {}).get('scope', {}), 'rows': rows}

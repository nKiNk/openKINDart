import csv
from pathlib import Path


def rules_for(expected, rules=None):
    rules = {} if rules is None else rules
    if not isinstance(rules, dict) or set(rules) - set(expected):
        raise ValueError('검사 조건은 선택한 결과 파일에만 지정하세요.')
    result = {}
    for path in expected:
        rule = rules.get(path, {})
        if not isinstance(rule, dict) or set(rule) - {'allow_empty', 'columns'}:
            raise ValueError('결과 파일 검사 조건을 확인하세요.')
        allow_empty, columns = rule.get('allow_empty', True), rule.get('columns', [])
        if not isinstance(allow_empty, bool) or not isinstance(columns, list) or any(not isinstance(c, str) or not c.strip() for c in columns) or len(set(columns)) != len(columns):
            raise ValueError('0건 허용 여부와 결과 열 이름을 확인하세요.')
        result[path] = {'allow_empty': allow_empty, 'columns': columns}
    return result


def check(outcome, rules=None):
    if 'Traceback (most recent call last)' in str(outcome.get('stderr', '')) + str(outcome.get('stdout', '')):
        return '실행 로그에 예외(Traceback)가 있습니다.'
    if not outcome.get('workspace'):
        return '산출물 폴더를 확인할 수 없습니다.'
    ws = Path(outcome['workspace']).resolve()
    for artifact in outcome.get('artifacts') or []:
        rel = artifact['path']
        path = (ws / rel).resolve()
        if not path.is_relative_to(ws):
            return f'작업 폴더 밖 산출물: {rel}'
        if not path.is_file():
            return f'결과 파일이 없습니다: {rel}'
        if path.suffix.lower() not in {'.csv', '.tsv'}:
            continue
        rule = rules_for([rel], {rel: (rules or {}).get(rel, {})})[rel]
        try:
            with path.open(encoding='utf-8-sig', newline='') as fh:
                rows = csv.reader(fh, delimiter='\t' if path.suffix.lower() == '.tsv' else ',', strict=True)
                head = [c.strip() for c in next(rows, [])]
                if not head or any(not c for c in head) or len(set(head)) != len(head):
                    return f'{rel}: 머리글 칸이 비거나 겹칩니다.'
                if rule['columns'] and head != rule['columns']:
                    return f'{rel}: 기대한 열 이름·순서와 다릅니다.'
                count = 0
                for row in rows:
                    if not row:
                        continue
                    if len(row) != len(head):
                        return f'{rel}: {rows.line_num}행의 열 수가 머리글과 다릅니다.'
                    count += 1
                if not count and not rule['allow_empty']:
                    return f'{rel}: 자료 행이 필요하지만 결과가 0건입니다.'
        except (OSError, UnicodeError, csv.Error) as exc:
            return f'{rel}: 표를 읽지 못했습니다({type(exc).__name__}).'
    return ''

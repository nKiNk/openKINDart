from __future__ import annotations

import ast
import re
import shlex
from pathlib import PurePosixPath, PureWindowsPath


def safe_name(name):
    name = str(name)
    p = PurePosixPath(name)
    if not name or '\\' in name or p.is_absolute() or PureWindowsPath(name).drive or any(v in {'..', '.'} for v in name.split('/')):
        raise ValueError('파일 경로가 올바르지 않습니다: ' + name)
    return p.as_posix()


def dependencies(name, code, available):
    tree = ast.parse(code, filename=name)
    parent = PurePosixPath(name).parent
    found, missing = set(), set()
    for node in ast.walk(tree):
        modules = []
        if isinstance(node, ast.Import):
            modules = [(a.name, 0) for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ''
            modules = [(module, node.level)] + [(module + '.' + a.name if module else a.name, node.level) for a in node.names if a.name != '*']
        for module, level in modules:
            bases = [parent, PurePosixPath('.')]
            if level:
                base = parent
                for _ in range(level - 1):
                    base = base.parent
                bases = [base]
            paths = []
            for base in bases:
                mod = base / module.replace('.', '/')
                paths += [str(mod) + '.py', str(mod / '__init__.py')]
            matches = set(paths) & set(available)
            found |= matches
            if level and module and (not node.module or module == node.module) and not matches and not any(v.startswith(str(bases[0] / module.replace('.', '/')) + '/') for v in available):
                missing.add(module)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and re.fullmatch(r'[\w./-]+\.py', node.value):
            choices = {str(parent / node.value), node.value}
            matches = choices & set(available)
            found |= matches
            if not matches:
                missing.add(node.value)
    for rel in list(found):
        for p in PurePosixPath(rel).parents:
            init = str(p / '__init__.py')
            if init in available:
                found.add(init)
    return found - {name}, missing


def audit(body, files, available=None, entry=''):
    codes = {safe_name(f['name']): str(f['text']) for f in files}
    all_codes = dict(available or codes)
    errors, inputs = [], set()
    if len(codes) != len(files):
        errors.append('같은 경로의 파일이 중복되었습니다.')
    if entry and entry not in codes:
        errors.append('대표 실행 파일 누락: ' + entry)
    parsers = {}
    docs = [body]
    for name, code in codes.items():
        if not name.endswith('.py'):
            continue
        try:
            tree = ast.parse(code, filename=name)
            required, missing = dependencies(name, code, all_codes)
        except SyntaxError as exc:
            errors.append(f'{name}:{exc.lineno} Python 문법 오류')
            continue
        for dep in sorted((required - set(codes)) | missing):
            errors.append(f'{name}: 필요한 코드 누락 {dep}')
        flags = {'--help', '-h'}
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr == 'add_argument':
                    options = [a.value for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
                    flags.update(options)
                    default = next((k.value.value for k in node.keywords if k.arg == 'default' and isinstance(k.value, ast.Constant)), None)
                    if isinstance(default, str) and PurePosixPath(default).suffix.lower() in {'.csv', '.xlsx', '.json', '.txt', '.tsv'} and any(re.search(r'(^|[-_])(src|input|source|file|path|csv)([-_]|$)', flag) and not re.search(r'(^|[-_])(out|output|report)([-_]|$)', flag) for flag in options):
                        inputs.add(default)
                if node.func.attr in {'read_csv', 'read_excel', 'read_text', 'read_bytes'} and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    inputs.add(node.args[0].value)
        parsers[name] = flags
        docs.extend(ast.get_docstring(n) or '' for n in [tree] + [v for v in ast.walk(tree) if isinstance(v, (ast.FunctionDef, ast.ClassDef))])
    if any('AUTOMATION_SPEC' in code for code in codes.values()):
        from core.automations import argshim, conditions
        try:
            if not entry or entry not in codes:
                raise ValueError('실행 조건 명세가 있는 스킬은 대표 실행 파일을 지정하세요.')
            converted = argshim.convert(entry, codes[entry])
            conditions.enrich(codes, (converted or {}).get('params', []))
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            errors.append('실행 조건 명세: ' + str(exc))
    for doc in docs:
        for line in doc.replace('\\\n', ' ').splitlines():
            match = re.search(r'\bpython(?:3|\.exe)?\s+([^\s`]+\.py)\b(.*)', line)
            if not match:
                continue
            name, args = match.groups()
            choices = [p for p in all_codes if p == name or PurePosixPath(p).name == name]
            if len(choices) != 1:
                errors.append('실행 예제의 파일을 확인하세요: ' + name)
                continue
            rel = choices[0]
            if rel not in codes:
                errors.append('실행 예제의 코드 누락: ' + rel)
                continue
            try:
                flags = {v.split('=')[0] for v in shlex.split(args.strip('` ')) if v.startswith('--')}
            except ValueError:
                continue
            for flag in sorted(flags - parsers.get(rel, flags)):
                errors.append(f'{rel}: 실행 예제에만 있는 인자 {flag}')
    return {'ok': not errors, 'errors': list(dict.fromkeys(errors)), 'inputs': sorted(inputs),
            'note': '정적 검사: 파일·Python 문법·실행 예제 확인. 실제 수집과 결과의 정확성은 별도 시험 필요.'}

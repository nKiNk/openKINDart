from __future__ import annotations

import ast
import hashlib
import json
import re
import shutil
import threading
import uuid
from pathlib import Path, PureWindowsPath

from core import fsatomic
from core.runtime import home, using_home
from core.automations import argshim, store, runner, dates, conditions

_LOCK = threading.RLock()


def root():
    return home() / 'automation-drafts'


def folder(ident):
    if not re.fullmatch(r'[a-f0-9]{32}', str(ident)):
        raise ValueError('올바르지 않은 초안입니다.')
    return root() / ident


def load(ident):
    return json.loads((folder(ident) / 'draft.json').read_text(encoding='utf-8'))


def save(d):
    with _LOCK:
        fsatomic.write_text(folder(d['id']) / 'draft.json', json.dumps(d, ensure_ascii=False, indent=2))


def public(d):
    return {**{k: v for k, v in d.items() if k not in {'files', 'source_dir'}}, 'dependencies': list(d['files'])}


def listing():
    if not root().exists():
        return []
    from core.metadata import connect
    out = []
    for p in sorted(root().iterdir()):
        if not (p / 'draft.json').exists():
            continue
        with _LOCK:
            d = load(p.name)
            if d['state'] in {'analyzing', 'testing'} and d.get('execution_id'):
                with connect() as con:
                    run = con.execute('SELECT state FROM executions WHERE id=?', (d['execution_id'],)).fetchone()
                if not run or run['state'] not in {'queued', 'running'}:
                    d.update(state='failed', result={'ok': False, 'stderr': '실행이 끊겼습니다. 설정을 확인하고 다시 시험하세요.'})
                    save(d)
            if d['state'] not in {'registered', 'discarded'}:
                out.append(public(d))
    return out


def bundle(src_dir, entry):
    base = Path(src_dir).resolve()
    entry = Path(entry).as_posix()
    files = {}
    pending = [entry]
    while pending:
        rel = pending.pop()
        p = (base / rel).resolve()
        if not p.is_relative_to(base) or not p.is_file():
            raise ValueError(f'필요한 코드 파일을 찾지 못했습니다: {rel}')
        if rel in files:
            continue
        code = p.read_text(encoding='utf-8')
        tree = ast.parse(code)
        files[rel] = code
        from core.skills.package import dependencies
        available = {p.relative_to(base).as_posix() for p in base.rglob('*.py')
                     if p.is_file() and not p.is_symlink() and p.resolve().is_relative_to(base)}
        required, missing = dependencies(rel, code, available)
        if missing:
            raise ValueError('필요한 코드 파일을 찾지 못했습니다: ' + ' · '.join(sorted(missing)))
        pending.extend(required - files.keys())
    converted = argshim.convert(entry, files[entry])
    if converted:
        files[entry] = converted['code']
    params, contract = conditions.enrich(files, (converted or {}).get('params', []))
    return {'files': files, 'pipeline': [entry], 'params': params, 'contract': contract,
            'notes': '대표 실행기만 실행합니다. 나머지 코드는 의존 파일로 함께 넣습니다.'}


def active(source, editing=None):
    return next((d for d in listing() if d.get('source') == source
                 and d.get('editing') == editing), None)


def checkpoint(ident, payload, revision=0):
    with _LOCK:
        d = load(ident)
        if d['state'] in {'testing', 'analyzing', 'registered', 'discarded'}:
            raise ValueError('현재 상태에서는 설정을 저장할 수 없습니다.')
        if d.get('revision', 0) != revision:
            raise ValueError('다른 창에서 설정이 바뀌었습니다. 다시 열어 확인하세요.')
        keys = {p['key'] for p in d['params']}
        if set(payload.get('fields', {})) - keys:
            raise ValueError('초안에 없는 설정입니다.')
        clean = {'name': str(payload.get('name', d['name'])),
                 'fields': {}, 'expected': payload.get('expected', []), 'output_mode': payload.get('output_mode','files')}
        if not isinstance(clean['expected'], list) or not all(isinstance(x, str) for x in clean['expected']):
            raise ValueError('결과 파일 목록을 확인하세요.')
        from core.automations.outputs import rules_for
        clean['output_rules'] = rules_for(clean['expected'], payload.get('output_rules'))
        for p in d['params']:
            value = payload.get('fields', {}).get(p['key'], {})
            mode = value.get('mode', p['mode'])
            if mode not in {'exposed', 'fixed', 'original'}:
                raise ValueError('사용 방식을 확인하세요.')
            clean['fields'][p['key']] = {'mode': mode, 'value': '' if p.get('secret') else str(value.get('value', p.get('default', '')))}
        if clean != d.get('form'):
            try:
                unchanged = d.get('config') == configure(d, clean)
            except ValueError:
                unchanged = False
            if not unchanged:
                d['state'] = 'review'
            d['form'] = clean
            d['revision'] = d.get('revision', 0) + 1
            save(d)
        return public(d)


def discard(ident):
    with _LOCK:
        d = load(ident)
        if d['state'] in {'testing', 'analyzing', 'registered'}:
            raise ValueError('실행을 마친 초안만 폐기할 수 있습니다.')
        d['state'] = 'discarded'
        save(d)


def output_candidates(params, files):
    found = set()
    for p in params:
        if re.search(r'output|out_|report|결과|출력|보고서', p['key']+' '+p.get('label', ''), re.I):
            value = str(p.get('default') or '')
            if Path(value).suffix.lower() in {'.csv','.md','.txt','.json','.xlsx','.html','.pdf'}:
                found.add(value)
    kinds = {'.csv','.md','.txt','.json','.xlsx','.html','.pdf'}
    text = lambda n: n.value if isinstance(n, ast.Constant) and isinstance(n.value, str) else ''
    for code in files.values():
        for n in ast.walk(ast.parse(code)):
            if not isinstance(n, ast.Call):
                continue
            if isinstance(n.func, ast.Attribute) and n.func.attr in {'write_text','write_bytes'}:
                receiver = n.func.value
                if isinstance(receiver, ast.Call) and receiver.args and text(receiver.args[0]):
                    found.add(receiver.args[0].value)
                continue
            name = ''
            mode = next((text(k.value) for k in n.keywords if k.arg == 'mode'), '')
            if isinstance(n.func, ast.Name) and n.func.id == 'open' and n.args:
                mode = mode or (text(n.args[1]) if len(n.args) > 1 else '')
                name = text(n.args[0]) if set(mode) & set('wx') else ''
            elif isinstance(n.func, ast.Attribute) and n.func.attr == 'open':
                receiver = n.func.value
                mode = mode or (text(n.args[0]) if n.args else '')
                if set(mode) & set('wx') and isinstance(receiver, ast.Call) and receiver.args:
                    name = text(receiver.args[0])
            elif isinstance(n.func, ast.Attribute) and n.func.attr in {'to_csv','to_excel','to_json','to_markdown','to_html'} and n.args:
                name = text(n.args[0])
            if name and Path(name).suffix.lower() in kinds:
                found.add(name)
    return sorted(v for v in found if v and not Path(v).is_absolute() and not PureWindowsPath(v).drive and '..' not in Path(v.replace('\\','/')).parts)


_RUN_WORDS = {'date', 'bgn', 'begin', 'start', 'end', 'from', 'to', 'since', 'until', 'day', 'days', 'period', 'ymd'}


def varies_by_run(p):
    if p.get('date') or dates.is_relative(str(p.get('default') or '')) or dates.is_relative(str(p.get('empty_default') or '')):
        return True
    if set(re.split(r'[^a-z]+', str(p.get('key', '')).lower())) & _RUN_WORDS:
        return True
    return bool(re.search(r'날짜|일자|시작일|종료일|기간', str(p.get('label', ''))))


def copy_inputs(source, target):
    source, target = Path(source), Path(target)
    for p in source.rglob('*'):
        if p.resolve().is_relative_to(target.resolve()):
            continue
        if p.is_symlink() or not p.is_file() or p.suffix.lower() not in {'.csv','.json','.txt','.md','.xlsx','.xls','.yaml','.yml'}:
            continue
        rel = p.relative_to(source)
        if any(part.startswith('.') or part in {'지난산출', '__pycache__'} for part in rel.parts):
            continue
        if p.stat().st_size <= 50 * 1024 * 1024:
            dst = target / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dst)


def create(name, source, src_dir, plan, params):
    for path, code in plan['files'].items():
        if Path(path).is_absolute() or '..' in Path(path).parts:
            raise ValueError('코드 경로가 작업 폴더를 벗어납니다.')
        compile(code, path, 'exec')
    ident = uuid.uuid4().hex
    d = {'id': ident, 'name': name, 'source': source, 'source_dir': str(src_dir),
         'files': plan['files'], 'pipeline': plan['pipeline'], 'params': params, 'contract': plan.get('contract', {}),
         'state': 'review', 'expected': [], 'revision': 0, 'output_candidates': output_candidates(params, plan['files']), 'summary': plan.get('notes', ''), 'result': None}
    shown = 0
    for p in params:
        p['mode'] = 'fixed' if p.get('secret') else 'original'
        p['reason'] = '원본 기본값을 유지합니다.'
        if not p.get('secret') and shown < 5 and varies_by_run(p):
            p['mode'] = 'exposed'
            shown += 1
        p['source'] = plan['pipeline'][0]
    inputs = folder(ident) / 'inputs'
    inputs.mkdir(parents=True)
    copy_inputs(src_dir, inputs)
    d['source_dir'] = str(inputs)
    save(d)
    return d


def recommend(d, suggestions):
    by_key = {p['key']: p for p in d['params']}
    exposed = 0
    for suggestion in suggestions:
        p = by_key.get(suggestion.get('key'))
        if not p or p.get('secret'):
            continue
        mode = suggestion.get('mode', 'original')
        if mode not in {'exposed', 'fixed', 'original'}:
            continue
        if mode == 'exposed':
            exposed += 1
            if exposed > 5:
                mode = 'original'
        p.update(mode=mode, reason=str(suggestion.get('reason', ''))[:240])
        if 'value' in suggestion:
            p['suggested'] = str(suggestion['value'])
    save(d)
    return d


def configure(d, payload):
    choices = payload.get('fields', {})
    if set(choices) - {p['key'] for p in d['params']}:
        raise ValueError('초안에 없는 필드가 포함되어 있습니다.')
    params, defaults = [], {}
    for original in d['params']:
        p = dict(original)
        choice = choices.get(p['key'], {})
        mode = 'fixed' if p.get('secret') else choice.get('mode', p['mode'])
        if mode not in {'exposed', 'fixed', 'original'}:
            raise ValueError('필드 사용 방식을 선택하세요.')
        value = str(choice.get('value', p.get('suggested', p.get('default', ''))))
        if mode == 'original':
            value = str(p.get('default', ''))
        if p.get('secret'):
            value = ''
        elif p.get('required') and not value.strip():
            raise ValueError(f"{p['label']}: 필수값을 입력하세요.")
        if value and not p.get('secret'):
            actual = dates.resolve(value)
            try:
                values = json.loads(actual) if p.get('nargs') not in (None, '?') else [actual]
                if not isinstance(values, list):
                    raise ValueError('여러 값은 JSON 배열로 입력하세요.')
                for v in values:
                    cast = int(v) if p.get('type') == 'int' else float(v) if p.get('type') == 'float' else v
                    if p.get('type') == 'bool' and str(v).lower() not in {'true', 'false', '0', '1'}:
                        raise ValueError('true 또는 false를 입력하세요.')
                    if p.get('choices') is not None and cast not in p['choices']:
                        raise ValueError('선택지에 없는 값입니다.')
            except (ValueError, TypeError) as e:
                raise ValueError(f"{p['label']}: {e}") from e
        p.update(mode=mode, default=value)
        params.append(p)
        if value or p.get('required'):
            defaults[p['key']] = value
    conditions.resolve(params, defaults, d.get('contract'))
    expected = payload.get('expected', [])
    output_mode = payload.get('output_mode', 'files')
    if output_mode not in {'files', 'log'}:
        raise ValueError('결과 확인 방식을 선택하세요.')
    if output_mode == 'files' and not expected:
        raise ValueError('확인할 결과 파일을 선택하거나 실행 로그를 선택하세요.')
    for rel in expected:
        if not isinstance(rel, str) or not rel.strip() or Path(rel).is_absolute() or PureWindowsPath(rel).drive or '..' in Path(rel.replace('\\', '/')).parts:
            raise ValueError('산출물은 작업 폴더 안의 상대 경로로 입력하세요.')
    name = str(payload.get('name', d['name'])).strip()
    if not name:
        raise ValueError('자동 작업 이름을 입력하세요.')
    from core.automations.outputs import rules_for
    return {'name': name, 'params': params, 'defaults': defaults, 'expected': expected, 'output_mode': output_mode,
            'output_rules': rules_for(expected, payload.get('output_rules'))}


def trial(ident, payload, fill_secrets, env, cancelled=lambda: False):
    origin = home()
    with _LOCK:
        d = load(ident)
        if d['state'] in {'analyzing', 'testing', 'registered', 'discarded'}:
            raise ValueError('이미 실행 중이거나 등록한 초안입니다.')
        config = configure(d, payload)
        from core import execution
        d.update(config=config, form=payload, state='testing', result=None, execution_id=execution.current_id())
        save(d)
    attempt = folder(ident) / ('trial-' + uuid.uuid4().hex)
    test_name = 'preview-' + ident
    try:
        meta = {'name': test_name, 'params': config['params'], 'defaults': config['defaults'],
                'pipeline': d['pipeline'], 'contract': d.get('contract', {}), 'schedule': '', 'timeout': 120}
        filled = fill_secrets(meta, config['defaults'])
        absent = [p['label'] for p in config['params'] if p.get('secret') and not filled.get(p['key'])]
        if absent:
            raise ValueError('환경설정에 인증 정보를 등록하세요: ' + ', '.join(absent))
        with using_home(attempt):
            store.save_pipeline(meta, d['files'])
            ws = runner.workspace_of(meta)
            ws.mkdir(parents=True, exist_ok=True)
            copy_inputs(d['source_dir'], ws)
            before = {rel: ((ws / rel).stat().st_mtime_ns, hashlib.sha256((ws / rel).read_bytes()).hexdigest())
                      for rel in config['expected'] if (ws / rel).is_file()}
            if cancelled():
                raise ValueError('시험 실행을 중단했습니다.')
            result = runner.run(test_name, filled, env=env, trigger='trial')
            rec = result.get('run', {})
            missing = [rel for rel in config['expected'] if not (ws / rel).is_file()
                       or not (ws / rel).resolve().is_relative_to(ws.resolve())
                       or (ws / rel).stat().st_size == 0
                       or ((ws / rel).stat().st_mtime_ns, hashlib.sha256((ws / rel).read_bytes()).hexdigest()) == before.get(rel)]
            log_ok = config['output_mode'] != 'log' or bool(rec.get('stdout', '').strip())
            passed = bool(result.get('ok')) and not missing and log_ok and not cancelled()
            outcome = {'ok': passed, 'missing': missing, 'stdout': rec.get('stdout', ''),
                       'stderr': rec.get('stderr', result.get('reason', '')) or ('' if log_ok else '확인할 실행 로그가 없습니다.'), 'files': rec.get('files', []),
                       'workspace': str(ws), 'took': rec.get('took', 0), 'resolved': rec.get('resolved', {}),
                       'artifacts': [{'path': rel, 'size': (ws / rel).stat().st_size} for rel in config['expected'] if rel not in missing]}
            from core.automations.outputs import check
            issue = check(outcome, config['output_rules'])
            if issue:
                passed = False
                outcome.update(ok=False, stderr=issue)
            if rec.get('resolved') is not None:
                outcome['conditions'] = conditions.preview(config['params'], rec['resolved'], d.get('contract'))
        with using_home(origin), _LOCK:
            d.update(state='passed' if passed else 'failed', result=outcome)
            save(d)
        return public(d)
    except Exception as e:
        with using_home(origin), _LOCK:
            d.update(state='failed', result={'ok': False, 'stderr': str(e)})
            save(d)
        raise


def register(ident, schedule_spec=None):
    with _LOCK:
        d = load(ident)
        if d['state'] != 'passed':
            raise ValueError('현재 설정으로 시험 실행을 통과해야 등록할 수 있습니다.')
        c = d['config']
        if d.get('form') is not None and configure(d, d['form']) != c:
            raise ValueError('설정이 바뀌었습니다. 다시 시험하세요.')
        if schedule_spec:
            from server.schedule import valid
            if not valid(schedule_spec):
                raise ValueError('예약 설정을 확인하세요.')
        if d.get('editing'):
            name = d['editing']
            if c['name'] != name:
                raise ValueError('설정 수정에서는 작업 이름을 바꿀 수 없습니다.')
            if runner.running(name) or fingerprint(name) != d['target_revision']:
                raise ValueError('원본 작업이 실행 중이거나 검토 중 변경됐습니다. 다시 설정 검토를 시작하세요.')
            base = store.dir_of(name)
            manifest = base / 'manifest.json'
            from core.knowledge_history import record
            record("automation",name)
            old = manifest.read_text(encoding='utf-8')
            current = json.loads(old)
            current.update(params=c['params'], defaults=c['defaults'], expected=c['expected'], output_mode=c.get('output_mode','files'), output_rules=c['output_rules'])
            fsatomic.write_text(base / 'versions' / ('settings-' + ident + '.json'), old)
            fsatomic.write_text(manifest, json.dumps(current, ensure_ascii=False, indent=2))
            record("automation",name,"시운전 통과 후 실행 조건 변경","사용자")
            d['state'] = 'registered'
            save(d)
            return {'name': name}
        if store.dir_of(c['name']).exists():
            raise ValueError('같은 이름의 자동 작업이 있습니다. 이름을 바꿔 다시 시험하세요.')
        meta = {'name': c['name'], 'summary': d['summary'], 'source': d['source'],
                'params': c['params'], 'defaults': c['defaults'], 'pipeline': d['pipeline'], 'contract': d.get('contract', {}),
                'expected': c['expected'], 'output_rules': c['output_rules'], 'output_mode': c.get('output_mode','files'), 'schedule': schedule_spec or '', 'promotion_id': ident,
                'workspace': str(home() / 'workspace' / 'automations' / (store.slug(c['name']) + '-' + ident[:8])),
                'notes': '선택한 설정으로 시험 실행 통과. 예약 실행은 별도로 설정하세요.'}
        target = store.dir_of(c['name'])
        staging = folder(ident) / ('publish-' + uuid.uuid4().hex)
        with using_home(staging):
            ready = store.save_pipeline(meta, d['files'])
        ws = runner.workspace_of(meta)
        ws.mkdir(parents=True, exist_ok=True)
        copy_inputs(d['source_dir'], ws)
        target.parent.mkdir(parents=True, exist_ok=True)
        ready.rename(target)
        from core.knowledge_history import record
        record("automation",c["name"],"시운전 통과 후 등록","사용자")
        d['state'] = 'registered'
        save(d)
        return {'name': c['name']}


def fingerprint(name):
    base = store.dir_of(name)
    digest = hashlib.sha256((base / 'manifest.json').read_bytes())
    for path in sorted(base.rglob('*.py')):
        if 'versions' not in path.relative_to(base).parts:
            digest.update(path.relative_to(base).as_posix().encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()


def edit(name):
    meta = store.load(name)
    if not meta:
        raise ValueError('자동 작업을 찾지 못했습니다.')
    if runner.running(name):
        raise ValueError('실행을 마친 뒤 설정을 수정하세요.')
    prior = active(meta.get('source', ''), editing=name)
    if prior:
        return prior
    base = store.dir_of(name)
    if meta.get('pipeline'):
        files = {p.relative_to(base / 'scripts').as_posix(): p.read_text(encoding='utf-8')
                 for p in (base / 'scripts').rglob('*.py')}
        pipeline = meta['pipeline']
    else:
        files, pipeline = {'run.py': store.code_of(name)}, ['run.py']
    params = json.loads(json.dumps(meta.get('params') or []))
    for p in params:
        p['label'] = p.get('label') or p['key']
        p['default'] = str((meta.get('defaults') or {}).get(p['key'], p.get('default', '')))
    d = create(meta['name'], meta.get('source', ''), runner.workspace_of(meta),
               {'files': files, 'pipeline': pipeline, 'contract': meta.get('contract', {}), 'notes': meta.get('summary', '')}, params)
    for p in d['params']:
        prior = next(x for x in meta['params'] if x['key'] == p['key'])
        p['mode'] = prior.get('mode', 'exposed')
        p['reason'] = '현재 등록된 설정입니다. 변경할 항목만 조정하세요.'
    d.update(editing=name, target_revision=fingerprint(name), expected=meta.get('expected', []), output_mode=meta.get('output_mode','files'), output_rules=meta.get('output_rules', {}))
    save(d)
    return public(d)

import json
from pathlib import Path
from core.metadata import connect
from core.evidence import digest


def _table(con):
    con.execute('CREATE TABLE IF NOT EXISTS agent_sessions (task TEXT PRIMARY KEY, body TEXT NOT NULL)')


def load(workspace, tid):
    if not tid:
        return {}
    with connect() as con:
        _table(con)
        row = con.execute('SELECT body FROM agent_sessions WHERE task=?', (digest(str(Path(workspace).resolve())+'\n'+tid),)).fetchone()
        return json.loads(row['body']) if row else {}


def save(workspace, tid, body):
    if not tid:
        return
    with connect() as con:
        _table(con)
        con.execute('INSERT OR REPLACE INTO agent_sessions VALUES (?,?)',
                    (digest(str(Path(workspace).resolve())+'\n'+tid), json.dumps(body,ensure_ascii=False)))


def session_id(engine, event):
    import uuid
    if engine == 'antigravity':
        value = event.get('conversation_id') if event.get('event') == 'init' else None
    else:
        value = event.get('thread_id') if engine == 'codex' and event.get('type') == 'thread.started' else event.get('session_id') if engine in {'claude_code','anthropic'} else None
    try:
        return str(uuid.UUID(value)) if value else None
    except (ValueError, TypeError, AttributeError):
        return None


def resume_command(engine, command, ident):
    cmd = list(command)
    if engine in {'claude_code', 'anthropic'}:
        return cmd + ['--resume', ident]
    if engine == 'codex':
        i = cmd.index('exec')
        cmd.insert(i+1, 'resume')
        if '-s' in cmd:
            j=cmd.index('-s'); mode=cmd[j+1];cmd[j:j+2]=['-c', 'sandbox_mode='+json.dumps(mode)]
        cmd.insert(cmd.index('{prompt}'), ident)
        return cmd
    if engine == 'antigravity':
        return cmd + ['--conversation', ident]
    raise ValueError('이 CLI는 세션 재개를 지원하지 않습니다')


def checkpoint(workspace, tid):
    from core.task_state import TaskState
    return TaskState(workspace,tid).context()


def plant_policy(workspace, policy):
    from core.fsatomic import write_text
    start, end = '<!-- KINDart runtime policy -->', '<!-- /KINDart runtime policy -->'
    root=Path(workspace)
    bodies=[]
    for name in ('AGENTS.md','CLAUDE.md','GEMINI.md'):
        path=root/name
        old=path.read_text(encoding='utf-8') if path.exists() else ''
        if start in old and end in old:
            prefix, tail=old.split(start,1); _,suffix=tail.split(end,1)
        else:
            prefix,suffix=old+'\n' if old else '', ''
        new=prefix+start+'\n'+policy+'\n'+end+suffix
        bodies.append(new)
        if old!=new:
            if old:
                write_text(root/'.policy-history'/(name+'.'+digest(old)+'.md'),old)
            write_text(path,new)
    return digest(json.dumps(bodies,ensure_ascii=False))


def cli_cache_usage(engine, stdout):
    read,write=0,0
    for line in stdout.splitlines():
        try: event=json.loads(line)
        except ValueError: continue
        usage=event.get('usage') or {}
        if engine=='codex' and event.get('type')=='turn.completed':
            read+=int(usage.get('cached_input_tokens') or 0)
            write+=int(usage.get('cache_write_input_tokens') or 0)
        elif engine in {'claude_code','anthropic'} and event.get('type')=='result':
            read+=int(usage.get('cache_read_input_tokens') or 0)
            write+=int(usage.get('cache_creation_input_tokens') or 0)
        elif engine=='antigravity' and event.get('event')=='result':
            read+=int(((event.get('result') or {}).get('usage') or {}).get('cache_read_tokens') or 0)
    return {'cache_read':read,'cache_write':write}


RESUME_MAX_CONTEXT = 300_000


def last_context(engine, stdout):
    last = 0
    for line in (stdout or '').splitlines():
        line = line.strip()
        if not line.startswith('{'):
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if engine in {'claude_code', 'anthropic'} and event.get('type') == 'assistant':
            u = (event.get('message') or {}).get('usage') or {}
        elif engine == 'codex' and event.get('type') == 'turn.completed':
            u = event.get('usage') or {}
        elif engine == 'antigravity' and event.get('event') == 'step_update':
            u = dict((event.get('step_update') or {}).get('usage') or {})
            u['cache_read_input_tokens'] = u.get('cache_read_tokens')
        else:
            continue
        n = sum(int(u.get(k) or 0) for k in ('input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens'))
        if n:
            last = n
    return last


def file_stamps(root):
    result={}
    for path in Path(root).rglob('*'):
        relative=path.relative_to(root)
        if any(part.startswith('.') for part in relative.parts) or not path.is_file():
            continue
        if path.name in {'AGENTS.md','CLAUDE.md','GEMINI.md'}:
            continue
        try:
            stat=path.stat()
        except FileNotFoundError:
            continue
        result[relative.as_posix()]=[stat.st_size,stat.st_mtime_ns]
    return result

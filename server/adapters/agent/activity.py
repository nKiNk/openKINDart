import json
from core.contrib.scan import redact


def bounded(value, limit=6000):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    text = redact(text)[0]
    return text[:limit] + ('\n… 표시 생략 (전체 내용은 실행 로그)' if len(text) > limit else '')


def tool(call_id, name, args, state='running', output=None):
    args = args if isinstance(args, dict) else {}
    label = args.get('description') or args.get('file_path') or args.get('path') or args.get('query') or args.get('command') or name
    return {'kind':'tool_activity', 'id':str(call_id), 'name':str(name), 'label':bounded(label,180),
            'state':state, 'input':bounded(args), 'output':bounded(output) if output is not None else ''}


def cli_events(engine, event):
    if engine in {'claude_code', 'anthropic'}:
        out=[]
        for b in (event.get('message') or {}).get('content', []) if event.get('type') in {'assistant','user'} else []:
            if b.get('type') == 'text' and event.get('type') == 'assistant' and b.get('text'):
                out.append({'kind':'commentary','text':bounded(b['text'],20000)})
            elif b.get('type') == 'tool_use':
                out.append(tool(b.get('id',''),b.get('name',''),b.get('input')))
            elif b.get('type') == 'tool_result':
                out.append(tool(b.get('tool_use_id',''),'도구',{},'failed' if b.get('is_error') else 'finished',b.get('content','')))
        return out
    if engine == 'codex':
        item=event.get('item') or {};typ=item.get('type');done=event.get('type')=='item.completed'
        if event.get('type') not in {'item.started','item.completed'}:
            return []
        if typ=='agent_message' and done:
            return [{'kind':'commentary','text':bounded(item.get('text',''),20000)}]
        if typ in {'command_execution','mcp_tool_call','web_search','file_change'}:
            args=item.get('arguments') or {k:item[k] for k in ('command','query','changes') if k in item}
            state=('failed' if item.get('exit_code') not in (None,0) or item.get('status')=='failed' else 'finished') if done else 'running'
            return [tool(item.get('id',''),item.get('tool') or typ,args,state,item.get('aggregated_output',item.get('result')))]
    return []


def antigravity_events(event, state):
    if event.get('event') != 'step_update':
        return []
    step = event.get('step_update') or {}
    idx, typ, done = step.get('step_index'), step.get('step_type'), step.get('state') == 'DONE'
    if typ == 'agent_response':
        buf = state.setdefault(idx, [])
        if step.get('text_delta'):
            buf.append(str(step['text_delta']))
        if done:
            text = ''.join(state.pop(idx, []))
            return [{'kind':'commentary','text':bounded(text,20000)}] if text.strip() else []
        return []
    if typ == 'tool':
        info = step.get('tool_info') or {}
        params = info.get('parameters') if isinstance(info.get('parameters'), dict) else {}
        args = {**params, **{k: params[src] for k, src in (('path','Path'),('command','CommandLine'),('query','Query')) if src in params}}
        name = step.get('tool_name') or info.get('name') or '도구'
        call = f"{step.get('conversation_id','')}:{idx}"
        if not done:
            return [tool(call, name, args)]
        return [tool(call, name, args, 'failed' if info.get('error') else 'finished',
                     info.get('output') if info.get('output') is not None else (info.get('error') or ''))]
    return []


def record_event(event):
    from core import execution
    kind=event['kind']
    execution.record(event['text'] if kind=='commentary' else json.dumps(event,ensure_ascii=False),kind)

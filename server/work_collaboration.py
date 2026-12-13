import hashlib
import json
import shutil
import threading
import time
import uuid
from pathlib import Path
from types import SimpleNamespace
from contextvars import ContextVar

_DISPATCH = ContextVar("kindart_work_message", default="")

def dispatch_id():
    return _DISPATCH.get()

from core import execution, metadata, work_collaboration as store
from core.runtime import home, using_home

RUNTIME = {'.agent-history', '.claude', '.codex', '.gemini', '.agents',
           '.mcp.json', '.git', '.venv', '.policy-history', '_질문.json', '연결 자료'}


def work(tid):
    w=metadata.load(tid)
    if w.get('kind')=='research':raise ValueError('문서 작업끼리 연결할 수 있습니다.')
    return w


def note(tid,text):
    w=work(tid)
    w.setdefault('activity',[]).append({'role':'system','text':text,'ts':time.strftime('%Y-%m-%dT%H:%M:%S')})
    metadata.save(w)


def safe_file(base,relative):
    base=Path(base).resolve()
    p=base/relative
    if any(x.is_symlink() for x in [p,*p.parents] if x!=base) or not p.resolve().is_relative_to(base) or not p.is_file():
        raise ValueError('작업 폴더 안의 일반 파일만 전달할 수 있습니다: '+str(relative))
    if any(part in RUNTIME for part in Path(relative).parts):
        raise ValueError('실행 설정과 전달받은 자료는 다시 전달할 수 없습니다.')
    return p


def artifacts(w):
    base=Path(w['dir']).resolve(); result=[]
    if w.get('document'):
        p=Path(w['document']).resolve()
        if not p.is_relative_to(base):raise ValueError('작업 문서가 작업 폴더 밖에 있습니다.')
        for q in (p,p.with_suffix('.xlsx')):
            if q.is_file():result.append(str(q.relative_to(base)))
    if (base/'작업개요.json').is_file():result.append('작업개요.json')
    return result


def fingerprint(w):
    return {rel:hashlib.sha256(safe_file(w['dir'],rel).read_bytes()).hexdigest() for rel in artifacts(w)}


@execution.serialized
def fork(tid,title,purpose,scope,automatic,workspace,connected=True):
    source=work(tid)
    if execution.active(tid) or source.get('status')=='진행중':
        raise ValueError('실행이 끝난 뒤 포크하세요. 현재 파일과 대화를 함께 복사합니다.')
    title=str(title).strip();purpose=str(purpose).strip()
    if not title or len(title)>150 or not purpose or len(purpose)>8000:
        raise ValueError('작업 이름(150자 이내)과 새 작업의 목적(8,000자 이내)을 입력하세요.')
    scope=scope.strip() or default_scope()
    new='wt_'+time.strftime('%Y%m%d%H%M%S')+'_'+uuid.uuid4().hex[:8]
    base=Path(source['dir']).resolve()
    dest=Path(workspace).resolve()/'disclosure'/new
    if dest.is_relative_to(base):raise ValueError('원본 작업 안에는 포크를 만들 수 없습니다.')
    from core.agent_sessions import load
    prior=load(base,tid)
    files=[p for p in base.rglob('*') if not any(part in RUNTIME for part in p.relative_to(base).parts)]
    if any(p.is_symlink() for p in files):raise ValueError('연결 파일이 있어 포크할 수 없습니다. 실제 파일로 옮긴 뒤 다시 시도하세요.')
    stamps={str(p.relative_to(base)):(p.stat().st_size,p.stat().st_mtime_ns) for p in files if p.is_file()}
    created=time.strftime('%Y-%m-%dT%H:%M:%S')
    w={'tid':new,'title':title,'kind':'work','status':'작성중','created':created,'dir':str(dest),
       'fork':{'source':tid,'title':source['title'],'created':created,'purpose':purpose},
       'activity':[{'role':'system','text':f"{source['title']}에서 포크 · {purpose}",'ts':created}]}
    try:
        dest.mkdir(parents=True,exist_ok=False)
        for p in files:
            if not p.is_file():continue
            out=dest/p.relative_to(base);out.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,out)
        after={str(p.relative_to(base)):(p.stat().st_size,p.stat().st_mtime_ns) for p in base.rglob('*') if p.is_file() and not any(part in RUNTIME for part in p.relative_to(base).parts)}
        if after!=stamps or work(tid).get('document')!=source.get('document'):
            raise ValueError('복사 중 원본 파일이 변경됐습니다. 편집을 마친 뒤 다시 포크하세요.')
        if source.get('document'):
            rel=Path(source['document']).resolve().relative_to(base)
            w['document']=str(dest/rel)
        for k in ('form_code','agent_choice'):
            if k in source:w[k]=source[k]
        history=dest/'포크 기록';history.mkdir(exist_ok=True)
        snapshot={'source':tid,'created':created,'activity':source.get('activity',[]),
                  'checkpoint':prior.get('checkpoint',''),'purpose':purpose}
        (history/(new+'.json')).write_text(json.dumps(snapshot,ensure_ascii=False,indent=2),encoding='utf-8')
        w['fork']['context']='포크 기록/'+new+'.json'
        metadata.save(w)
        if connected:store.link(tid,new,scope,automatic)
    except Exception:
        if not (home()/'data'/'works'/(new+'.json')).exists():shutil.rmtree(dest,ignore_errors=True)
        raise
    note(tid,f"새 작업으로 포크: {title} ({new})")
    return {'ok':True,'tid':new,'dir':str(dest)}


def default_scope():
    return '요청 내용과 두 작업의 목적·문서 항목을 대조하여 함께 바꿀 항목을 자동으로 정합니다. 회사·기간·별도/연결 범위가 다른 수치는 대상 문서의 근거로 확인합니다. 개별 요청의 지정 범위를 우선합니다.'


def connect_tasks(tid,peer,scope,automatic):
    for key in (tid,peer):
        if work(key).get('archived'):raise ValueError('보관한 작업은 복원 후 연결하세요.')
    if len(scope)>4000:raise ValueError('공유 범위는 4,000자 이내로 입력하세요.')
    scope=scope.strip() or default_scope()
    store.link(tid,peer,scope,automatic)
    note(tid,'작업 연결: '+work(peer)['title']+' · '+scope)
    note(peer,'작업 연결: '+work(tid)['title']+' · '+scope)


def send(tid,peer,body,files=None,reply_to='',immediate=False):
    source,target=work(tid),work(peer)
    if source.get('archived') or target.get('archived'):raise ValueError('보관한 작업은 복원 후 전달하세요.')
    link=next((x for x in store.links(tid) if x['peer']==peer),None)
    if not link:raise ValueError('먼저 두 작업을 연결하세요.')
    body=str(body).strip()
    if not body or len(body)>12000:raise ValueError('전달 내용은 1~12,000자로 입력하세요.')
    incoming=dispatch_id()
    if not incoming and execution.active(tid):
        candidate=store.receiving(tid)
        if candidate and store.get(candidate)['run_id']==execution.current_id():incoming=candidate
    if incoming:
        parent=store.get(incoming)
        if peer!=parent['source']:raise ValueError('변경 반영 중에는 요청한 작업에만 답변할 수 있습니다.')
        reply_to=incoming
    if reply_to:
        parent=store.get(reply_to)
        if (parent['source'],parent['target'])!=(peer,tid):raise ValueError('답변 대상이 다릅니다.')
    if files is not None and (not isinstance(files,list) or any(not isinstance(x,str) for x in files)):
        raise ValueError('추가 자료는 상대 경로 배열로 입력하세요.')
    ident=uuid.uuid4().hex
    rels=list(dict.fromkeys(artifacts(source)+(files or [])))
    destination=Path(target['dir']).resolve()/'연결 자료'/ident
    if not destination.resolve().is_relative_to(Path(target['dir']).resolve()) or any(p.is_symlink() for p in [destination,*destination.parents]):
        raise ValueError('전달 자료 폴더의 연결 경로를 사용할 수 없습니다.')
    copied=[]
    source_stamps={rel:(safe_file(source['dir'],rel).stat().st_size,safe_file(source['dir'],rel).stat().st_mtime_ns) for rel in rels}
    try:
        for rel in rels:
            p=safe_file(source['dir'],rel)
            rel=str(p.resolve().relative_to(Path(source['dir']).resolve()))
            out=destination/rel;out.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,out)
            copied.append({'source_path':rel,'path':str(out.relative_to(Path(target['dir']).resolve())),
                           'sha256':hashlib.sha256(out.read_bytes()).hexdigest(),'bytes':out.stat().st_size})
        if source_stamps!={rel:(safe_file(source['dir'],rel).stat().st_size,safe_file(source['dir'],rel).stat().st_mtime_ns) for rel in rels}:
            raise ValueError('전달 중 원본 자료가 변경됐습니다. 편집 후 다시 전달하세요.')
        store.enqueue(tid,peer,body,copied,immediate,reply_to,ident)
    except Exception:
        shutil.rmtree(destination,ignore_errors=True)
        raise
    note(tid,('답변 전달: ' if reply_to else ('변경 전달(바로 반영): ' if immediate else '변경 전달(확인 후 반영): '))+target['title']+'\n'+body)
    note(peer,('연결 작업 답변: ' if reply_to else '연결 작업 요청: ')+source['title']+'\n'+body)
    execution.record('연결 작업에 전달: '+target['title'],'collaboration')
    return {'ok':True,'id':ident,'state':store.get(ident)['state']}


def context(w):
    lines=[]
    forked=w.get('fork')
    if forked:
        p=Path(w['dir'])/forked['context']
        snap=json.loads(p.read_text(encoding='utf-8'))
        activity=[x for x in snap.get('activity',[]) if x.get('role') in ('user','assistant')]
        from core.agent_sessions import load
        continued=bool(load(w['dir'],w['tid']))
        if continued:
            activity=[]
            snap['checkpoint']=''
        lines += ['[포크 작업] 원본: '+forked['title']+' · 새 목적: '+forked['purpose'],
                  '원본 대화 보존 파일: '+forked['context'],
                  '원본 폴더 경로는 과거 기록이다. 현재 작업 폴더의 사본만 수정한다.',
                  '[포크 당시 판단]\n'+str(snap.get('checkpoint',''))[-12000:],
                  '[이전 대화 발췌]\n'+json.dumps(activity[-6:],ensure_ascii=False)[-16000:]]
    ls=store.links(w['tid'])
    if ls:
        lines.append('[연결 작업]\n'+json.dumps([{'tid':x['peer'],'title':work(x['peer'])['title'],'scope':x['scope'],'automatic':bool(x['automatic'])} for x in ls],ensure_ascii=False))
        lines.append('work_messages로 전달/답변 이력을 조회하고 send_work_message로 연결된 에이전트에 요청할 수 있다.')
    return '\n'.join(lines)


def describe(tid,before=0):
    w=work(tid)
    page=store.messages(tid,before)
    for m in page['messages']:
        m['source_title']=work(m['source'])['title']
        target=work(m['target'])
        m['target_title']=target['title']
        if m['state']=='running':m['progress']=target.get('progress','')
    return {'fork':w.get('fork'), 'default_scope':default_scope(), 'links':[dict(x,title=work(x['peer'])['title'],archived=bool(work(x['peer']).get('archived'))) for x in store.links(tid)], **page}


def publish_changes(tid,summary,previous):
    w=work(tid)
    if dispatch_id() or fingerprint(w)==previous:return
    for link in store.links(tid):
        if not link['automatic']:continue
        with metadata.connect() as con:
            store.schema(con)
            run=con.execute('SELECT started FROM executions WHERE id=?',(execution.current_id(),)).fetchone()
            if run and con.execute("SELECT 1 FROM work_messages WHERE source=? AND target=? AND created>=? AND reply_to=''",(tid,link['peer'],run['started'])).fetchone():continue
        try:send(tid,link['peer'],'공유 범위: '+link['scope']+'\n완료한 수정 내용을 해당 문서에 맞게 검토하고 반영해 주세요.\n'+summary[:10000])
        except Exception as exc:note(tid,'연결 작업 전달 실패: '+str(exc))


def prompt(message):
    source=work(message['source']);target=work(message['target'])
    link=next((x for x in store.links(message['target']) if x['peer']==message['source']),None)
    if not link:raise ValueError('작업 연결이 해제됐습니다.')
    for f in message['files']:
        p=(Path(target['dir'])/f['path']).resolve()
        if not p.is_relative_to(Path(target['dir']).resolve()) or p.is_symlink() or hashlib.sha256(p.read_bytes()).hexdigest()!=f['sha256']:
            raise ValueError('전달 자료가 변경됐습니다. 원본 작업에서 다시 전달하세요.')
    return ('[연결 작업 변경 요청 '+message['id']+']\n보낸 작업: '+source['title']+'\n공유 범위: '+link['scope']+
            '\n요청 내용:\n'+message['body']+'\n사용자 반영 지시:\n'+message.get('instruction','')+'\n전달 당시 자료 사본:\n'+json.dumps(message['files'],ensure_ascii=False)+
            '\n현재 문서를 먼저 읽고 공유 범위에 해당하는 변경만 반영한다. 별도/연결 범위·기간·단위 차이를 확인하고 '
            '수치를 그대로 복사하지 않는다. 전달 이후의 현재 작업 수정사항을 보존한다. 원본/전달 사본은 수정하지 않는다. '
            '마지막 답변에 반영한 항목·미반영 항목·확인할 사항을 구분한다. 답변은 보낸 작업에 자동 전달된다.')


def tick(settings):
    from server.api.works import fire_work
    for row in store.pending():
        ident,target=row['id'],row['target']
        if execution.active(target):continue
        if row['state']=='running':
            with metadata.connect() as con:
                run=con.execute('SELECT state,error FROM executions WHERE id=?',(row['run_id'],)).fetchone()
            state=run['state'] if run else 'interrupted'
            if state in ('running','queued'):continue
            result=store.get(ident)['result']
            final='completed' if state=='finished' else ('cancelled' if state=='cancelled' else 'failed')
            if store.transition(ident,'running',final,result=result if final=='completed' else ((run['error'] if run else '') or '실행 중단. 현재 문서 확인 후 다시 요청하세요.')):
                if final=='completed':
                    try:send(target,row['source'],result[:12000] or '반영 실행 완료',reply_to=ident)
                    except Exception as exc:note(target,'연결 작업 답변 전달 실패: '+str(exc))
            continue
        w=work(target)
        if w.get('archived'):
            store.transition(ident,'queued','held',result='보관한 작업');continue
        if settings.runner!='local':
            store.transition(ident,'queued','held',result='환경설정에서 AI 에이전트를 켠 뒤 반영하세요.');continue
        if not store.transition(ident,'queued','running'):continue
        try:
            text=prompt(store.get(ident))
            token=_DISPATCH.set(ident)
            try:
                result=fire_work(SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(settings=settings))),target,
                             {'instructions':text,'label':'연결 작업 반영: '+work(row['source'])['title'],'role':'','no_rubric':True,
                              'engine':(w.get('agent_choice') or {}).get('engine',''),
                              'model':(w.get('agent_choice') or {}).get('model','')})
            finally:
                _DISPATCH.reset(token)
            store.transition(ident,'running','running',run_id=result['run_id'])
        except (execution.BusyError,) :store.transition(ident,'running','queued')
        except Exception as exc:
            if getattr(exc,'status_code',None)==409:
                store.transition(ident,'running','queued')
            else:store.transition(ident,'running','failed',result=str(getattr(exc,'detail',exc)))


def start(app):
    stop=threading.Event();root=home()
    def loop():
        with using_home(root):
            while not stop.wait(2):
                try:tick(app.state.settings)
                except Exception:
                    import logging
                    logging.getLogger(__name__).exception('연결 작업 전달 처리 실패')
    thread=threading.Thread(target=loop,daemon=True,name='kindart-work-links');thread.start()
    def shutdown():
        stop.set()
        thread.join(timeout=10)
    return shutdown

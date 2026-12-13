import json
import time
import uuid
from core.metadata import connect


def database():
    return connect()


def schema(con):
    con.execute("CREATE TABLE IF NOT EXISTS work_links(a TEXT,b TEXT,scope TEXT NOT NULL,automatic INTEGER NOT NULL, PRIMARY KEY(a,b))")
    con.execute("CREATE TABLE IF NOT EXISTS work_messages(id TEXT PRIMARY KEY,source TEXT NOT NULL,target TEXT NOT NULL,body TEXT NOT NULL,files TEXT NOT NULL,state TEXT NOT NULL,created REAL NOT NULL,run_id TEXT NOT NULL DEFAULT '',reply_to TEXT NOT NULL DEFAULT '',result TEXT NOT NULL DEFAULT '',instruction TEXT NOT NULL DEFAULT '')")
    con.execute("CREATE INDEX IF NOT EXISTS work_messages_target ON work_messages(target,created)")
    con.commit()


def links(tid):
    with database() as con:
        schema(con)
        return [dict(r, peer=r['b'] if r['a']==tid else r['a']) for r in con.execute('SELECT * FROM work_links WHERE a=? OR b=? ORDER BY a,b',(tid,tid))]


def link(a,b,scope,automatic):
    if a==b or not scope.strip():
        raise ValueError('다른 작업과 공유할 범위를 입력하세요.')
    with database() as con:
        schema(con)
        con.execute('BEGIN IMMEDIATE')
        con.execute('INSERT OR REPLACE INTO work_links VALUES(?,?,?,?)',(*sorted((a,b)),scope.strip(),int(automatic)))


def unlink(a,b):
    with database() as con:
        schema(con)
        con.execute('BEGIN IMMEDIATE')
        con.execute('DELETE FROM work_links WHERE a=? AND b=?',sorted((a,b)))
        con.execute("UPDATE work_messages SET state='held',result='작업 연결 해제' WHERE ((source=? AND target=?) OR (source=? AND target=?)) AND state='queued'",(a,b,b,a))


def messages(tid,before=0):
    with database() as con:
        schema(con)
        rows=[dict(r) for r in con.execute('SELECT * FROM work_messages WHERE (source=? OR target=?) AND created<? ORDER BY created DESC LIMIT 30',(tid,tid,before or time.time()+1))]
    for r in rows:r['files']=json.loads(r['files'])
    return {'messages':rows,'before':rows[-1]['created'] if len(rows)==30 else 0}


def get(ident):
    with database() as con:
        schema(con)
        row=con.execute('SELECT * FROM work_messages WHERE id=?',(ident,)).fetchone()
    if not row:raise ValueError('전달 내역을 찾을 수 없습니다.')
    out=dict(row);out['files']=json.loads(out['files']);return out


def enqueue(source,target,body,files,immediate=False,reply_to='',ident=None):
    ident=ident or uuid.uuid4().hex
    with database() as con:
        schema(con)
        con.execute('BEGIN IMMEDIATE')
        if not con.execute('SELECT 1 FROM work_links WHERE a=? AND b=?',sorted((source,target))).fetchone():
            raise ValueError('먼저 두 작업을 연결하세요.')
        con.execute('INSERT INTO work_messages(id,source,target,body,files,state,created,reply_to) VALUES(?,?,?,?,?,?,?,?)',
            (ident,source,target,body,json.dumps(files,ensure_ascii=False),'replied' if reply_to else ('queued' if immediate else 'held'),time.time(),reply_to))
    return ident


def transition(ident,old,new,**values):
    if set(values)-{'result','run_id','instruction'}:raise ValueError('잘못된 전달 상태')
    with database() as con:
        schema(con)
        cols=','.join(['state=?']+[k+'=?' for k in values])
        return con.execute('UPDATE work_messages SET '+cols+' WHERE id=? AND state=?',[new,*values.values(),ident,old]).rowcount==1


def pending():
    with database() as con:
        schema(con)
        return [dict(r) for r in con.execute("SELECT * FROM work_messages WHERE state IN ('queued','running') ORDER BY created")]


def receiving(tid):
    with database() as con:
        schema(con)
        r=con.execute("SELECT id FROM work_messages WHERE target=? AND state='running' ORDER BY created DESC LIMIT 1",(tid,)).fetchone()
        return r['id'] if r else ''

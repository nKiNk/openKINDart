from fastapi import APIRouter, Body, HTTPException, Request
from core import execution, work_collaboration as store
from server import work_collaboration as service

router=APIRouter(prefix='/api/works',tags=['work-links'])


def checked(fn,*args,**kwargs):
    try:return fn(*args,**kwargs)
    except (ValueError,FileNotFoundError) as exc:raise HTTPException(400,str(exc)) from exc


@router.post('/{tid}/fork')
def fork(request:Request,tid:str,payload:dict=Body(...)):
    return checked(service.fork,tid,str(payload.get('title') or ''),str(payload.get('purpose') or ''),
                   str(payload.get('scope') or ''),bool(payload.get('automatic',False)),request.app.state.settings.workspace,bool(payload.get('connected',True)))


@router.get('/{tid}/links')
def links(tid:str,before:float=0):return checked(service.describe,tid,before)


@router.post('/{tid}/links')
def link(tid:str,payload:dict=Body(...)):
    checked(service.connect_tasks,tid,str(payload.get('peer') or ''),str(payload.get('scope') or ''),bool(payload.get('automatic',False)))
    return {'ok':True}


@router.delete('/{tid}/links/{peer}')
def unlink(tid:str,peer:str):
    checked(service.work,tid);checked(service.work,peer)
    store.unlink(tid,peer)
    service.note(tid,'작업 연결 해제: '+service.work(peer)['title'])
    return {'ok':True}


@router.post('/{tid}/messages')
def send(tid:str,payload:dict=Body(...)):
    if execution.active(tid):
        raise HTTPException(409,'실행이 끝난 뒤 현재 자료를 전달하세요.')
    return checked(service.send,tid,str(payload.get('peer') or ''),str(payload.get('text') or ''),immediate=payload.get('mode')=='immediate')


@router.post('/{tid}/messages/{ident}/{action}')
def action(tid:str,ident:str,action:str,payload:dict=Body(default={})):
    m=checked(store.get,ident)
    if m['target']!=tid:raise HTTPException(404,'이 작업에 도착한 요청이 아닙니다.')
    if action in ('apply','revise') and m['state']=='held':
        instruction=str(payload.get('instructions') or '').strip()
        if action=='revise' and (not instruction or len(instruction)>8000):
            raise HTTPException(400,'추가 지시를 1~8,000자로 입력하세요.')
        checked(service.prompt,m)
        if not store.transition(ident,'held','queued',instruction=instruction):raise HTTPException(409,'전달 상태가 바뀌었습니다.')
    elif action=='dismiss' and m['state'] in ('held','queued'):
        if not store.transition(ident,m['state'],'dismissed',result='사용자가 반영하지 않음'):raise HTTPException(409,'이미 실행 중입니다.')
    else:raise HTTPException(409,'현재 상태에서는 처리할 수 없습니다.')
    service.note(tid,{'apply':'연결 변경 바로 반영','revise':'연결 변경 수정 후 반영','dismiss':'연결 변경 거부'}[action]+('\n'+instruction if action=='revise' else ''))
    return {'ok':True}

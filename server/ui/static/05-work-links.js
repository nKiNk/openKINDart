function workLinkStatus(text,error=false){const n=el('wkLinkStatus');if(n){n.textContent=text;n.className='status'+(error?' err':'');}}
async function workLinkCall(url,body,method='POST'){
  const r=await fetch(url,{method,headers:{'Content-Type':'application/json'},...(body?{body:JSON.stringify(body)}:{})});
  const d=await r.json();if(!r.ok)throw Error(d.detail||'처리하지 못했습니다.');return d;
}
function initWorkLinks(d){
  const host=el('wkLinks');if(!host)return;
  host.innerHTML='<summary>포크·연결 작업</summary><div class="work-links-body">'
    +'<div id="wkForkOrigin"></div><div id="wkLinkedPeers"></div>'
    +'<details><summary>새 작업으로 포크</summary><div class="work-links-form">'
    +'<label>새 작업 이름<input id="wkForkTitle" maxlength="150"></label>'
    +'<label>새 작업의 목적<textarea id="wkForkPurpose" rows="3" maxlength="8000" placeholder="예: 별도재무제표를 참고해 연결재무제표 작성"></textarea></label>'
    +'<label class="work-link-choice"><input id="wkForkConnect" type="checkbox" checked>원본과 변경 공유 (해제하면 공유하지 않음)</label>'
    +'<label>공유 범위 (자동 지정·수정 가능)<textarea id="wkForkScope" rows="2" maxlength="4000" placeholder="예: 회사 개요·회계정책. 별도·연결 금액은 각각 확인"></textarea></label>'
    +'<label class="work-link-choice"><input id="wkForkAuto" type="checkbox" checked>수정 완료 시 연결 작업에 변경 요청 전달</label>'
    +'<p class="muted">문서·엑셀·자료·대화 맥락 복사 · 이후 파일과 실행은 작업별로 분리</p>'
    +'<button type="button" id="wkForkSubmit" onclick="forkDocumentWork(this)">포크 만들기</button></div></details>'
    +'<details><summary>기존 작업 연결</summary><div class="work-links-form">'
    +'<label>작업 검색<input id="wkLinkSearch" type="search" oninput="filterWorkLinkChoices()"></label>'
    +'<label>연결할 작업<select id="wkLinkPeer"></select></label>'
    +'<label>공유 범위 (자동 지정·수정 가능)<textarea id="wkLinkScope" rows="2" maxlength="4000"></textarea></label>'
    +'<label class="work-link-choice"><input id="wkLinkAuto" type="checkbox" checked>수정 완료 시 연결 작업에 변경 요청 전달</label>'
    +'<button type="button" onclick="connectDocumentWork(this)">작업 연결</button></div></details>'
    +'<div id="wkLinkStatus" role="status"></div><div id="wkMessages"></div><button type="button" id="wkMessagesMore" hidden>이전 전달 내역</button></div>';
  el('wkForkTitle').value=d.title+' (포크)';
  el('wkForkConnect').onchange=()=>{const off=!el('wkForkConnect').checked;el('wkForkScope').disabled=off;el('wkForkAuto').disabled=off;};
  if(d.fork){const a=document.createElement('a');a.href='?p=works&tid='+encodeURIComponent(d.fork.source);a.textContent='원본 작업: '+d.fork.title;a.onclick=e=>{e.preventDefault();openWork(d.fork.source);};el('wkForkOrigin').append(a);}
  const tid=d.tid;
  ['wkForkTitle','wkForkPurpose','wkForkScope','wkLinkSearch','wkLinkScope'].forEach(id=>{
    const n=el(id),key='work-links:'+tid+':'+id;try{if(localStorage.getItem(key)!==null)n.value=localStorage.getItem(key);}catch(e){}
    n.addEventListener('input',()=>{try{localStorage.setItem(key,n.value);}catch(e){}});
  });
  el('wkForkSubmit').disabled=d.status==='진행중';
  fetch('/api/works').then(r=>r.json()).then(data=>{if(WK.tid!==tid)return;host.workChoices=(data.works||[]).filter(x=>x.tid!==tid&&x.kind!=='research');filterWorkLinkChoices();}).catch(e=>workLinkStatus(e.message,true));
  loadWorkLinks(tid);
}
function filterWorkLinkChoices(){
  const select=el('wkLinkPeer');if(!select)return;const value=select.value,q=el('wkLinkSearch').value.toLowerCase();select.replaceChildren();
  for(const w of el('wkLinks').workChoices||[]){if(!w.title.toLowerCase().includes(q))continue;select.add(new Option(w.title,w.tid));}if([...select.options].some(x=>x.value===value))select.value=value;
}
async function loadWorkLinks(tid,before=0){
  if(WK.tid!==tid||!el('wkLinkedPeers'))return;
  try{
    const r=await fetch('/api/works/'+tid+'/links?before='+before),d=await r.json();if(!r.ok)throw Error(d.detail||'연결 내역 확인 실패');
    if(WK.tid!==tid)return;
    if(!before){
      for(const id of ['wkForkScope','wkLinkScope']){const n=el(id);if(n&&!n.value&&!n.dataset.scopeSet){n.value=d.default_scope;n.dataset.scopeSet='1';}}
      const holder=el('wkLinkedPeers'),signature=JSON.stringify(d.links);
      if(holder.linkSignature!==signature){holder.linkSignature=signature;holder.replaceChildren();
        for(const link of d.links){
          const row=document.createElement('div');row.className='work-linked-peer';const a=document.createElement('a');a.href='?p=works&tid='+encodeURIComponent(link.peer);a.textContent=link.title;a.onclick=e=>{e.preventDefault();openWork(link.peer);};row.append(a);
          const detail=document.createElement('span');detail.textContent=(link.automatic?'변경 요청 자동 전달':'직접 전달')+' · '+link.scope;row.append(detail);
          const button=document.createElement('button');button.type='button';button.textContent='연결 해제';button.onclick=async()=>{button.disabled=true;try{await workLinkCall('/api/works/'+tid+'/links/'+encodeURIComponent(link.peer),null,'DELETE');await loadWorkLinks(tid);}catch(e){workLinkStatus(e.message,true);button.disabled=false;}};row.append(button);holder.append(row);
        }
        if(!d.links.length)holder.textContent='연결된 작업 없음 · 포크하거나 기존 작업을 연결하세요.';
      }
    }
    const box=el('wkMessages');if(!before&&box.messageSignature===JSON.stringify(d.messages))return;
    if(!before)box.messageSignature=JSON.stringify(d.messages);
    let previous=null;
    const states={queued:'대기 중',held:'선택 필요',running:'반영 중',completed:'실행 완료',failed:'실행 실패',cancelled:'중단됨',dismissed:'거부됨',replied:'답변'};
    for(const m of d.messages){
      const existing=[...box.children].find(x=>x.dataset.messageId===m.id);
      const messageSignature=JSON.stringify(m);
      if(existing?.messageSignature===messageSignature){previous=existing;continue;}
      const item=document.createElement('details'),heading=document.createElement('summary');item.dataset.messageId=m.id;item.messageSignature=messageSignature;item.open=existing?.open||false;heading.textContent=(m.source===tid?'보낸 내용 · '+m.target_title:'받은 내용 · '+m.source_title)+' · '+(states[m.state]||m.state)+' · '+new Date(m.created*1000).toLocaleString();item.append(heading);
      const text=document.createElement('p');text.className='work-message-text';text.textContent=m.body;item.append(text);
      if(m.progress){const progress=document.createElement('p');progress.className='muted';progress.textContent=m.progress;item.append(progress);}
      if(m.result){const result=document.createElement('p');result.className='work-message-text muted';result.textContent=m.result;item.append(result);}
      for(const f of m.files){const a=document.createElement('a');a.href='/api/works/'+encodeURIComponent(m.target)+'/files/'+f.path.split('/').map(encodeURIComponent).join('/');a.target='_blank';a.rel='noopener';a.textContent=f.source_path;item.append(a,document.createTextNode(' '));}
      if(m.target===tid&&['held','queued'].includes(m.state)){
        const actions=document.createElement('div');actions.className='work-linked-peer';
        const edit=document.createElement('div');edit.className='work-links-form';edit.hidden=true;
        const label=document.createElement('label');label.textContent='추가 지시';
        const input=document.createElement('textarea');input.rows=3;input.maxLength=8000;input.placeholder='반영할 범위와 바꿀 내용을 입력하세요 (Ctrl/⌘+Enter: 전송)';
        const draftKey='work-message-revise:'+m.id;try{input.value=localStorage.getItem(draftKey)||'';}catch(e){}
        input.oninput=()=>{try{localStorage.setItem(draftKey,input.value);}catch(e){}};label.append(input);edit.append(label);
        const submit=document.createElement('button');submit.type='button';submit.textContent='지시대로 반영';edit.append(submit);
        const act=async(action,btn)=>{btn.disabled=true;try{await workLinkCall('/api/works/'+tid+'/messages/'+m.id+'/'+action,{instructions:input.value});localStorage.removeItem(draftKey);await loadWorkLinks(tid);}catch(e){workLinkStatus(e.message,true);btn.disabled=false;}};
        submit.onclick=()=>act('revise',submit);
        input.onkeydown=e=>{if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)&&!e.isComposing&&e.keyCode!==229){e.preventDefault();if(!submit.disabled)act('revise',submit);}};
        for(const action of (m.state==='held'?['apply','dismiss','revise']:['dismiss'])){
          const btn=document.createElement('button');btn.type='button';btn.textContent={apply:'바로 반영',dismiss:'거부',revise:'수정 후 반영'}[action];
          btn.onclick=()=>{if(action==='revise'){edit.hidden=false;input.focus();}else act(action,btn);};actions.append(btn);
        }
        item.append(actions,edit);
      }
      if(existing)existing.replaceWith(item);else if(before)box.append(item);else box.insertBefore(item,previous?previous.nextSibling:box.firstChild);
      previous=item;
    }
    if(!before){const wr=await fetch('/api/works/'+tid);if(wr.ok&&WK.tid===tid)await refreshWork(tid,await wr.json());}
    const more=el('wkMessagesMore');if(before||!more.dataset.cursor){more.dataset.cursor=String(d.before||0);more.hidden=!d.before;more.onclick=()=>loadWorkLinks(tid,Number(more.dataset.cursor));}
  }catch(e){if(WK.tid===tid)workLinkStatus(e.message,true);}
}
async function forkDocumentWork(btn){
  const tid=WK.tid;btn.disabled=true;workLinkStatus('파일과 대화 복사 중…');
  try{const d=await workLinkCall('/api/works/'+tid+'/fork',{title:el('wkForkTitle').value,purpose:el('wkForkPurpose').value,scope:el('wkForkScope').value,automatic:el('wkForkAuto').checked,connected:el('wkForkConnect').checked});await openWork(d.tid);}catch(e){workLinkStatus(e.message,true);}finally{btn.disabled=false;}
}
async function connectDocumentWork(btn){
  const tid=WK.tid;btn.disabled=true;
  try{await workLinkCall('/api/works/'+tid+'/links',{peer:el('wkLinkPeer').value,scope:el('wkLinkScope').value,automatic:el('wkLinkAuto').checked});workLinkStatus('작업 연결 완료');await loadWorkLinks(tid);}catch(e){workLinkStatus(e.message,true);}finally{btn.disabled=false;}
}
setInterval(()=>{if(WK.tid&&el('wkLinks')&&document.querySelector('.panel.on')?.dataset.panel==='works')loadWorkLinks(WK.tid);},3000);

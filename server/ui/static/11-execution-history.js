async function loadExecutionHistory(tid, host, query=''){
  if(!host) return;
  if(host.dataset.tid!==tid){ host.dataset.tid=tid; host.historyRuns=new Map(); host.historyBefore=0; host.historyPaged=false; host.runIds=new Set(); host.dataset.sig=''; }
  const seq=(host.historySeq||0)+1; host.historySeq=seq;
  try{
    const r=await fetch('/api/works/'+encodeURIComponent(tid)+'/history'+query);
    const d=await r.json(); if(!r.ok) throw new Error(d.detail||'이력 조회 실패');
    if(host.dataset.tid!==tid || host.historySeq!==seq) return;
    for(const run of d.runs||[]){
      const prior=host.historyRuns.get(run.id);
      const events=new Map((prior?.events||[]).map(e=>[e.id,e]));
      for(const event of run.events) events.set(event.id,event);
      host.historyRuns.set(run.id,{...run,events:[...events.values()].sort((a,b)=>a.id-b.id),
        before_event:prior && !query.includes('before_event=') ? prior.before_event : run.before_event});
    }
    if(query.startsWith('?before=')) host.historyPaged=true;
    if(!query.includes('run_id=') && (!host.historyPaged || query.startsWith('?before='))) host.historyBefore=d.before;
    renderExecutionHistory(host,tid);
    revealExecutionHistory(host);
    clearTimeout(host.historyTimer);
    if((d.runs||[]).some(r=>['queued','running'].includes(r.state))) host.historyTimer=setTimeout(()=>{ if(host.isConnected&&host.getClientRects().length&&host.dataset.tid===tid) loadExecutionHistory(tid,host); },2000);
  }catch(e){
    if(host.dataset.tid===tid && host.historySeq===seq && !host.historyRuns.size) { renderExecutionHistory(host,tid); const note=document.createElement('p'); note.className='status err'; note.textContent='진행 내역을 불러오지 못했습니다. '+e.message; host.appendChild(note); }
  }
}
function revealExecutionHistory(host){
  const target=host.historyReveal;
  if(!target || target.tid!==host.dataset.tid) return;
  const run=[...host.querySelectorAll('article[data-run]')].find(n=>n.dataset.run===target.id);
  if(!run) return;
  run.querySelector('.run-heading')?.focus({preventScroll:true});
  run.scrollIntoView({block:'nearest',behavior:'instant'});
  host.historyReveal=null;
}
function historyTimeline(activity,runs){
  const stamp=a=>Number.isFinite(Date.parse(a.ts))?Date.parse(a.ts)/1000:0;
  let requestTime=0;
  const messages=activity.map((a,i)=>{
    const time=stamp(a); if(a.role==='user')requestTime=time;
    const run=a.role!=='user'&&runs.filter(r=>r.started>=requestTime && Math.floor(r.started)<=time && time<=(r.ended||Infinity)+1).sort((a,b)=>b.started-a.started)[0];
    return {type:'message',time:run?Math.max(time,run.started+0.001):time,order:i,item:a};
  });
  return messages.filter(m=>!(m.item.role==='system' && /^에이전트 실행:/.test(m.item.text||'') && runs.some(r=>Math.abs(r.started-m.time)<5)))
    .concat(runs.map(r=>({type:'run',time:r.started,order:activity.length,item:r})))
    .sort((a,b)=>a.time-b.time||a.order-b.order);
}
const STREAM_LIVE_SHOWN=3;
function streamRows(events,finalText){
  const rows=[],tools=new Map();
  for(const e of events){
    if(e.kind==='tool_activity'){
      let t;try{t=JSON.parse(e.text);}catch{continue;}
      const key=t.id||String(e.id),prior=tools.get(key);
      if(prior){prior.tool={...prior.tool,...t,name:t.name==='도구'?prior.tool.name:t.name,label:t.name==='도구'?prior.tool.label:t.label,input:t.input==='{}'?prior.tool.input:t.input};}
      else{const row={event:e,tool:t};tools.set(key,row);rows.push(row);}
    }else if(e.kind==='commentary' && e.text!==finalText){rows.push({event:e});}
    else if(e.kind==='progress' && !/^(도구 실행:|답변 수신:|명령 |도구 완료:|도구 실행 중:|에이전트 응답 시작|\[\d+단계\])/.test(e.text)){rows.push({event:e});}
  }
  return rows;
}
function groupStreamRows(rows){
  const out=[];
  for(const row of rows){
    const t=row.tool,last=out.at(-1);
    const name=t&&(t.label||t.name);
    if(t&&t.state==='finished'&&last&&last.group&&last.name===name){last.items.push(row);continue;}
    out.push(t&&t.state==='finished'?{group:true,name,items:[row]}:row);
  }
  return out;
}
function streamRowHtml(row,run,opened){
  const body=t=>'<b>실행 내용</b><pre>'+esc(t.input||'')+'</pre>'+(t.output?'<b>실행 결과</b><pre>'+esc(t.output)+'</pre>':'');
  const labels={running:'실행 중',finished:'완료',failed:'실패'};
  if(row.group&&row.items.length>1){
    const key=run.id+'-'+row.items[0].event.id;
    return '<details class="agent-tool" data-tools="'+esc(key)+'" '+(opened.has(key)?'open':'')+'><summary><span>'+esc(row.name)+' '+row.items.length+'회</span><small>'+esc(row.items[0].tool.name)+' · 완료</small></summary><div>'+row.items.map(r=>body(r.tool)).join('<hr>')+'</div></details>';
  }
  const {event:e,tool:t}=row.group?row.items[0]:row;
  if(!t)return '<div class="agent-commentary">'+renderMarkdown(e.text)+'</div>';
  const key=run.id+'-'+e.id;
  return '<details class="agent-tool'+(t.state==='failed'?' failed':'')+'" data-tools="'+esc(key)+'" '+(opened.has(key)?'open':'')+'><summary><span>'+esc(t.label||t.name)+'</span><small>'+esc(t.name)+' · '+esc(labels[t.state]||t.state)+'</small></summary><div>'+body(t)+'</div></details>';
}
function executionStream(events,run,opened,finalText){
  return groupStreamRows(streamRows(events,finalText)).map(row=>streamRowHtml(row,run,opened)).join('');
}
function executionStreamFolded(events,run,opened,finalText,live){
  const rows=streamRows(events,finalText);
  const failed=row=>row.tool&&row.tool.state==='failed';
  const html=list=>groupStreamRows(list).map(row=>streamRowHtml(row,run,opened)).join('');
  const tools=rows.filter(row=>row.tool).length;
  const fold=(key,label,list)=>'<details class="agent-stream-fold" data-tools="'+esc(key)+'" '+(opened.has(key)?'open':'')+'><summary>'+label+'</summary><div class="agent-stream">'+html(list)+'</div></details>';
  if(!live){
    if(!rows.length)return '';
    const label='수행 내역 · '+(tools?'도구 '+tools+'회':rows.length+'개')+(run.before_event?' 이상':'');
    return fold('stream-'+run.id,label,rows)+html(rows.filter(failed));
  }
  const cut=Math.max(0,rows.length-STREAM_LIVE_SHOWN),earlier=rows.slice(0,cut);
  return (earlier.length?fold('earlier-'+run.id,'앞선 활동 '+earlier.length+'개 보기',earlier)+html(earlier.filter(failed)):'')+html(rows.slice(cut));
}
function copyButtonHtml(key){
  return '<button type="button" class="text-link copy-msg" data-copy="'+esc(key)+'" aria-label="답변 복사" title="답변 원문을 복사합니다">복사</button>';
}
async function copyMessageText(btn,text){
  let ok=false;
  try{ if(navigator.clipboard&&window.isSecureContext){ await navigator.clipboard.writeText(text); ok=true; } }catch(e){}
  if(!ok){
    const ta=document.createElement('textarea'); ta.value=text; ta.setAttribute('readonly',''); ta.style.cssText='position:fixed;left:-9999px;top:0';
    document.body.appendChild(ta); ta.select(); try{ ok=document.execCommand('copy'); }catch(e){} ta.remove();
  }
  const prev=btn.textContent; btn.textContent=ok?'복사됨':'복사 실패'; btn.disabled=true;
  setTimeout(()=>{ btn.textContent=prev; btn.disabled=false; },1500);
}
function renderExecutionHistory(host,tid){
  const runs=[...(host.historyRuns?.values()||[])];
  const activity=host.historyActivity||[];
  const sig=JSON.stringify([runs,activity]);
  if(host.dataset.sig===sig)return;
  const active=document.activeElement;
  const focusRun=host.contains(active)?active.closest('[data-run]')?.dataset.run:null;
  const focusTool=host.contains(active)?active.closest('details[data-tools]')?.dataset.tools:null;
  const focusKind=active?.tagName==='SUMMARY'?'summary':active?.classList.contains('run-heading')?'.run-heading':null;
  const opened=new Set([...host.querySelectorAll('details[open][data-tools]')].map(n=>n.dataset.tools));
  const scroller=host.closest('.research-conversation')||host;
  const scroll=scroller.scrollTop;
  const anchor=[...host.children].find(n=>n.getBoundingClientRect().bottom>scroller.getBoundingClientRect().top);
  const anchorKey=anchor?.dataset.key,anchorTop=anchor?.getBoundingClientRect().top;
  const editing=[...host.querySelectorAll('.rb-edit:not([hidden])')].map(n=>[n.dataset.i,n.querySelector('textarea').value]);
  const labels={queued:'대기',running:'진행 중',finished:'완료',failed:'실패',cancelled:'중단',interrupted:'실행 끊김'};
  const stamp=n=>new Date(n*1000).toLocaleString('ko-KR',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit'});
  const copyTexts=new Map();
  host.innerHTML=historyTimeline(activity,runs).map(row=>{
    if(row.type==='message' && (row.item.role==='rubric' || row.item.role==='grade')){
      return rubricCardHtml(row.item,row.order,tid,stamp(row.time));
    }
    if(row.type==='message'){
      const a=row.item,role=a.role==='user'?'request':a.role==='assistant'?'answer':'notice';
      if(role==='answer') copyTexts.set('m'+row.order,String(a.text||''));
      return '<article data-key="m'+row.order+'" class="research-message '+role+'"><header><b>'+({request:'요청',answer:'답변',notice:'안내'}[role])+'</b><span class="msg-tools"><time>'+esc(stamp(row.time))+'</time>'+(role==='answer'?copyButtonHtml('m'+row.order):'')+'</span></header><div>'+renderMarkdown(String(a.text||''),{tid,dir:''})+'</div></article>';
    }
    const run=row.item,live=['queued','running'].includes(run.state),events=run.events||[];
    const latest=events.filter(e=>!['answer','tool_activity','commentary'].includes(e.kind)).at(-1);
    const structured=events.some(e=>['tool_activity','commentary'].includes(e.kind));
    const answer=events.filter(e=>e.kind==='answer').at(-1);
    if(answer) copyTexts.set('r'+run.id,String(answer.text||''));
    const hasFinal=activity.some(a=>a.role==='assistant' && Date.parse(a.ts)/1000>=Math.floor(run.started) && Date.parse(a.ts)/1000<=(run.ended||Infinity)+1);
    const details=events.map(e=>'<li class="event-'+esc(e.kind)+'"><time>'+esc(stamp(e.ts))+'</time>'+(e.kind==='answer'?'<div>'+renderMarkdown(e.text,{tid,dir:''})+'</div>':'<span>'+esc(e.text)+'</span>')+'</li>').join('');
    return '<article class="conversation-run" data-key="r'+esc(run.id)+'" data-run="'+esc(run.id)+'">'
      +'<div class="run-heading" tabindex="-1"><span class="run-state '+esc(run.state)+'">'+esc(labels[run.state]||run.state)+'</span><time>'+esc(stamp(run.started))+'</time><span class="muted">'+Math.max(0,Math.round(((live?Date.now()/1000:run.ended)||run.started)-run.started))+'초</span></div>'
      +(live&&latest&&!structured?'<p class="run-latest" role="status">'+esc(latest.text)+'</p>':'')
      +(run.error?'<p class="status err">'+esc(run.error)+'</p>':'')
      +(run.state==='interrupted'?'<p class="status err">실행이 끊겼습니다. 저장된 결과를 확인한 뒤 다시 요청하세요.</p>':'')
      +(structured?'<div class="agent-stream">'+(run.before_event?'<button type="button" class="history-earlier" data-run="'+esc(run.id)+'" data-before="'+run.before_event+'">앞선 활동 보기</button>':'')+executionStreamFolded(events,run,opened,answer?.text||activity.find(a=>a.role==='assistant'&&Date.parse(a.ts)/1000>=Math.floor(run.started)&&Date.parse(a.ts)/1000<=(run.ended||Infinity)+1)?.text,live)+'</div>':
        '<details data-tools="'+esc(run.id)+'" '+(opened.has(run.id)?'open':'')+'><summary>수행 내역 · '+events.length+(run.before_event?'개 이상':'개')+'</summary>'
        +(run.before_event?'<button type="button" class="history-earlier" data-run="'+esc(run.id)+'" data-before="'+run.before_event+'">앞선 활동 보기</button>':'')
        +'<ol class="execution-events">'+details+'</ol></details>')
      +(!live&&!hasFinal&&answer?'<div class="research-message answer"><header><b>답변</b><span class="msg-tools">'+copyButtonHtml('r'+run.id)+'</span></header>'+renderMarkdown(answer.text,{tid,dir:''})+'</div>':'')+'</article>';
  }).join('')||'<p class="empty-note">요청을 보내면 진행 과정과 답변이 여기에 표시됩니다.</p>';
  host.dataset.sig=sig;
  host.copyTexts=copyTexts;
  host.querySelectorAll('.copy-msg').forEach(btn=>btn.onclick=()=>copyMessageText(btn,copyTexts.get(btn.dataset.copy)||''));
  host.querySelectorAll('.history-earlier').forEach(btn=>btn.onclick=()=>loadExecutionHistory(tid,host,'?run_id='+encodeURIComponent(btn.dataset.run)+'&before_event='+btn.dataset.before));
  host.querySelectorAll('[data-rb]').forEach(btn=>btn.onclick=()=>{ if(typeof rubricAction==='function') rubricAction(btn,tid,host); });
  for(const [i,v] of editing){ const n=host.querySelector('.rb-edit[data-i="'+i+'"]'); if(n){ n.hidden=false; n.querySelector('textarea').value=v; } }
  if(host.historyBefore){
    const more=document.createElement('button');more.type='button';more.textContent='이전 실행 더 보기';
    more.onclick=()=>loadExecutionHistory(tid,host,'?before='+host.historyBefore);host.prepend(more);
  }
  if(host.id==='wkHistory')linkWorkLocations(host);
  if(focusTool)[...host.querySelectorAll('details[data-tools]')].find(n=>n.dataset.tools===focusTool)?.querySelector('summary')?.focus({preventScroll:true});
  else if(focusRun&&focusKind)[...host.querySelectorAll('article[data-run]')].find(n=>n.dataset.run===focusRun)?.querySelector(focusKind)?.focus({preventScroll:true});
  const restored=anchorKey&&[...host.children].find(n=>n.dataset.key===anchorKey);
  scroller.scrollTop=restored?scroll+restored.getBoundingClientRect().top-anchorTop:scroll;
  syncJump(scroller.id);
}

const JUMP_SLACK=40;
const JUMP_BUTTONS={wkHistory:'wkJumpLatest',rsConversation:'rsJumpLatest'};
function syncJump(scrollerId){
  const box=el(scrollerId),btn=el(JUMP_BUTTONS[scrollerId]);
  if(!box||!btn) return;
  btn.hidden=box.scrollHeight-box.scrollTop-box.clientHeight<=JUMP_SLACK;
}
function jumpLatest(scrollerId){
  const box=el(scrollerId);
  if(!box) return;
  box.scrollTop=box.scrollHeight;
  syncJump(scrollerId);
}
function bindJump(scrollerId){
  const box=el(scrollerId);
  if(!box) return;
  if(!box.jumpBound){
    box.jumpBound=true;
    box.addEventListener('scroll',()=>syncJump(scrollerId),{passive:true});
    if(typeof ResizeObserver==='function'){const size=new ResizeObserver(()=>{if(!box.isConnected){size.disconnect();return}syncJump(scrollerId);});size.observe(box);for(const child of box.children)size.observe(child);}
  }
  syncJump(scrollerId);
}

function rubricCardHtml(a,order,tid,when){
  const list=(a.role==='rubric'?(a.rubric||[]):((a.grade||{}).rows||[]));
  const rows=list.map(it=>'<li class="rb-item'+(a.role==='grade'?(it.met?' met':' unmet'):'')+'">'
    +(a.role==='grade'?'<span class="rb-mark">'+(it.met?icon('check'):icon('close'))+'</span>':'')
    +'<span class="rb-tag">'+(it.must?'필수':'가점')+'</span><span class="rb-text">'+esc(it.text)+'</span>'
    +(a.role==='grade'&&it.why?'<small class="rb-why">'+esc(it.why)+'</small>':'')+'</li>').join('');
  let head, btns='';
  if(a.role==='rubric'){
    head='완료 기준 · '+({draft:'확인 필요',used:'확인함',auto:'초안으로 채점'}[a.state]||'채점 안 함');
    if(a.state==='draft') btns='<div class="rb-actions">'
      +'<button type="button" class="pri" data-rb="confirm" data-i="'+order+'">이 기준 확인</button>'
      +'<button type="button" data-rb="edit" data-i="'+order+'">고치기</button>'
      +'<button type="button" data-rb="skip" data-i="'+order+'">채점 안 함</button></div>'
      +'<div class="rb-edit" data-i="'+order+'" hidden><textarea rows="6" aria-label="완료 기준 고치기">'
      +esc(list.map(it=>(it.must?'필수: ':'가점: ')+it.text).join('\n'))+'</textarea>'
      +'<button type="button" class="pri" data-rb="save-edit" data-i="'+order+'">고친 기준 저장</button></div>';
  }else{
    const g=a.grade||{};
    head='채점 '+(g.score??'-')+'점 · '+(g.passed?'통과':'미달');
    if(!g.passed && a.state==='open') btns='<div class="rb-actions">'
      +'<button type="button" class="pri" data-rb="retry" data-i="'+order+'">다시 하기</button>'
      +'<button type="button" data-rb="logs" data-i="'+order+'">로그 보내기</button>'
      +'<button type="button" data-rb="close" data-i="'+order+'">닫기</button></div>';
  }
  return '<article data-key="m'+order+'" class="research-message notice rubric-card'+(a.role==='grade'?(a.grade&&a.grade.passed?' pass':' fail'):'')
    +'"><header><b>'+esc(head)+'</b><time>'+esc(when)+'</time></header><ul class="rb-list">'+rows+'</ul>'+btns
    +'<span class="status rb-st"></span></article>';
}

function resetWorkPanes(){
  ['recon','cells','docwrap','fillbar','units'].forEach(id=>{ const n=el(id); if(n) n.style.display='none'; });
  if(el('wkTodo'))el('wkTodo').replaceChildren();
  ['docview','doctoc','recon','cells','fillbar','manifest'].forEach(id=>{ const n=el(id); if(n) n.innerHTML=''; });
  const st=el('wkDSt'); if(st){ st.className='status'; st.textContent=''; }
  workSideTab('chat');
}
function workSideTab(name){
  const side=document.querySelector('#wkDetailCard .wkside'),review=el('wkReview'),chat=el('detail');
  if(!side||!review||!chat)return;
  const toReview=name==='review';
  if(toReview&&!side.classList.contains('review')){
    const session=side.closest('.work-session');
    const stacked=session&&getComputedStyle(session).gridTemplateRows.split(' ').length>1&&window.innerWidth>700;
    review.style.height=stacked&&chat.offsetHeight?chat.offsetHeight+'px':'';
  }
  side.classList.toggle('review',toReview);
  el('wkTabChat').setAttribute('aria-selected',String(!toReview));
  el('wkTabReview').setAttribute('aria-selected',String(toReview));
}
function closeWork(updateRoute=true){
  saveDocumentView();
  el("documentWorkspace").hidden=true;
  WK.openSeq=(WK.openSeq||0)+1;
  WK.tid=null;
  el('wkDetailCard').inert=false;
  el('wkDetailCard').style.visibility='';
  resetWorkPanes();
  markNav('works');
  try{ localStorage.removeItem(winKey('kindartLastTid'));
       if(updateRoute)navigateUrl('?p=works'); }catch(e){}
  if(el('wkCreateCard')) el('wkCreateCard').style.display='none';
  if(el('wkListCard')) el('wkListCard').style.display='block';
  if(el('wkDetailCard')) el('wkDetailCard').style.display='none';
  loadWorks();
}

async function loadReadiness(tid){
  const box=el('ready'); if(!box) return;
  try{
    const r=await fetch('/api/works/'+tid+'/readiness'); const d=await r.json();
    if(WK.tid!==tid)return;
    if(!r.ok||!d.supported){ box.style.display='none'; return; }
    WK.ready=d; readyRender(d); box.style.display='block';
  }catch(e){ if(WK.tid===tid)box.style.display='none'; }
}
function readyRender(d){
  const rollover=d.stage==='rollover_draft';
  const box=el('ready'); const rows=[
    ['빈 입력필드', d.fields_empty, rollover?'neutral':'bad', null],
    ['빈 당기 칸'+(d.holders&&d.holders.tables?(' (비교 표 '+d.holders.tables+'개)'):''), d.holders?d.holders.empty_cells:0, rollover?'neutral':'bad', null],
    ['서식 홀더', d.template_tokens, 'bad', null],
    ['합계 행 불일치', d.arithmetic_n, 'bad', 'arithmetic'],
    ['전기 대비 급변동', d.volatility_n, 'warn', 'volatility'],
    ['이월 확인 필요', d.rollover_review_n, 'bad', 'rollover_review'],
    ['편집기 열기 문제', (d.editor_open||[]).length, 'bad', 'editor_open']];
  if(rollover)rows.push(['미적용 이월 묶음',(d.rollover_pending||[]).length,'bad',null]);
  const ok=rollover?d.rollover_ready:d.ready;
  const label=rollover?(ok?'이월 준비 완료':'이월 확인 필요'):(ok?'완료 가능':'미완료');
  const st='<span style="font-size:12px;font-weight:600;border-radius:6px;padding:2px 8px;background:var(--'+(ok?'ok':'urgent')+'-bg);color:var(--'+(ok?'ok':'urgent')+')">'+label+'</span>';
  let h='<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px"><b style="color:var(--primary)">완료 점검표</b>'+st+'</div>';
  if(rollover)h+='<p class="muted">이월 초안의 빈 당기 칸은 정상 · 제출 전 당기 값 확인 필요</p>';
  h+='<table style="width:100%;border-collapse:collapse;font-size:12.5px">';
  rows.forEach(([lab,n,kind,key])=>{
    const v=Number(n||0); const col=kind==='neutral'?'var(--muted)':v===0?'var(--ok)':(kind==='warn'?'var(--soon)':'var(--urgent)');
    const click=(key&&v>0)?' style="cursor:pointer" onclick="readyList(" + String.fromCharCode(39) + key + String.fromCharCode(39) + ")" title="목록 보기"':'';
    h+='<tr'+click+'><td style="padding:5px 4px;border-bottom:1px solid var(--line)">'+esc(lab)+'</td>'
      +'<td style="padding:5px 4px;border-bottom:1px solid var(--line);text-align:right;font-weight:600;color:'+col+'">'+v.toLocaleString()+'</td></tr>';
  });
  h+='</table><div style="display:flex;gap:6px;margin-top:8px"><button type="button" style="font-size:12px;padding:4px 10px" onclick="loadReadiness(WK.tid)">다시 점검</button>'
    +'<button type="button" style="font-size:12px;padding:4px 10px" onclick="readyCsv()">목록 내려받기(.csv)</button></div>'
    +'<div id="readyList" style="margin-top:8px;max-height:220px;overflow:auto;font-size:12px"></div>';
  box.innerHTML=h;
}
function readyList(key){
  const d=WK.ready||{}; const items=d[key]||[]; const box=el('readyList'); if(!box) return;
  if(!items.length){ box.innerHTML=''; return; }
  box.innerHTML=items.map(x=>{
    if(typeof x==='string') return '<div style="padding:4px 2px;border-bottom:1px solid var(--line)">'+esc(x)+'</div>';
    const t=x.table; const lab=x.label||x.reason||x.head&&x.head.join(' · ')||'';
    const val=x.value!=null?(esc(x.value)+' / 기대 '+esc(x.expected)):(x.current!=null?(esc(x.prior)+' → '+esc(x.current)+' ('+esc(x.change)+')'):'');
    return '<div style="padding:4px 2px;border-bottom:1px solid var(--line);cursor:pointer" onclick="readyJump('+t+')">표 '+t+' · '+esc(lab)+(val?(' · '+val):'')+'</div>';
  }).join('');
}
function readyJump(t){
  const dv=el('docview'); if(!dv) return;
  const first=dv.querySelector('[data-cell-id^="t'+t+'-"]');
  const tb=first?first.closest('table'):null;
  if(!tb) return;
  tb.scrollIntoView({block:'center',behavior:'smooth'});
  const prev=tb.style.outline; tb.style.outline='3px solid var(--soon)';
  setTimeout(()=>{ tb.style.outline=prev; }, 2500);
}
function readyCsv(){
  const d=WK.ready||{}; const lines=[['구분','표','행','열','항목','값','기대/전기','비고']];
  (d.arithmetic||[]).forEach(x=>lines.push(['합계 불일치',x.table,x.row,x.col,x.label,x.value,x.expected,'']));
  (d.volatility||[]).forEach(x=>lines.push(['급변동',x.table,x.row,x.col,x.label,x.current,x.prior,x.change]));
  (d.rollover_review||[]).forEach(x=>lines.push(['이월 확인',x.table,'','',(x.head||[]).join(' · '),'','',x.reason]));
  (d.fields_empty_codes||[]).forEach(c=>lines.push(['빈 입력필드','','','',c,'','','']));
  const csv='﻿'+lines.map(r=>r.map(v=>'"'+String(v==null?'':v).replace(/"/g,'""')+'"').join(',')).join(String.fromCharCode(13,10));
  const a=document.createElement('a'); a.href=URL.createObjectURL(new Blob([csv],{type:'text/csv'}));
  a.download='점검표_'+(WK.tid||'')+'.csv'; document.body.appendChild(a); a.click(); a.remove();
}

async function openWork(tid){
  if(el('workToolsDialog')?.open)el('workToolsDialog').close();
  const seq=(WK.openSeq=(WK.openSeq||0)+1);
  const detail=el('wkDetailCard');
  if(WK.tid && WK.tid!==tid){
    detail.inert=true;
    detail.style.visibility='hidden';
  }
  let d;
  try{
    const r=await fetch('/api/works/'+tid);
    d=await r.json();
    if(!r.ok) throw new Error(d.detail||r.status);
  }catch(e){
    if(seq!==WK.openSeq || document.querySelector('.panel.on').dataset.panel!=='works') return;
    closeWork();
    const st=el('wkSt'); if(st){ st.className='status err'; st.textContent='작업을 열지 못했습니다 · '+e.message; }
    return;
  }
  if(seq!==WK.openSeq || document.querySelector('.panel.on').dataset.panel!=='works') return;
  detail.inert=false; detail.style.visibility='';
  if(d.kind==='research'){ showTab('research'); await openResearch(tid); return; }
  if(WK.tid===tid && el('wkInstInput') && el('wkDetailCard').style.display!=='none'){ await refreshWork(tid, d); return; }
  saveDocumentView();
  WK.tid=tid;
  document.querySelector('#wkDetailCard .wkside')?.classList.remove('asking');
  showDocumentWorkspace();
  selectMaterialsTask("wk",tid);
  markNav('newwork');
  resetWorkPanes();
  if(el('wkCreateCard')) el('wkCreateCard').style.display='none';
  if(el('wkListCard')) el('wkListCard').style.display='none';
  el('wkDetailCard').style.display='block';
  loadReadiness(tid);
  loadWorkBrief(tid);
  initWorkLinks(d);
  try{ localStorage.setItem(winKey('kindartLastTid'), tid);
       if(document.querySelector('.panel.on').dataset.panel==='works') navigateUrl('?p=works&tid='+encodeURIComponent(tid)); }catch(e){}
  el('wkTitleH').textContent=d.title+(d.document?(' · '+String(d.document).split(/[\\/]/).pop()):'');
  el('wkTitleH').title=el('wkTitleH').textContent;
  const wu=el('wkUsage');
  if(wu) wu.textContent=usageText(d.usage)||'';
  const box=el('detail');box.style.display='flex';
  
  let textContent=workActivityText(d);
  let html='<div id="wkRun"></div>'
    +'<div id="wkTxt_'+esc(tid)+'" style="display:none">'+esc(textContent)+'</div>'
    +'<div id="wkHistory" class="execution-history conversation-timeline work-timeline"></div>'
    +'<div class="jump-latest"><button type="button" id="wkJumpLatest" hidden aria-label="맨 아래로" title="맨 아래로" onclick="jumpLatest(&quot;wkHistory&quot;)"><span class="ic" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="m7 6 5 5 5-5"/><path d="m7 13 5 5 5-5"/></svg></span></button></div>';

  box.replaceChildren();
  el('wkFiles').replaceChildren();
  WK.fileIndex=indexWorkFiles([]);
  renderDoc(); loadManifest(); loadUnits();
  if(WK_POLL){ clearTimeout(WK_POLL); WK_POLL=null; }
  if((d.status||'')==='진행중'){
    const st=el('wkDSt');
    if(st){ st.className='status';
      st.textContent='에이전트 작업 중… ' + (d.progress || '준비 중')
        + (d.progress_at ? (' ('+String(d.progress_at).slice(11,16)+')') : ''); }
    WK_POLL=setTimeout(()=>pollWork(tid), 3000);
  }
  let fRes;
  try{
    const filesResponse=await fetch('/api/works/'+tid+'/files');
    if(!filesResponse.ok) throw new Error();
    fRes=await filesResponse.json();
  }catch(e){ fRes={files:[],failed:true}; }
  if(seq!==WK.openSeq) return;
  WK.sigParts=workSigParts(d, fRes.files||[]); WK.sig=JSON.stringify(WK.sigParts);
  WK.fileIndex=indexWorkFiles(fRes.files||[]);
  if(fRes.failed) el('wkFiles').textContent='파일 목록을 열지 못했습니다. 작업을 다시 선택하세요.';
  else{ el('wkFiles').innerHTML=renderFileListHtml(tid,fRes.files||[]); noteMaterials('wk',tid,fRes.files||[]); }
  html+='<div id="wkQuestion"></div>';
  html+='<div class="wk-ask">'
    +'<div class="row" style="gap:0">'
    +'<div id="wkInstSplit" class="row-split" role="separator" aria-orientation="horizontal" aria-label="요청란 높이 조절" title="위아래로 끌거나 방향키로 높이 조절, 두 번 누르면 기본 높이"></div>'
    +'<textarea id="wkInstInput" rows="3" placeholder="AI 에이전트에게 요청할 내용을 입력하세요&#10;자료 파일이나 폴더를 드래그 앤 드롭으로 첨부할 수 있습니다.&#10;(Ctrl/⌘+Enter: 전송, Enter: 줄바꿈)" style="width:100%;min-height:64px;padding:10px 12px;border:1px solid var(--line);border-radius:8px;font:inherit;font-size:13.5px;line-height:1.6;resize:none" onkeydown="handleInstKey(event)" oninput="growInput(this,WK.instRoom)"></textarea>'
    +'</div>'
    +'<div id="wkInstDrop" class="row wk-ask-row">'
    +'<label class="wk-ask-file" style="font-size:12.5px;display:inline-flex;align-items:center;gap:6px;cursor:pointer">'
    +'<span id="instSrcLabel" style="border:1px solid var(--line);border-radius:8px;padding:6px 12px;background:#fff">＋ 자료 파일</span>'
    +'<input type="file" id="instFiles" multiple style="display:none"></label>'
    +'<label class="wk-ask-file" style="font-size:12.5px;display:inline-flex;align-items:center;gap:6px;cursor:pointer">'
    +'<span id="instDirLabel" style="border:1px solid var(--line);border-radius:8px;padding:6px 12px;background:#fff">＋ 폴더</span>'
    +'<input type="file" id="instDir" webkitdirectory directory multiple style="display:none"></label>'
    +'<span class="wk-ask-break"></span>'
    +'<label class="muted wk-ask-opt wk-ask-role" style="font-size:12px">역할 '
    +'<select id="wkRole" style="font:inherit;font-size:12.5px;padding:4px 8px;border:1px solid var(--line);border-radius:6px;margin-left:4px">'
    +'<option value="작성">작성 · 값을 채웁니다</option>'
    +'<option value="검증">검증 · 고치지 않고 점검만</option>'
    +'<option value="조사">조사 · 사례·규정을 찾습니다</option>'
    +'</select></label>'
    +'<select id="wkEng" class="wk-ask-opt" onchange="loadPickModels(&quot;wk&quot;)" style="font:inherit;font-size:12.5px;padding:5px 8px;border:1px solid var(--line);border-radius:6px">'
    +'<option value="">기본 LLM공급자</option><option value="claude_code">Claude Code 구독</option><option value="codex">Codex 구독</option><option value="antigravity">Antigravity 구독</option><option value="gemini">Gemini</option>'
    +'<option value="anthropic">Claude API</option><option value="openai">GPT</option>'
    +'<option value="solar">Solar</option><option value="ollama">Ollama</option></select>'
    +'<select id="wkMdl" class="wk-ask-opt" style="font:inherit;font-size:12.5px;padding:5px 8px;border:1px solid var(--line);border-radius:6px">'
    +'<option value="">설정 모델</option></select>'
    +'<button class="pri wk-ask-send" type="button" style="height:32px;padding:5px 12px;font-weight:600" onclick="sendWorkInstruction(this)">전송</button>'
    +'</div>'
    +'<div class="status" id="wkInstSt" style="margin-top:6px;font-size:12.5px"></div>'
    +'</div>';
    
  box.innerHTML=html;
  linkWorkLocations(box);
  const side=()=>document.querySelector('#wkDetailCard .wkside');
  const sideRoom=()=>{const session=document.querySelector('#wkDetailCard .work-session');const stacked=getComputedStyle(session).gridTemplateRows.split(' ').length>1;return stacked?session.clientHeight-320-(parseFloat(getComputedStyle(session).rowGap)||0):side().clientHeight;};
  const stacked=()=>{const session=document.querySelector('#wkDetailCard .work-session');return getComputedStyle(session).gridTemplateRows.split(' ').length>1;};
  const roomHistory=()=>roomFor(()=>el('wkHistory'),side,sideRoom);
  const edge=el('wkRowSplit');if(edge&&!edge.dataset.bound){edge.dataset.bound='1';bindRowSplit({bar:edge,target:()=>el('wkHistory'),key:'kindart.wkChatHeight',min:120,max:roomHistory});}
  try{const savedChat=Number(localStorage.getItem(winKey('kindart.wkChatHeight')));if(savedChat>=120){const hist=el('wkHistory');hist.style.height=Math.round(Math.max(120,Math.min(roomHistory(),savedChat)))+'px';hist.classList.add('sized');}}catch(_){}
  rememberInputHeight(el('wkInstInput'),'kindart.wkInstHeight',64);
  WK.instRoom=()=>{const input=el('wkInstInput'),hist=el('wkHistory');if(!input||!hist||!side()||!side().clientHeight)return window.innerHeight*.8;
    return stacked()?roomFor(()=>input,side,sideRoom):input.getBoundingClientRect().height+Math.max(0,hist.getBoundingClientRect().height-(parseFloat(getComputedStyle(hist).minHeight)||72))-4;};
  bindRowSplit({bar:el('wkInstSplit'),target:el('wkInstInput'),key:'kindart.wkInstHeight',min:64,max:WK.instRoom,below:()=>true});

  bindJump('wkHistory');
  bindInstDrop();
  bindInstDraft(tid);
  restoreDocumentView(tid);
  if(typeof pickTierNote==='function')pickTierNote('wk');
  loadDocumentList();
  loadWorkQuestion(tid);
  renderRunBanner(d);
  renderEngineRecovery(el('wkRecovery'),d.recovery,WK.tid+':'+(d.run_started||d.updated||''));
  el('wkHistory').historyActivity=d.activity||[]; loadExecutionHistory(tid,el('wkHistory'));
  if(typeof renderDraft==='function') renderDraft(el('wkDraft'), (d.status||'')==='진행중' ? (d.draft||'') : '');
  loadCommonData(tid);
  loadTodo(tid);
}

async function openWorkAndFocusInst(tid){
  await openWork(tid);
  const inp=el('wkInstInput');
  if(inp){
    inp.scrollIntoView({behavior:'smooth', block:'center'});
    inp.focus();
  }
  const drop=el('wkInstDrop');
  bindInstDrop();
}

function submitShortcut(e, send){
  if(e.isComposing || e.keyCode===229) return;
  if(e.key==='Enter' && (e.ctrlKey || e.metaKey)){
    e.preventDefault(); send();
  }
}
function handleInstKey(e){
  submitShortcut(e, ()=>sendWorkInstruction(document.querySelector('[onclick*="sendWorkInstruction"]')));
}
function handleResearchKey(e){ submitShortcut(e, ()=>sendResearch()); }
function renderRunBanner(d){
  const box=el('wkRun');
  if(!box) return;
  if((d.status||'')==='확인 필요'){
    box.innerHTML='<div class="work-run-banner needs-input"><b>사용자 확인 필요</b>'
      +'<span class="work-run-help">아래 질문에 답하면 이어서 진행합니다.</span></div>';
    return;
  }
  if((d.status||'')!=='진행중'){ box.innerHTML=''; return; }
  let mins='';
  try{
    const t0=new Date(String(d.run_started||d.created||d.updated).replace(' ','T'));
    const m=Math.max(0, Math.round((Date.now()-t0.getTime())/60000));
    mins=m+'분 경과';
  }catch(e){ mins=''; }
  const expanded=!!box.querySelector('details[open]');
  box.innerHTML='<div class="work-run-banner">'
    +'<span class="spin work-run-spinner" aria-hidden="true"></span>'
    +'<b>에이전트 작업 중</b>'
    +'<button type="button" onclick="cancelWork(this)">중단</button>'
    +'<details class="work-run-detail"><summary id="wkRunText"></summary><div class="work-run-full"></div></details>'
    +'</div>';
  const text=[d.run_engine||'', mins, d.progress||'준비 중'].filter(Boolean).join(' · ');
  el('wkRunText').textContent=text;
  box.querySelector('.work-run-full').textContent=text;
  box.querySelector('details').open=expanded;
}
async function cancelWork(btn){
  if(!WK.tid) return;
  await busy(btn,'중단 중…',async()=>{
    const r=await fetch('/api/works/'+WK.tid+'/cancel',{method:'POST'});
    if(r.ok) openWork(WK.tid);
  });
}
function workSigParts(d, files){
  const docName=String(d.document||'').split(/[\\/]/).pop();
  const doc=(files||[]).find(x=>x.name===docName);
  return {status:d.status||'', chat:(d.activity||[]).length,
    files:JSON.stringify((files||[]).filter(x=>x.kind==='deliverable'||!x.kind).map(x=>[x.name,x.size||0,x.modified||0])),
    doc:docName+(doc?(':'+doc.size+':'+doc.modified):'')};
}
function refreshWorkFiles(tid, files){
  WK.fileIndex=indexWorkFiles(files);
  const host=el('wkFiles');
  if(host) host.innerHTML=renderFileListHtml(tid, files);
  noteMaterials('wk', tid, files);
  const hist=el('wkHistory'); if(hist) linkWorkLocations(hist);
}
async function pollWork(tid){
  WK_POLL=null;
  if(WK.tid!==tid) return;
  let d, f;
  try{
    d=await (await fetch('/api/works/'+tid)).json();
    f=await (await fetch('/api/works/'+tid+'/files')).json().catch(()=>({files:[]}));
  }catch(e){ WK_POLL=setTimeout(()=>pollWork(tid), 3000); return; }
  if(WK.tid!==tid||!el('wkHistory')) return;
  if(WK.lastStatus==='진행중' && (d.status||'')!=='진행중'){
    notifyBrowser('작업 '+(d.status||'완료'), d.title||'');
  }
  applyWorkUpdate(tid, d, f.files||[], false);
}
async function refreshWork(tid, d){
  const f=await (await fetch('/api/works/'+tid+'/files')).json().catch(()=>({files:[]}));
  if(WK.tid!==tid) return;
  el('wkTitleH').textContent=d.title+(d.document?(' · '+String(d.document).split(/[\\/]/).pop()):'');
  el('wkTitleH').title=el('wkTitleH').textContent;
  const txt=el('wkTxt_'+tid); if(txt) txt.textContent=workActivityText(d);
  applyWorkUpdate(tid, d, f.files||[], true);
}
function workActivityText(d){
  return (d.activity||[]).map(a=>a.ts.replace('T',' ')+'  '+(a.role==='user'?'[지시] ':'[이력] ')+a.text).join('\n\n');
}
function applyWorkUpdate(tid, d, files, force){
  WK.lastStatus=d.status||'';
  if(el("wkForkSubmit"))el("wkForkSubmit").disabled=d.status==='진행중';
  loadWorkLinks(tid);
  const running=(d.status||'')==='진행중' || d.run_phase==='running';
  const st=el('wkDSt');
  if(st && running){
    st.className='status';
    st.textContent=((d.status||'')==='진행중' ? '에이전트 작업 중… ' + (d.progress || '준비 중') : '마무리 중: 결과 정리')
      + (d.progress_at ? (' ('+String(d.progress_at).slice(11,16)+')') : '');
  }else if(st && /^에이전트 작업 중/.test(st.textContent||'')){ st.className='status'; st.textContent=''; }
  renderRunBanner(d);
  renderEngineRecovery(el('wkRecovery'),d.recovery,WK.tid+':'+(d.run_started||d.updated||''));
  el('wkHistory').historyActivity=d.activity||[]; loadExecutionHistory(tid,el('wkHistory'));
  if(typeof renderDraft==='function') renderDraft(el('wkDraft'), running ? (d.draft||'') : '');
  const parts=workSigParts(d, files), prev=WK.sigParts||{};
  const sig=JSON.stringify(parts);
  const statusChanged=parts.status!==prev.status;
  if(sig!==WK.sig){
    WK.sig=sig; WK.sigParts=parts;
    if(parts.doc!==prev.doc){
      el('wkTitleH').textContent=d.title+(d.document?(' · '+String(d.document).split(/[\\/]/).pop()):'');
      el('wkTitleH').title=el('wkTitleH').textContent;
      renderDoc(); loadManifest(); loadUnits(); loadReadiness(tid);
    }
    if(statusChanged) loadWorkBrief(tid);
  }
  if(force || parts.files!==prev.files) refreshWorkFiles(tid, files);
  if(statusChanged||force){
    loadDocumentList(); loadWorkQuestion(tid); loadTodo(tid); loadCommonData(tid);
    const wu=el('wkUsage'); if(wu) wu.textContent=usageText(d.usage)||'';
  }
  if(running){ if(!WK_POLL) WK_POLL=setTimeout(()=>pollWork(tid), 3000); }
  else if(WK_POLL){ clearTimeout(WK_POLL); WK_POLL=null; }
}
async function loadCommonData(tid){
  const box=el('wkCommon');
  if(!box) return;
  let d;
  try{ d=await (await fetch('/api/works/'+tid+'/commondata')).json(); }
  catch(e){ if(WK.tid===tid)box.innerHTML=''; return; }
  if(WK.tid!==tid)return;
  const ds=d.datasets||[];
  box.innerHTML='';
  const hd=document.createElement('div');
  hd.style.cssText='font-weight:700;font-size:13px;margin:4px 0 4px';
  hd.textContent='공용데이터';
  const cap=document.createElement('span');
  cap.className='muted'; cap.style.cssText='font-weight:400;font-size:12px;margin-left:8px';
  cap.textContent='모든 작업이 함께 씁니다';
  hd.appendChild(cap);
  box.appendChild(hd);
  if(!ds.length){
    const p=document.createElement('div');
    p.className='muted'; p.style.fontSize='12.5px';
    p.textContent='등록된 공용데이터가 없습니다';
    box.appendChild(p); return;
  }
  ds.forEach(x=>{
    const row=document.createElement('div');
    row.className='row';
    row.style.cssText='gap:8px;align-items:center;padding:4px 2px;border-bottom:1px solid var(--line);font-size:12.5px';
    const b=document.createElement('b'); b.textContent=x.name; row.appendChild(b);
    const info=document.createElement('span');
    info.className='muted'; info.style.fontSize='12px';
    info.textContent='레코드 '+x.records+' · 필드 '+x.fields
      +(x.origin?(' · 최초 '+x.origin):'')+(x.created?(' ('+x.created+')'):'')
      +(x.updated?(' · 갱신 '+x.updated):'');
    row.appendChild(info);
    const sp=document.createElement('span'); sp.style.marginLeft='auto'; row.appendChild(sp);
    const bv=document.createElement('button'); bv.type='button'; bv.textContent='보기·편집';
    bv.style.cssText='font-size:12px;padding:2px 10px'; bv.dataset.name=x.name;
    bv.onclick=function(){ toggleCommonView(this, tid); };
    row.appendChild(bv);
    const ba=document.createElement('button'); ba.type='button'; ba.textContent='이 작업의 소스로 추가';
    ba.style.cssText='font-size:12px;padding:2px 10px;margin-left:4px'; ba.dataset.name=x.name;
    ba.onclick=function(){ attachCommonData(this, tid); };
    row.appendChild(ba);
    box.appendChild(row);
    const view=document.createElement('div');
    view.style.cssText='display:none;overflow-x:auto;margin:6px 0';
    view.dataset.view=x.name;
    box.appendChild(view);
  });
}
async function toggleCommonView(btn, tid){
  const name=btn.dataset.name;
  const view=el('wkCommon').querySelector('[data-view="'+name+'"]');
  if(view.style.display!=='none'){ view.style.display='none'; return; }
  await busy(btn,'여는 중…',async()=>{
    const d=await (await fetch('/api/works/'+tid+'/commondata/'+encodeURIComponent(name))).json();
    view.innerHTML='';
    const t=document.createElement('table');
    t.style.cssText='border-collapse:collapse;font-size:12px';
    const trh=document.createElement('tr');
    ['record_key'].concat(d.fields).concat(['']).forEach(f=>{
      const th=document.createElement('th');
      th.style.cssText='border:1px solid var(--line);padding:4px 8px;background:var(--bg)';
      th.textContent=f; trh.appendChild(th);
    });
    t.appendChild(trh);
    (d.rows||[]).forEach(row=>{
      const tr=document.createElement('tr');
      const tdk=document.createElement('td');
      tdk.style.cssText='border:1px solid var(--line);padding:4px 8px;color:var(--muted)';
      tdk.textContent=row.record_key; tr.appendChild(tdk);
      d.fields.forEach(f=>{
        const td=document.createElement('td');
        td.style.cssText='border:1px solid var(--line);padding:4px 8px;cursor:pointer';
        td.textContent=row[f]||''; td.title='클릭하여 편집';
        td.onclick=()=>editCommonCell(td, tid, name, row.record_key, f);
        tr.appendChild(td);
      });
      const tdd=document.createElement('td');
      tdd.style.cssText='border:1px solid var(--line);padding:2px 6px';
      const del=document.createElement('button'); del.type='button'; del.textContent='행 삭제';
      del.style.cssText='font-size:12px;padding:1px 8px';
      del.onclick=async function(){
        await busy(this,'삭제 중…',async()=>{
          const r=await fetch('/api/works/'+tid+'/commondata/'+encodeURIComponent(name)+'/delete-record',
            {method:'POST',headers:{'Content-Type':'application/json'},
             body:JSON.stringify({record_key:row.record_key})});
          if(r.ok){ tr.remove(); }
        });
      };
      tdd.appendChild(del); tr.appendChild(tdd);
      t.appendChild(tr);
    });
    view.appendChild(t);
    view.style.display='block';
  });
}
function editCommonCell(td, tid, name, rk, field){
  if(td.querySelector('input'))return;
  const cur=td.textContent;
  const inp=document.createElement('input');
  inp.type='text'; inp.value=cur;
  inp.style.cssText='width:100%;min-width:90px;font:inherit;font-size:12px;padding:2px 4px;border:1px solid var(--primary);border-radius:4px';
  td.textContent=''; td.appendChild(inp); inp.focus(); inp.select();
  const cancel=()=>{ td.textContent=cur; };
  inp.onblur=()=>setTimeout(()=>{ if(td.contains(document.activeElement)) return; cancel(); },150);
  inp.onkeydown=async(ev)=>{
    if(ev.key==='Escape'){ev.preventDefault();cancel();}
    if(ev.key==='Enter'){
      ev.preventDefault();
      const val=inp.value;
      if(val===cur){cancel();return;}
      const r=await fetch('/api/works/'+tid+'/commondata/'+encodeURIComponent(name)+'/edit',
        {method:'POST',headers:{'Content-Type':'application/json'},
         body:JSON.stringify({record_key:rk, field, value:val})});
      if(r.ok){ td.textContent=val; }
      else{ const d=await r.json().catch(()=>({})); const st=el('wkDSt');
            st.className='status err'; st.textContent=(d.detail||r.status); cancel(); }
    }};
}
async function attachCommonData(btn, tid){
  await busy(btn,'추가 중…',async()=>{
    const st=el('wkDSt');st.className='status';
    try{
      const r=await fetch('/api/works/'+tid+'/commondata/'+encodeURIComponent(btn.dataset.name)+'/attach',{method:'POST'});
      const d=await r.json();if(!r.ok)throw new Error(d.detail||r.status);
      sayOk(st,''+d.file+' ('+d.rows+'행)');
      openWork(tid);
    }catch(e){st.className='status err';st.textContent=e.message;}
  });
}
async function loadQuestionCard(tid, box, send){
  if(!box) return;
  const request=box.questionRequest=Symbol();
  let d=null;
  try{ d=await (await fetch('/api/works/'+encodeURIComponent(tid)+'/question')).json(); }catch(e){ d=null; }
  if(!box.isConnected||box.questionRequest!==request) return;
  const sig=d&&d.exists?JSON.stringify([tid,d['질문'],d['선택지'],d['자유입력']]):'';
  if(box.dataset.sig===sig) return;
  box.dataset.sig=sig; box.replaceChildren();
  box.closest('.wkside,.research-activity')?.classList.toggle('asking',!!sig);
  if(!sig) return;
  const card=document.createElement('div'); card.className='qcard'; card.setAttribute('role','group');
  const q=document.createElement('div'); q.className='qcard-q'; q.textContent=d['질문']||'확인이 필요합니다';
  card.setAttribute('aria-label',q.textContent);
  const st=document.createElement('span'); st.className='status'; st.setAttribute('role','status');
  const answer=(btn,ans)=>busy(btn,'전송 중…',async()=>{
    if(card.sending||!box.contains(card)) return;
    card.sending=true;
    try{ await send(ans,q.textContent,st); if(!box.contains(card)) return;
      box.questionRequest=null; box.dataset.sig=''; box.replaceChildren(); box.closest('.wkside,.research-activity')?.classList.remove('asking'); }
    catch(e){ card.sending=false; st.className='status err'; st.textContent=e.message||String(e); }
  });
  card.appendChild(q);
  const opts=d['선택지']||[];
  opts.forEach((o,i)=>{
    const b=document.createElement('button'); b.type='button'; b.className='qcard-opt';
    const n=document.createElement('span'); n.className='n'; n.textContent=String(i+1);
    const v=document.createElement('b'); v.textContent=o['값'];
    b.append(n,v);
    if(o['설명']){ const m=document.createElement('span'); m.className='muted'; m.textContent=o['설명']; b.appendChild(m); }
    b.onclick=()=>answer(b,o['값']);
    card.appendChild(b);
  });
  if(d['자유입력']||!opts.length){
    const row=document.createElement('div'); row.className='qcard-free';
    const inp=document.createElement('input'); inp.type='text'; inp.placeholder='직접 입력'; inp.setAttribute('aria-label','직접 입력');
    const go=document.createElement('button'); go.type='button'; go.textContent='보내기';
    const fire=()=>{ const v=inp.value.trim(); if(!v){ inp.focus(); return; } answer(go,v); };
    go.onclick=fire;
    inp.onkeydown=ev=>{ if(ev.key==='Enter'&&!ev.isComposing){ ev.preventDefault(); fire(); } };
    row.append(inp,go); card.appendChild(row);
  }
  card.appendChild(st);
  box.appendChild(card);
  card.scrollIntoView({block:'nearest'});
}
function loadWorkQuestion(tid){
  return loadQuestionCard(tid, el('wkQuestion'), async(ans,qText,statusNode)=>{
    const r=await fetch('/api/works/'+tid+'/fire',{method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify(Object.assign({instructions:'질문 "'+qText+'" 에 대한 답: '+ans
        +'\n이 답대로 멈췄던 사안을 이어서 진행하라.',
        label:'확인 답변: '+ans,
        role:(el('wkRole')||{}).value||'작성'}, pickEngine('wk')))});
    const d=await r.json().catch(()=>({}));
    if(!r.ok) throw new Error(formatErrorMsg(d.detail,'보내지 못했습니다'));
    if(WK.tid===tid && !el('wkDetailCard').inert && el('wkQuestion')?.contains(statusNode)) openWork(tid);
  });
}
async function sendWorkInstruction(btn){
  if(btn?.disabled) return;
  askNotifyPermission();
  return busy(btn,'전송 중…',async()=>{
    const tid=WK.tid;
    const input=el('wkInstInput');
    const st=el('wkInstSt');
    if(!input||!input.value.trim())return;
    const draft=input.value, val=draft.trim();
    st.className='status';
    st.textContent='';
    if(await fireWork(tid,{instructions:val},st)===false) return;
    const saved=DOCUMENT_VIEWS.get(tid);
    if(saved?.wkInstInput===draft) saved.wkInstInput='';
    const current=el('wkInstInput');
    if(WK.tid===tid && current?.value===draft) current.value='';
    try{ if(localStorage.getItem(draftKey(tid))===draft) localStorage.removeItem(draftKey(tid)); }catch(e){}
  });
}
function draftKey(tid){ return 'kindart.draft.'+tid; }
function bindInstDraft(tid){
  const inp=el('wkInstInput'); if(!inp) return;
  try{ const v=localStorage.getItem(draftKey(tid)); if(v && !inp.value) inp.value=v; }catch(e){}
  inp.addEventListener('input', ()=>{ try{ if(inp.value) localStorage.setItem(draftKey(tid), inp.value); else localStorage.removeItem(draftKey(tid)); }catch(e){} });
}
async function fireWork(tid, extra, st){
  const body=Object.assign({role:(el('wkRole')||{}).value||'작성'}, pickEngine('wk'), extra);
  const r=await fetch('/api/works/'+tid+'/fire',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const d=await r.json().catch(()=>({}));
  if(!r.ok){ if(st){ st.className='status err'; st.textContent='전송 실패: '+(d.detail||r.status); } return false; }
  if(st){ sayOk(st,''+(d.status==='진행중' ? '에이전트가 작업 중입니다 · 끝나면 아래 이력에 결과가 붙습니다' : (d.reason||'접수됨')));
    }
  if(WK.tid===tid && !el('wkDetailCard').inert && (!st||st.isConnected)) openWork(tid);
  return true;
}
async function rubricAction(btn, tid, host){
  const i=Number(btn.dataset.i), a=(host.historyActivity||[])[i];
  if(!a) return;
  const card=btn.closest('.rubric-card'), st=card&&card.querySelector('.rb-st');
  const kind=btn.dataset.rb, research=String(tid).startsWith('rs_');
  const reload=()=>research?openResearch(tid,true):openWork(tid);
  if(kind==='edit'){ const ed=card.querySelector('.rb-edit'); if(ed){ ed.hidden=!ed.hidden; if(!ed.hidden) ed.querySelector('textarea').focus(); } return; }
  if(kind==='logs'){ return sendTaskLogs(btn, tid, st); }
  return busy(btn,'보내는 중…',async()=>{
    if(['confirm','save-edit','skip'].includes(kind)){
      const body={index:i, action:kind==='save-edit'?'edit':kind, text:kind==='save-edit'?card.querySelector('textarea').value:''};
      const r=await fetch('/api/works/'+tid+'/rubric-set',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
      const d=await safeJson(r);
      if(!r.ok){ if(st){ st.className='status err'; st.textContent=d.detail||('HTTP '+r.status); } return; }
      if(d.item && host.historyActivity){ host.historyActivity[i]=d.item; host.dataset.sig=''; renderExecutionHistory(host,tid); }
      return reload();
    }
    if(kind==='retry'){
      const rows=((a.grade||{}).rows||[]), miss=rows.filter(r=>!r.met);
      const text='아래 완료 기준을 아직 못 맞췄다. 결과물을 고쳐 맞춰라.\n'+miss.map(r=>'- '+r.text+(r.why?' ('+r.why+')':'')).join('\n');
      if(!research) return fireWork(tid,{instructions:text, label:'다시 하기: 미충족 '+miss.length+'개', rubric:rows},st);
      const fd=new FormData(); fd.append('question',text); fd.append('rubric',JSON.stringify(rows));
      const pk=pickEngine('rf'); fd.append('engine',pk.engine); fd.append('model',pk.model);
      const r=await fetch('/api/research/'+tid+'/followup',{method:'POST',body:fd});
      if(!r.ok){ const d=await safeJson(r); if(st){ st.className='status err'; st.textContent=d.detail||('HTTP '+r.status); } return; }
      return reload();
    }
    if(kind==='close'){
      await fetch('/api/works/'+tid+'/grade-close',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({index:i})});
      reload();
    }
  });
}
async function sendTaskLogs(btn, tid, st){
  const d=await (await fetch('/api/works/'+encodeURIComponent(tid)+'/agent-logs')).json().catch(()=>({logs:[]}));
  const logs=d.logs||[];
  if(!logs.length){ if(st){ st.className='status err'; st.textContent='보낼 로그가 없습니다'; } return; }
  if(!confirmLogSend(logs.map(l=>({size:l.size})))) return;
  return busy(btn,'보내는 중…',async()=>{ await sendLogs(logs.map(l=>'logs/'+l.file), st); });
}

function growInput(input,room){
  if(!input||input.scrollHeight<=input.clientHeight+1)return;
  const limit=typeof room==='function'?room():window.innerHeight*.5;
  input.style.height=Math.round(Math.min(limit,input.scrollHeight+2))+'px';
}
function copyWorkText(btn){
  const tid=WK.tid;
  const txtEl=el('wkTxt_'+tid);
  if(txtEl){
    navigator.clipboard.writeText(txtEl.textContent);
    const oldText=btn.textContent;sayOk(btn,'복사 완료!');setTimeout(()=>btn.textContent=oldText,1500);
  }
}

async function loadWorkBrief(tid){
  const box=el('wkBrief');box.textContent='작업 개요 불러오는 중…';
  try{
    const r=await fetch('/api/works/'+tid+'/brief'),d=await r.json();
    if(WK.tid!==tid)return;if(!r.ok)throw new Error(d.detail||r.status);
    const brief=d.brief||{};
    box.replaceChildren();
    const gist=[brief.target_report,brief.period].filter(Boolean).join(' · ');
    const infoButton=document.querySelector('#wkDetailCard .work-info-button');
    if(infoButton)infoButton.title='작업 개요'+(gist?' · '+gist:'');
    const fold=document.createDocumentFragment();
    const grid=document.createElement('div');grid.className='work-brief-grid';
    for(const [label,value] of [['작성할 보고서',brief.target_report||'요청에 따라 AI가 정리'],['대상 기간',brief.period||'요청에 따라 AI가 정리'],['선택 서식',brief.form||d.form_code||'AI가 대상 보고서에 맞춰 선택'],['현재 작성 파일',d.document?(d.document+(d.document_form?' · '+d.document_form:'')):'아직 작성 파일 없음'],['참고 자료',brief.references||(d.references||[]).join(' · ')||'첨부 자료 없음'],['백데이터',brief.backdata||'연결 정보는 백데이터 재대사에서 확인']]){
      const row=document.createElement('div'),key=document.createElement('span'),valueNode=document.createElement('div');key.className='muted';key.textContent=label;valueNode.textContent=value;valueNode.title=value;row.append(key,valueNode);grid.appendChild(row);
    }
    fold.appendChild(grid);
    const edit=document.createElement('details'),summary=document.createElement('summary');summary.textContent='작업 개요 수정';edit.appendChild(summary);
    const form=document.createElement('div');form.className='grid2';const inputs={};
    for(const [key,label] of [['target_report','작성할 보고서'],['period','대상 기간'],['form','서식과 선택 근거'],['references','참고 자료'],['backdata','백데이터']]){const l=document.createElement('label'),input=document.createElement('input');l.textContent=label;input.value=brief[key]||'';input.maxLength=4000;l.appendChild(input);form.appendChild(l);inputs[key]=input;}
    const save=document.createElement('button');save.textContent='개요 저장';save.onclick=()=>saveWorkBrief(tid,inputs,save);
    const note=document.createElement('p');note.className='muted';note.textContent='저장한 내용은 다음 AI 요청에 반영';edit.append(form,note,save);fold.appendChild(edit);
    box.appendChild(fold);
  }catch(e){if(WK.tid===tid)box.textContent='작업 개요 확인 실패: '+e.message;}
}
async function saveWorkBrief(tid,inputs,button){
  return busy(button,'저장 중…',async()=>{
    try{const r=await fetch('/api/works/'+tid+'/brief',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(Object.fromEntries(Object.entries(inputs).map(([k,v])=>[k,v.value])))});if(!r.ok)throw new Error((await r.json()).detail||r.status);await loadWorkBrief(tid);}catch(e){el('wkDSt').textContent='개요 저장 실패: '+e.message;}
  });
}
function linkWorkLocations(box){
  linkWorkFiles(box);
  const walker=document.createTreeWalker(box,NodeFilter['SHOW_TEXT']),nodes=[];
  while(walker.nextNode())if(!walker.currentNode.parentElement.closest('a,button,textarea,input,pre,[style*="display:none"]'))nodes.push(walker.currentNode);
  for(const node of nodes){const text=node.textContent,pattern=/\bt\d+-r\d+-c\d+\b/g;let match,last=0;const fragment=document.createDocumentFragment();while((match=pattern.exec(text))){fragment.append(text.slice(last,match.index));const button=document.createElement('button');button.className='work-location';button.textContent=match[0];button.onclick=()=>focusWorkCell(button.textContent);fragment.appendChild(button);last=pattern.lastIndex;}if(last){fragment.append(text.slice(last));node.replaceWith(fragment);}}
}

function bindColumnSplit({grid, bar, key, prop, side, min=260, max=0, right=false, snap=null}){
  if(!grid||!bar) return;
  const reversed=()=>typeof right==='function'?right():right;
  const maxW=()=>Math.max(min, (typeof max==='function'?max():max)||Math.floor(grid.getBoundingClientRect().width*0.6));
  const apply=(px)=>{ bar.setAttribute('aria-valuemax',maxW());if(px){ grid.style.setProperty(prop, Math.round(px)+'px');bar.setAttribute('aria-valuenow',Math.round(px)); } else { grid.style.removeProperty(prop);bar.setAttribute('aria-valuenow',Math.round(column?.getBoundingClientRect().width||min)); } };
  bar.setAttribute('aria-valuemin',min);bar.setAttribute('aria-valuemax',maxW());
  const column=typeof side==='function'?side():grid.querySelector(side);bar.setAttribute('aria-valuenow',Math.max(min,column?.getBoundingClientRect().width||min));
  try{ const v=parseInt(localStorage.getItem(winKey(key))||'',10); if(v>=min) apply(v); }catch(e){}
  bar.tabIndex=0;
  bar.addEventListener('keydown',e=>{if(!['ArrowLeft','ArrowRight'].includes(e.key))return;e.preventDefault();const node=typeof side==='function'?side():grid.querySelector(side);const px=Math.min(maxW(),Math.max(min,node.getBoundingClientRect().width+(e.key==='ArrowRight'?20:-20)*(reversed()?-1:1)));apply(px);try{localStorage.setItem(winKey(key),String(px));}catch(_){}bar.setAttribute('aria-valuenow',Math.round(px));});
  let startX=0, startW=0;
  const magnet=(px)=>{ if(!snap) return px; for(const c of (snap()||[])){ if(c>=min && c<=maxW() && Math.abs(px-c)<=10) return c; } return px; };
  const move=(ev)=>{ const dx=(ev.clientX-startX)*(reversed()?-1:1); apply(magnet(Math.min(maxW(), Math.max(min, startW+dx)))); };
  const up=()=>{ grid.classList.remove('dragging'); bar.classList.remove('on');
    window.removeEventListener('pointermove',move); window.removeEventListener('pointerup',up);
    const w=parseInt(grid.style.getPropertyValue(prop),10);
    try{ if(w) localStorage.setItem(winKey(key),String(w)); }catch(e){} };
  bar.addEventListener('pointerdown',(ev)=>{ if(ev.button!==0) return; ev.preventDefault();
    const el=typeof side==='function'?side():grid.querySelector(side); startX=ev.clientX; startW=el?el.getBoundingClientRect().width:320;
    grid.classList.add('dragging'); bar.classList.add('on');
    window.addEventListener('pointermove',move); window.addEventListener('pointerup',up); });
  bar.addEventListener('dblclick',()=>{ apply(0); try{ localStorage.removeItem(winKey(key)); }catch(e){} });
}
function bindListCollapse({grid,bar,key,label}){
  if(!grid||!bar) return;
  const button=document.createElement('button');button.type='button';button.className='list-collapse';bar.appendChild(button);
  const barTitle=bar.getAttribute('title')||'';
  const set=on=>{grid.classList.toggle('list-collapsed',on);bar.tabIndex=on?-1:0;if(on){bar.setAttribute('aria-disabled','true');bar.removeAttribute('title');}else{bar.removeAttribute('aria-disabled');if(barTitle)bar.setAttribute('title',barTitle);}button.textContent=on?'\u203a':'\u2039';button.setAttribute('aria-expanded',String(!on));button.setAttribute('aria-label',label+(on?' 펼치기':' 접기'));button.title=button.getAttribute('aria-label');};
  button.addEventListener('pointerdown',e=>e.stopPropagation());
  button.addEventListener('dblclick',e=>e.stopPropagation());
  button.addEventListener('click',()=>{const on=!grid.classList.contains('list-collapsed');set(on);try{localStorage.setItem(winKey(key),on?'1':'0');}catch(_){}});
  let saved=false;try{saved=localStorage.getItem(winKey(key))==='1';}catch(_){}
  set(saved);
}
bindColumnSplit({grid:document.querySelector('#wkDetailCard .wkgrid'), bar:document.getElementById('wkSplit'), key:'kindart.wkSide', prop:'--wkside', side:'.wkside',
  max:()=>Math.max(260,(document.querySelector('#wkDetailCard .work-session')?.getBoundingClientRect().width||0)-330),
  snap:()=>[320, document.querySelector('#wkDetailCard .workspace-material-list')?.getBoundingClientRect().width||0]});
bindColumnSplit({grid:document.querySelector('#formwbWrap .formwb'), bar:document.getElementById('fwSplit'), key:'kindart.fwLeft', prop:'--fwleft', side:'.fw-col', min:180});

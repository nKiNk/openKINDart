function newResearch(){
  saveResearchView();
  RS_TID=null; resetResearchDetail();
  el('rsWelcome').style.display='none';
  el('rsDetailCard').style.display='none';
  el('rsComposeCard').style.display='block';
  el('rsQ').value=''; clearFiles(el('rsFiles'));
  el('rsSt').textContent='';
  try{navigateUrl('?p=research');}catch(e){}
  loadResearch();
  el('rsQ').focus();
}


let RESEARCH_LIST_SEQ=0;
async function loadResearch(){
  const seq=++RESEARCH_LIST_SEQ;
  const box=el('rsList');
  try{
    const d=await (await fetch('/api/research?archived='+el('rsArchived').checked)).json();
    if(seq!==RESEARCH_LIST_SEQ) return;
    box.innerHTML='';
    for(const id of ['rsSearch','rsStatusFilter']) el(id).closest('label').style.display=d.items.length?'':'none';
    if(!d.items.length){ box.className='muted'; box.textContent='표시할 리서치가 없습니다.'; }
    else{
      box.className='';
      const query=el('rsSearch').value.trim().toLocaleLowerCase();
      const status=el('rsStatusFilter').value;
      d.items.filter(x=>(!query||(x.title+' '+x.question).toLocaleLowerCase().includes(query))&&(!status||x.status===status)).forEach(x=>{
        const row=document.createElement('div');
        const on=(x.tid===RS_TID);
        row.className='research-list-item';
        row.style.cssText='padding:12px 10px;border-bottom:1px solid var(--line);border-radius:6px'
          +(on?';background:var(--tint)':'');
        const t=document.createElement('div');
        t.style.cssText='font-size:13px;font-weight:'+(on?'700':'500')
          +';overflow:hidden;text-overflow:ellipsis;white-space:nowrap';
        t.textContent=(x.title||x.question||'(질문 없음)').replace(/^리서치:\s*/,'');
        const meta=document.createElement('div');
        meta.style.cssText='display:flex;align-items:center;gap:6px;margin-top:3px';
        const b=document.createElement('span'); b.innerHTML=badgeHtml(x.status);
        const dt=document.createElement('span');
        dt.className='muted'; dt.style.fontSize='11.5px';
        dt.textContent=(x.created||'').replace('T',' ').slice(5,16);
        meta.appendChild(b); meta.appendChild(dt);
        const del=document.createElement('button');
        del.type='button'; del.textContent=el('rsArchived').checked?'복원':'보관';
        del.style.cssText='font-size:12px;padding:1px 8px;'+'margin-left:auto';
        del.onclick=async function(ev){
          ev.stopPropagation();
          try{
            await setWorkArchived(x.tid, !el('rsArchived').checked, this);
            if(RS_TID===x.tid){ saveResearchView(); RS_TID=null; resetResearchDetail(); el('rsDetailCard').style.display='none'; el('rsWelcome').style.display='block'; loadResearch(); }
            else loadResearch();
          }catch(e){ alert(e.message); }
        };
        meta.appendChild(del);
        row.appendChild(t); row.appendChild(meta);
        const open=document.createElement('button');
        open.type='button'; open.className='text-link'; open.style.textDecoration='none'; open.textContent=t.textContent;
        open.onclick=()=>openResearch(x.tid); t.replaceWith(open);
        box.appendChild(row);
      });
      if(!box.children.length) box.textContent='검색 조건에 맞는 리서치가 없습니다.';
    }
    const running=d.items.some(x=>x.status==='진행중')
      || (RS_TID && (el('rsBadge')||{}).textContent||'').indexOf('진행중')>=0;
    if(RS_POLL){ clearTimeout(RS_POLL); RS_POLL=null; }
    if(running){ RS_POLL=setTimeout(()=>{ loadResearch(); if(RS_TID) openResearch(RS_TID,true); }, 3000); }
  }catch(e){ box.className='muted'; box.textContent='목록 조회 실패: '+e.message; }
}

async function promoteResearch(btn, tid){
  await busy(btn,'후보 등록 중…',async()=>{
    const st=el('rsSt')||{};
    try{
      const d=await askRun(askHost(btn), '/api/automations/promote',
        {method:'POST', headers:{'Content-Type':'application/json'},
         body:JSON.stringify({tid})}, '자동 작업 후보로 등록');
      if(st.className!==undefined){ st.className='status'; sayOk(st,'자동 작업 후보 등록 완료: '+d.name); }
      showTab('autos');
    }catch(e){ if(st.className!==undefined){ st.className='status err'; st.textContent=e.message; } }
  });
}
const RESEARCH_VIEWS=new Map();
let RESEARCH_OPEN_SEQ=0;
function saveResearchView(){
  if(!RS_TID) return;
  const state=RESEARCH_VIEWS.get(RS_TID)||{};
  state.draft=el('rsFollowInput').value;
  state.files=[...el('rsFollowFiles').files];
  state.scroll=el('rsConversation').scrollTop;
  state.reportScroll=el('rsReport').scrollTop;
  RESEARCH_VIEWS.set(RS_TID,state);
  sessionStorage.setItem('kindart.research.draft.'+RS_TID,state.draft);
}
let RS_FOLLOW_ROOM=null;
function toggleResearchWide(on){
  const cols=document.querySelector('#rsDetailCard .research-columns'), btn=el('rsWideBtn'); if(!cols) return;
  const wide=typeof on==='boolean'?on:!cols.classList.contains('report-wide');
  cols.classList.toggle('report-wide', wide);
  if(btn) btn.textContent=wide?'대화 넓게':'보고서 넓게';
  try{ if(wide) localStorage.setItem(winKey('kindart.rsWide'),'1'); else localStorage.removeItem(winKey('kindart.rsWide')); }catch(e){}
}
(function initResearchSplit(){
  try{ if(localStorage.getItem(winKey('kindart.rsWide'))==='1') toggleResearchWide(true); }catch(e){}
  const cols=document.querySelector('#rsDetailCard .research-columns');
  const RS_CHAT_MIN=240;
  bindColumnSplit({grid:cols, bar:document.getElementById('rsSplit'), key:'kindart.rsSide', prop:'--rsside', right:true, min:RS_CHAT_MIN,
    max:()=>cols.classList.contains('report-wide')?Math.floor(cols.getBoundingClientRect().width*0.6):Math.max(RS_CHAT_MIN,Math.floor(cols.getBoundingClientRect().width)-10-RS_CHAT_MIN),
    side:()=>cols.querySelector(cols.classList.contains('report-wide')?'.research-activity':'.research-result')});
  bindColumnSplit({grid:document.querySelector('.rsgrid'), bar:document.getElementById('rsListSplit'), key:'kindart.rsList', prop:'--rslist', side:'.rsside', min:170, max:560});
  bindListCollapse({grid:document.querySelector('.rsgrid'), bar:document.getElementById('rsListSplit'), key:'kindart.researchListCollapsed', label:'리서치 목록'});
  const conversation=el('rsConversation');
  const activity=()=>cols.querySelector('.research-activity');
  const activityRoom=()=>{const stacked=getComputedStyle(el('rsRowSplit')).display!=='none';if(!stacked)return activity().clientHeight;const dock=cols.querySelector('.workspace-materials');return cols.clientHeight-210-(dock?dock.offsetHeight:0);};
  const roomConversation=()=>roomFor(conversation,activity,activityRoom);
  RS_FOLLOW_ROOM=()=>{const input=el('rsFollowInput');if(!activity()||!activity().clientHeight)return window.innerHeight*.8;
    const stacked=getComputedStyle(el('rsRowSplit')).display!=='none';
    return stacked?roomFor(()=>input,activity,activityRoom):input.getBoundingClientRect().height+Math.max(0,conversation.getBoundingClientRect().height-(parseFloat(getComputedStyle(conversation).minHeight)||72))-4;};
  bindRowSplit({bar:el('rsFollowSplit'), target:el('rsFollowInput'), key:'kindart.rsFollowHeight', min:88, max:RS_FOLLOW_ROOM, below:()=>true});
  bindRowSplit({bar:el('rsRowSplit'), target:conversation, key:'kindart.rsConversationHeight', min:120, max:roomConversation, below:()=>cols.classList.contains('report-wide')});
})();
function researchPane(pane){
  el('rsDetailCard').dataset.pane=pane;
  document.querySelectorAll('[data-rs-pane]').forEach(b=>b.setAttribute('aria-selected',String(b.dataset.rsPane===pane)));
}
function resetResearchDetail(){
  RESEARCH_OPEN_SEQ++;
  el('rsDetailCard').classList.remove('active');
  const history=el('rsHistory'), question=el('rsQuestion');
  clearTimeout(history.historyTimer);
  history.dataset.tid='';
  history.historyActivity=[];
  history.historyReveal=null;
  question.questionRequest=null;
  question.closest('.research-activity')?.classList.remove('asking');
  for(const node of [history,question,el('rsAsks'),el('rsBadge'),el('rsScope'),el('rsTitle'),el('rsUsage')]){
    node.replaceChildren(); node.dataset.sig='';
  }
  renderDraft(el('rsDraft'),'');
  renderEngineRecovery(el('rsRecovery'),null,'');
  el('rsStopBtn').style.display='none';
  el('rsPromoteBtn').hidden=true;
  el('rsFollowSend').disabled=true;
  el('rsFollowSend').textContent='전송';
  el('rsReportSelect').onchange=null;
}
async function openResearch(tid, quiet){
  const changed=RS_TID!==tid;
  if(changed) saveResearchView();
  RS_TID=tid;
  selectMaterialsTask('rs',tid);
  const state=RESEARCH_VIEWS.get(tid)||{};
  RESEARCH_VIEWS.set(tid,state);
  if(changed){
    resetResearchDetail();
    el('rsTitle').textContent='리서치 불러오는 중…';
    el('rsFollowInput').value=state.draft||sessionStorage.getItem('kindart.research.draft.'+tid)||'';
    clearFiles(el('rsFollowFiles'));
    if(state.files?.length) addFiles(el('rsFollowFiles'),state.files);
    el('rsReport').dataset.sig=''; el('rsFilesOut').dataset.sig='';
    el('rsReport').innerHTML='';
    el('rsReportSelect').innerHTML=''; el('rsReportSelect').dataset.sig=''; el('rsFilesOut').innerHTML='';
    for(const id of ['rsReportDownload','rsReportWord','rsReportPrint']) el(id).hidden=true;
    el('rsReport').scrollTop=state.reportScroll||0;
    el('rsFollowSt').textContent='';
  }
  const seq=++RESEARCH_OPEN_SEQ;
  if(!quiet) navigateUrl('?p=research&tid='+encodeURIComponent(tid));
  localStorage.setItem(winKey('kindartLastResearch'),tid);
  el('rsComposeCard').style.display='none'; el('rsWelcome').style.display='none';
  el('rsDetailCard').style.display='block';
  el('rsDetailCard').classList.add('active');
  document.querySelector('main').classList.add('research-wide');
  bindAttach('rsFollow');
  try{
    const activeP=fetch('/api/ask/active?target='+encodeURIComponent(tid)).then(r=>r.json());
    const filesP=fetch('/api/works/'+encodeURIComponent(tid)+'/files?scope=main').then(r=>{ if(!r.ok) throw new Error('파일 목록을 열지 못했습니다.'); return r.json(); });
    activeP.catch(()=>{}); filesP.catch(()=>{});
    const response=await fetch('/api/works/'+encodeURIComponent(tid));
    const w=await response.json(); if(!response.ok) throw new Error(w.detail||'조회 실패');
    if(seq!==RESEARCH_OPEN_SEQ||RS_TID!==tid) return;
    loadResearchQuestion(tid);
    el('rsTitle').textContent=(w.title||w.question||'리서치').replace(/^리서치:\s*/,'');
    el('rsScope').textContent=w.question||'';
    el('rsBadge').innerHTML=badgeHtml(w.status||'');
    renderEngineRecovery(el('rsRecovery'),w.recovery,tid+':'+(w.run_started||w.updated||''));
    el('rsUsage').textContent=usageText(w.usage)||'';
    const live=w.status==='진행중';
    state.live=live;
    bindJump('rsConversation');
    el('rsStopBtn').style.display=live?'':'none';
    el('rsPromoteBtn').hidden=w.status!=='완료';
    el('rsFollowSend').disabled=live||!!state.sending;
    el('rsFollowSend').textContent=state.sending?'전송 중…':'전송';
    el('rsFollowInput').placeholder=live?'다음 요청을 미리 작성할 수 있습니다. 현재 실행이 끝나면 전송하세요.':'추가 분석이나 수정 요청 (Ctrl/⌘+Enter: 전송, Enter: 줄바꿈)';
    el('rsHistory').historyActivity=w.activity||[];
    loadExecutionHistory(tid,el('rsHistory'));
    renderDraft(el('rsDraft'), live ? (w.draft||'') : '');
    activeP.then(active=>{
      if(seq!==RESEARCH_OPEN_SEQ) return;
      const asks=el('rsAsks'), askSig=(active.items||[]).map(a=>a.id).join(',');
      if(asks.dataset.sig!==askSig){
        asks.dataset.sig=askSig; asks.innerHTML='';
        for(const ask of active.items||[]){ const host=document.createElement('div'); asks.appendChild(host); askWatch(host,ask.id,ask.label).then(()=>{ if(RS_TID===tid) openResearch(tid,true); }).catch(()=>{}); }
      }
    }).catch(e=>{ if(seq===RESEARCH_OPEN_SEQ) el('rsFollowSt').textContent='리서치 조회 실패: '+e.message; });
    const fr=await filesP;
    if(seq!==RESEARCH_OPEN_SEQ) return;
    const paint=async(files,complete)=>{
      const seen=MATERIAL_SEEN.rs;
      if(complete&&seen&&seen.tid===tid&&!seen.full){ for(const f of files) if(f.kind==='working') seen.seen.add(f.rel_path); }
      const fsig=tid+'|'+JSON.stringify(files);
      if(el('rsFilesOut').dataset.sig!==fsig){
        el('rsFilesOut').dataset.sig=fsig;
        el('rsFilesOut').innerHTML=renderFileListHtml(tid,files);
      }
      noteMaterials('rs',tid,files);
      if(complete&&MATERIAL_SEEN.rs?.tid===tid) MATERIAL_SEEN.rs.full=true;
      const reports=files.filter(f=>f.ext==='.md' && f.kind!=='working' && f.kind!=='source').sort((a,b)=>(b.modified||0)-(a.modified||0));
      const select=el('rsReportSelect');
      if(select.dataset.sig!==JSON.stringify(reports)){
        select.dataset.sig=JSON.stringify(reports);
        select.innerHTML=reports.map(f=>'<option value="'+esc(f.rel_path)+'" title="'+esc(f.name)+'">'+esc(answerLabel(f,true))+'</option>').join('');
      }
      const pinned=state.reportPinned?reports.find(f=>f.rel_path===state.report):null;
      const selected=pinned||reports[0];
      if(selected){ select.value=selected.rel_path; state.report=selected.rel_path; await showResearchReport(tid,selected,RESEARCH_OPEN_SEQ); }
      else{ el('rsReport').innerHTML='<div class="report-empty"><h2>'+ (live?'자료를 확인하고 있습니다':'저장된 보고서가 없습니다')+'</h2><p>에이전트 답변과 진행 상황은 대화에서 확인하세요. 저장된 보고서는 여기에 표시됩니다.</p></div>'; el('rsReport').dataset.sig=''; for(const id of ['rsReportDownload','rsReportWord','rsReportPrint']) el(id).hidden=true; }
      select.onchange=()=>{ state.report=select.value; state.reportPinned=true; el('rsReport').dataset.sig=''; showResearchReport(tid,reports.find(f=>f.rel_path===select.value),RESEARCH_OPEN_SEQ); };
    };
    state.mainFiles=fr.files||[];
    if(!fr.more) state.working=null;
    await paint(state.mainFiles.concat(state.working||[]),!fr.more);
    if(seq!==RESEARCH_OPEN_SEQ) return;
    if(fr.more&&!state.fullPending){
      state.fullPending=true;
      fetch('/api/works/'+encodeURIComponent(tid)+'/files').then(r=>r.json()).then(all=>{
        state.working=(all.files||[]).filter(f=>f.kind==='working');
        if(RS_TID===tid) return paint((state.mainFiles||[]).concat(state.working),true);
      }).catch(e=>{ if(RS_TID===tid) el('rsFollowSt').textContent='리서치 조회 실패: '+e.message; })
        .finally(()=>{ state.fullPending=false; });
    }
    if(!quiet) loadResearch();
  }catch(e){
    if(seq!==RESEARCH_OPEN_SEQ) return;
    if(el('rsTitle').textContent==='리서치 불러오는 중…') el('rsTitle').textContent='리서치를 열지 못했습니다';
    el('rsFollowSt').className='status err';
    el('rsFollowSt').textContent='리서치 조회 실패: '+e.message;
  }
}
async function showResearchReport(tid,file,seq){
  const view=el('rsReport');
  const sig=tid+'|'+file.rel_path+'|'+file.modified+'|'+file.size;
  if(view.dataset.sig===sig) return;
  if(view.dataset.path!==file.rel_path){
    view.dataset.path=file.rel_path;
    view.replaceChildren();
    for(const id of ['rsReportDownload','rsReportWord','rsReportPrint']) el(id).hidden=true;
  }
  const url='/api/works/'+encodeURIComponent(tid)+'/files/'+file.rel_path.split('/').map(encodeURIComponent).join('/');
  if(file.size>2*1024*1024){view.textContent='큰 보고서는 파일을 받아 확인하세요.';}
  else{
    let text;
    const current=()=>RS_TID===tid&&seq===RESEARCH_OPEN_SEQ&&RESEARCH_VIEWS.get(tid)?.report===file.rel_path;
    try{
      const r=await fetch(url); if(!r.ok) throw new Error();
      text=await r.text();
    }catch(e){
      if(current()){ view.textContent='보고서를 열지 못했습니다.'; view.dataset.sig=''; }
      return;
    }
    if(!current()) return;
    const scroll=view.scrollTop;
    view.innerHTML=renderMarkdown(text,{tid,dir:file.rel_path.includes('/')?file.rel_path.slice(0,file.rel_path.lastIndexOf('/')):''}); view.scrollTop=scroll || RESEARCH_VIEWS.get(tid)?.reportScroll || 0;
  }
  view.dataset.sig=sig;
  const link=el('rsReportDownload'); link.href=url+'?download=true'; link.hidden=false;
  const ex='/api/works/'+encodeURIComponent(tid)+'/export/'+file.rel_path.split('/').map(encodeURIComponent).join('/');
  const word=el('rsReportWord'), prt=el('rsReportPrint');
  const textDoc=/\.(md|markdown|txt)$/i.test(file.rel_path);
  word.href=ex+'?format=docx'; word.hidden=!textDoc;
  prt.href=ex+'?format=print'; prt.hidden=!textDoc;
}

function loadResearchQuestion(tid){
  return loadQuestionCard(tid, el('rsQuestion'), async(ans,qText)=>{
    const fd=new FormData();
    fd.append('question','질문 "'+qText+'" 에 대한 답: '+ans+'\n이 답대로 이어서 진행하라.');
    const pk=pickEngine('rf'); fd.append('engine',pk.engine); fd.append('model',pk.model);
    const r=await fetch('/api/research/'+tid+'/followup',{method:'POST',body:fd});
    const d=await r.json().catch(()=>({}));
    if(!r.ok) throw new Error(formatErrorMsg(d.detail,'보내지 못했습니다'));
    if(RS_TID===tid) openResearch(tid);
    loadResearch();
  });
}
function handleFollowKey(ev){
  submitShortcut(ev, ()=>sendFollowup(null));
}

async function sendFollowup(btn){
  const inp=el('rsFollowInput'), st=el('rsFollowSt');
  const q=(inp.value||'').trim();
  if(!RS_TID){ st.className='status err'; st.textContent='리서치를 먼저 선택하세요.'; return; }
  if(!q){ st.className='status err'; st.textContent='질문을 입력하세요.'; return; }
  const tid=RS_TID;
  return guard('followup:'+tid, ()=>{
    const view=RESEARCH_VIEWS.get(tid), send=btn||el('rsFollowSend');
    if(send.disabled||!view||view.sending) return;
    const draft=inp.value;
    let accepted=false;
    view.sending=true;
    return busy(send,'전송 중…',async()=>{
      st.className='status'; st.textContent='전송 중…';
      try{
        const fd=new FormData(); fd.append('question', q);
        const pk=pickEngine('rf'); fd.append('engine',pk.engine); fd.append('model',pk.model);
        const fi=el('rsFollowFiles');
        const sentFiles=Array.from(fi.files);
        for(const f of sentFiles) fd.append('files', f);
        const r=await fetch('/api/research/'+tid+'/followup',{method:'POST',body:fd});
        const d=await r.json(); if(!r.ok)throw new Error(d.detail||r.status);
        accepted=true;
        if(RS_TID===tid) saveResearchView();
        view.reportPinned=false;
        if(view.draft===draft){
          view.draft='';
          sessionStorage.removeItem('kindart.research.draft.'+tid);
        }
        view.files=(view.files||[]).filter(f=>!sentFiles.includes(f));
        if(RS_TID!==tid){ loadResearch(); return; }
        inp.value=view.draft;
        clearFiles(fi);
        if(view.files.length) addFiles(fi,view.files);
        if(d.run_id){
          el('rsHistory').historyReveal={tid,id:d.run_id};
          researchPane('activity');
        }
        sayOk(st,'질문을 전송했습니다 · 이전 결과를 참고해 리서치 진행'
          +((d.attachments&&d.attachments.length)?(' · 첨부 '+d.attachments.length+'개'):''));
        openResearch(RS_TID); loadResearch();
        if(RS_POLL) clearTimeout(RS_POLL);
        RS_POLL=setTimeout(()=>{ loadResearch(); if(RS_TID) openResearch(RS_TID,true); }, 3000);
      }catch(e){ if(RS_TID===tid){ st.className='status err'; st.textContent=e.message; } }
    },()=>{
      view.sending=false;
      if(RS_TID===tid){ send.textContent='전송'; send.disabled=accepted||!!view.live; }
    });
  });
}

async function checkOnboarding(){
  if(sessionStorage.getItem('kindart_ob_dismissed'))return;
  if(new URLSearchParams(location.search).get('p')==='guide')return;
  try{
    const d=await (await fetch('/api/settings')).json();
    const sec=d.secrets||{};
    const hasDart=(sec.opendart_api_keys||[]).length>0;
    OB_CLI=d.engine_cli||{};
    const subOk=((d.cli_only||[]).indexOf(d.engine)>=0)
      && !!OB_CLI[(OB_PROVIDERS[d.engine]||{}).cli];
    const hasLlm=!!(sec.gemini_api_key||sec.anthropic_api_key||sec.openai_api_key
      ||sec.solar_api_key||d.engine==='ollama'||subOk
      ||OB_CLI.claude||OB_CLI.gemini);
    let place=null;
    try{ const pd=await (await fetch('/api/settings/install')).json(); if(pd.ok&&pd.needed) place=pd; }catch(e){}
    if((place||!hasDart||!hasLlm)&&!SPLIT_WIN){
      const ob=el('onboardingModal');
      if(ob){
        obPlaceShow(place);
        const sel=el('obEngine');
        if(sel && d.engine && OB_PROVIDERS[d.engine]) sel.value=d.engine;
        obEngineChange();
        ob.style.display='flex';
      }
    }
  }catch(e){}
}

let OB_PLACE=null, OB_MOVED=false;
function obJoin(parent){
  const p=String(parent||'').trim(); if(!p) return '';
  const sep=(p.indexOf('\\')>=0||/^[A-Za-z]:/.test(p))?'\\':'/';
  return p.replace(/[\\/]+$/,'')+sep+'KINDart';
}
function obPlaceShow(place){
  OB_PLACE=place; const box=el('obPlace'); if(!box) return;
  box.style.display=place?'':'none';
  el('obNumDart').textContent=place?'2':'1'; el('obNumLlm').textContent=place?'3':'2';
  if(!place) return;
  el('obPlaceName').textContent=place.program?'설치 폴더':'작업 폴더';
  el('obTargetName').textContent=place.program?'설치 위치':'저장 위치';
  el('obParent').value=place.parent; obParentChange();
}
function obParentChange(){ el('obTarget').textContent=obJoin(el('obParent').value); }
function obParentDefault(){ if(!OB_PLACE) return; el('obParent').value=OB_PLACE.parent; el('obBrowse').style.display='none'; obParentChange(); }
async function obBrowse(path){
  const box=el('obBrowse');
  if(path===undefined && box.style.display!=='none'){ box.style.display='none'; return; }
  const want=path===undefined?el('obParent').value.trim():path;
  let d;
  try{
    let r=await fetch('/api/settings/install/browse?path='+encodeURIComponent(want));
    if(!r.ok && path===undefined) r=await fetch('/api/settings/install/browse');
    d=await r.json(); if(!r.ok) throw new Error(d.detail||r.status);
  }catch(e){ box.style.display=''; box.textContent=e.message; return; }
  el('obParent').value=d.path; obParentChange();
  box.textContent=''; box.style.display='';
  const item=(label,to)=>{ const b=document.createElement('button'); b.type='button';
    b.style.cssText='display:block;width:100%;text-align:left;padding:6px 8px;font-size:13px;border:0;background:none;cursor:pointer';
    b.textContent=label; b.onclick=()=>obBrowse(to); box.appendChild(b); };
  if((d.roots||[]).length>1) d.roots.forEach(r=>item(r,r));
  if(d.up) item('.. 위 폴더',d.up);
  const sep=(d.path.indexOf('\\')>=0)?'\\':'/';
  (d.dirs||[]).forEach(n=>item(n,d.path.replace(/[\\/]+$/,'')+sep+n));
  if(!(d.dirs||[]).length && !d.up){ const m=document.createElement('div'); m.className='muted'; m.style.cssText='padding:6px 8px;font-size:13px'; m.textContent='하위 폴더 없음'; box.appendChild(m); }
}
async function obRestart(st){
  st.className='status'; st.textContent='새 위치에서 다시 시작 중';
  const r=await fetch('/api/settings/install/restart',{method:'POST'});
  if(!r.ok){ const d=await r.json().catch(()=>({})); throw new Error(d.detail||r.status); }
  await new Promise(resolve=>setTimeout(resolve,3000));
  for(let i=0;i<120;i++){
    try{
      const health=await fetch('/health',{cache:'no-store',signal:AbortSignal.timeout(1500)});
      const info=await health.json();
      if(health.ok && info.app==='kindart'){ location.reload(); return; }
    }catch(_){}
    await new Promise(resolve=>setTimeout(resolve,1000));
  }
  throw new Error('다시 연결하지 못했습니다. 새 위치의 KINDart 실행파일을 여세요.');
}

function obMissingKeys(){
  const dart=((el('obDartKey')||{}).value||'').trim();
  const eng=((el('obEngine')||{}).value||'');
  const llm=((el('obLlmKey')||{}).value||'').trim();
  const miss=[];
  if(!dart) miss.push(['DART OpenAPI 키','공시 조회·유사사례·상장사 재무가 모두 막힙니다']);
  const noKey=(eng==='ollama'||(OB_PROVIDERS[eng]&&!OB_PROVIDERS[eng].secret));
  if(!noKey && !llm) miss.push(['LLM공급자 API 키','리서치·자동 작업·문서 작성이 모두 막힙니다']);
  return miss;
}
function closeOnboarding(force){
  const miss=obMissingKeys();
  if(miss.length && !force){ obWarn(miss); return; }
  sessionStorage.setItem('kindart_ob_dismissed','true');
  const ob=el('onboardingModal');
  if(ob)ob.style.display='none';
}
function obWarn(miss){
  const st=el('obSt'); if(!st)return;
  st.className=''; st.innerHTML='';
  const box=document.createElement('div');
  box.style.cssText='border:2px solid var(--urgent);background:var(--urgent-bg);'
    +'border-radius:10px;padding:12px 14px';
  const h=document.createElement('div');
  h.style.cssText='font-weight:700;font-size:13.5px;color:var(--urgent);margin-bottom:6px';
  h.textContent='키 없이 시작하면 쓸 수 없는 기능이 있습니다';
  box.appendChild(h);
  const ul=document.createElement('ul');
  ul.style.cssText='margin:0;padding-left:18px;font-size:13px;line-height:1.6';
  miss.forEach(([k,v])=>{
    const li=document.createElement('li');
    li.innerHTML='<b>'+esc(k)+'</b> 없음: '+esc(v);
    ul.appendChild(li);
  });
  box.appendChild(ul);
  const p=document.createElement('div');
  p.className='muted';
  p.style.cssText='font-size:12.5px;margin-top:8px';
  p.textContent='API 키는 환경설정에서 나중에 등록할 수 있습니다.';
  box.appendChild(p);
  const row=document.createElement('div');
  row.className='row';
  row.style.cssText='gap:8px;margin-top:10px;justify-content:flex-end';
  const back=document.createElement('button');
  back.type='button'; back.className='pri'; back.textContent='돌아가서 입력';
  back.style.cssText='padding:6px 14px;font-size:13px';
  back.onclick=()=>{ st.innerHTML=''; (el('obDartKey')||{focus(){}}).focus(); };
  const go=document.createElement('button');
  go.type='button'; go.textContent='나중에 설정';
  go.style.cssText='padding:6px 14px;font-size:13px;color:var(--urgent);border-color:var(--urgent)';
  go.onclick=()=>closeOnboarding(true);
  row.appendChild(back); row.appendChild(go);
  box.appendChild(row);
  st.appendChild(box);
  box.scrollIntoView({block:'nearest'});
}

let OB_CLI={};
const OB_PROVIDERS={
  claude_code:{secret:'', hint:'', cli:'claude', url:'https://code.claude.com/docs/en/setup',
               note:'Claude Pro·Max 구독으로 실행합니다.', app:'Claude 데스크톱 앱'},
  codex:{secret:'', hint:'', cli:'codex', url:'https://learn.chatgpt.com/docs/codex/cli',
         note:'ChatGPT 구독으로 실행합니다.', app:'ChatGPT·Codex 앱'},
  antigravity:{secret:'', hint:'', cli:'agy', url:'https://antigravity.google/docs/cli/headless',
               note:'Antigravity에 로그인한 구글 계정으로 실행합니다.', app:'Antigravity 앱'},
  gemini:{secret:'gemini_api_key', hint:'AIza… 로 시작하는 키', url:'https://aistudio.google.com/apikey'},
  anthropic:{secret:'anthropic_api_key', hint:'Claude API 키 (sk-ant-api…) · 구독과 다릅니다', url:'https://console.anthropic.com/settings/keys'},
  openai:{secret:'openai_api_key', hint:'sk-… 로 시작하는 키', url:'https://platform.openai.com/api-keys'},
  solar:{secret:'solar_api_key', hint:'up_… 로 시작하는 키', url:'https://console.upstage.ai/api-keys'},
  ollama:{secret:'', hint:'', url:'https://ollama.com/download'},
};

function obEngineChange(){
  const p=OB_PROVIDERS[el('obEngine').value]||OB_PROVIDERS.gemini;
  const inp=el('obLlmKey'), cap=el('obKeyCap');
  if(!p.secret){
    inp.value=''; inp.disabled=true; inp.placeholder='키가 필요 없습니다';
    const has=(OB_CLI||{})[p.cli];
    cap.innerHTML = p.note
      ? (esc(p.note)+' '
         + (p.cli ? (has===false
              ? '<b style="color:var(--urgent)">'+esc(p.cli)+' 가 설치돼 있지 않습니다</b> '
                +(p.app?'('+esc(p.app)+'이 있어도 CLI는 따로 설치해야 합니다) ':'')
                +'<button type="button" id="obInstall">설치</button> '
              : (has===true ? '<span style="color:var(--ok)">'+esc(p.cli)+' 확인됨</span> ' : '')) : '')
         + '<a href="/?p=guide#guideCli" target="_blank" rel="noopener">설치 방법</a>'
         + '<span class="status" id="obInstallSt"></span>')
      : ('이 컴퓨터에서 모델을 직접 돌립니다 · 키도 요금도 없습니다. '
         +'<a href="'+p.url+'" target="_blank" rel="noopener">Ollama 설치</a> 후 모델을 받아 두세요.');
    const ib=el('obInstall');
    if(ib) ib.onclick=()=>openCliInstall(el('obEngine').value,ib,el('obInstallSt'));
    return;
  }
  inp.disabled=false; inp.placeholder=p.hint;
  cap.innerHTML='<a href="'+p.url+'" target="_blank" rel="noopener">API 키 발급</a> · 나중에 등록 가능';
}

window.addEventListener('focus', async()=>{
  const ob=el('onboardingModal'); if(!ob||ob.style.display!=='flex') return;
  try{ const d=await (await fetch('/api/settings')).json(); OB_CLI=d.engine_cli||OB_CLI; obEngineChange(); }catch(e){}
});

async function saveOnboarding(btn){
  return busy(btn,'저장 중…',async()=>{
    const dartKey=el('obDartKey').value.trim();
    const engine=el('obEngine').value;
    const llmKey=el('obLlmKey').value.trim();
    const st=el('obSt');

    st.className='status';
    st.textContent='저장 중…';

    let secretsPatch={};
    if(dartKey)secretsPatch.opendart_api_keys=dartKey;
    const prov=OB_PROVIDERS[engine];
    if(llmKey && prov && prov.secret) secretsPatch[prov.secret]=llmKey;

    const body={
      engine: engine,
      runner: 'local',
      secrets: secretsPatch
    };
  
    try{
      if(OB_PLACE){
        const pr=await fetch('/api/settings/install',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({parent:el('obParent').value.trim()})});
        const pd=await pr.json();
        if(!pr.ok)throw new Error(pd.detail||pr.status);
        OB_MOVED=!!pd.moved; obPlaceShow(null);
      }
      if(OB_MOVED) body.defer_setup=true;
      const r=await fetch('/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
      const res=await r.json();
      if(!r.ok)throw new Error(res.detail||r.status);
      if(OB_MOVED){ await obRestart(st); return; }
      sayOk(st,'키와 설정을 저장했습니다');
      setTimeout(()=>{
        closeOnboarding();
        loadStatus();
        loadSettings();
      }, 800);
    }catch(e){
      st.className='status err';
      st.textContent='저장 실패: '+e.message;
    }
  });
}

loadStatus();loadHome();checkOnboarding();updateBanner();loadWhatsNew();
window.addEventListener('beforeunload', e=>{ if(settingsDirty()){ e.preventDefault(); e.returnValue=''; } });
async function restoreRoute(){
  const q=new URLSearchParams(location.search);
  const route=q.get('p')||'home';
  const p=route==='newwork'?'works':route;
  if(!document.querySelector('.panel[data-panel="'+CSS.escape(p)+'"]')) return;
  if(!leaveSettingsOk(p)){
    const current=document.querySelector('.panel.on').dataset.panel;
    history.pushState(null,'','?p='+current); return;
  }
  ROUTE_REPLAY=true;
  try{
    showTab(route);
    const tid=q.get('tid');
    if(p==='works'){ if(q.get('create')==='1')newWork();else if(tid)await openWork(tid);else if(route!=='newwork')closeWork();else{const last=localStorage.getItem(winKey('kindart.documentLast'));if(last)await openWork(last);} }
    if(p==='research'){ if(tid) await openResearch(tid); else newResearch(); }
    const kw=q.get('q');
    if(p==='search'&&kw){ el('evQ').value=kw; runUnifiedSearch(); }
    if(p==='guide' && ['#guideStructure','#guideStart','#guideDetails','#guideCli'].includes(location.hash)){
      const target=el(location.hash.slice(1));
      if(target && target.tagName==='DETAILS') target.open=true;
      requestAnimationFrame(()=>target?.scrollIntoView({block:'start'}));
    }
  }finally{ ROUTE_REPLAY=false; }
}
window.addEventListener('popstate', restoreRoute);
restoreRoute();


function renderDraft(box, text){
  if(!box) return;
  const t=String(text||'');
  box.hidden=!t;
  if(box.dataset.sig===t) return;
  box.dataset.sig=t;
  box.innerHTML=t?('<div class="research-draft-label">답변 작성 중</div>'+renderMarkdown(t)):'';
}

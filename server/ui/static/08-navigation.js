function closeFormPicker(){ el('pickerModal').style.display='none'; }

let PICKER_MODE='start';
function openFormPicker(){
  PICKER_MODE='select';
  el('pkQ').value=''; el('pkHits').className='muted';
  el('pkHits').textContent='찾을 서식 이름을 입력하세요.';
  el('pkMeta').textContent='';
  el('pickerModal').style.display='flex';
  setTimeout(()=>el('pkQ').focus(), 50);
}

async function pickerSearch(){
  const q=(el('pkQ').value||'').trim(), box=el('pkHits');
  if(!q)return;
  box.className='muted'; box.textContent='찾는 중…';
  try{
    const d=await (await fetch('/api/search?q='+encodeURIComponent(q)+'&limit=30')).json();
    const forms=d.forms||[];
    el('pkMeta').textContent='"'+q+'" · '+forms.length+'건';
    box.innerHTML=''; box.className='';
    if(!forms.length){ box.className='muted'; box.textContent='찾은 서식이 없습니다.'; return; }
    forms.forEach(f=>{
      const r=document.createElement('div');
      r.style.cssText='display:flex;gap:8px;align-items:center;padding:5px 2px;border-bottom:1px solid var(--line);font-size:13px';
      const c=document.createElement('span');
      c.className='muted'; c.style.cssText='width:56px;font-variant-numeric:tabular-nums';
      c.textContent=f.code; r.appendChild(c);
      const nm=document.createElement('span');
      nm.style.cssText='flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap';
      nm.textContent=f.name; r.appendChild(nm);
      const au=document.createElement('span');
      au.innerHTML=badgeHtml(f.dest || (f.kind==='krx'?'거래소':'금감원')); r.appendChild(au);
      const pv=document.createElement('button');
      pv.type='button'; pv.style.cssText='font-size:12px;padding:2px 8px';
      pv.textContent='미리보기';
      pv.onclick=()=>openFormPreview(f.code, f.kind, f.name, pv);
      r.appendChild(pv);
      const go=document.createElement('button');
      go.type='button'; go.className='pri';
      go.style.cssText='font-size:12px;padding:2px 10px';
      go.textContent = PICKER_MODE==='select' ? '선택' : '이 서식으로 시작';
      go.onclick=async()=>{
        closeFormPicker();
        if(PICKER_MODE==='select'){ wkSetForm(f.code, f.kind, f.name); return; }
        await startWorkFromForm(f.code, f.kind, go);
      };
      r.appendChild(go);
      box.appendChild(r);
    });
  }catch(e){ box.className='muted'; box.textContent='검색 실패: '+e.message; }
}

function closeCorpModal(){ el('corpModal').style.display='none'; }

async function corpSearch(){
  const q=el('stName').value.trim(); const box=el('corpHits'); const st=el('stSt');
  if(!q){ st.className='status err'; st.textContent='회사명을 입력하세요.'; return; }
  st.className='status'; st.textContent='DART 검색 중…';
  try{
    const r=await fetch('/api/dart/corp-search?q='+encodeURIComponent(q));
    const d=await r.json();
    if(!r.ok)throw new Error(d.detail||r.status);
    if(!d.results.length){ st.textContent='검색 결과 없음'; return; }
    st.textContent='';
    el('corpMeta').textContent='"'+q+'" · '+d.results.length+'건';
    box.innerHTML='';
    d.results.forEach(x=>{
      const b=document.createElement('button');
      b.type='button';
      b.style.cssText='display:block;width:100%;text-align:left;margin:0 0 6px;padding:9px 12px;font-size:13.5px';
      b.textContent=x.corp_name+'   '+(x.stock_code?('상장 '+x.stock_code):'비상장')+' · '+x.corp_code;
      b.onclick=()=>pickCorp(x.corp_code, x.corp_name);
      box.appendChild(b);
    });
    el('corpModal').style.display='flex';
  }catch(e){ st.className='status err'; st.textContent=e.message; }
}

function pickCorp(code,name){
  el('stCorp').value=code; el('stName').value=name;
  el('stCorpHint').textContent=name;
  closeCorpModal();
  el('stSt').className='status';
  sayOk(el('stSt'),''+name+' 선택됨 · 저장을 눌러 반영하세요');
}

function navToggle(){el('app').classList.toggle('nav-open');}
function navClose(){el('app').classList.remove('nav-open');}
let EVENTS=[];
function num(v){return (v===null||v===undefined||v==='')?'':Number(v).toLocaleString('ko-KR');}
function xbTable(cols,head){
  const t=document.createElement('table');
  t.style.cssText='width:100%;border-collapse:collapse;font-size:13px';
  const tr=document.createElement('tr');
  [head].concat(cols).forEach((c,i)=>{
    const th=document.createElement('th');
    th.textContent=c;
    th.style.cssText='text-align:'+(i?'right':'left')+';padding:6px 8px;border-bottom:1px solid var(--line);color:var(--muted);font-weight:600;white-space:nowrap';
    tr.appendChild(th);
  });
  t.appendChild(tr);return t;
}
async function loadXbrl(){
  const box=el('xbGrid'),st=el('xbSt');
  box.textContent='불러오는 중…';st.className='status';st.textContent='';
  try{
    const q='statement='+el('xbStmt').value+'&fs_type='+el('xbFs').value;
    const d=await (await fetch('/api/xbrl/grid?'+q)).json();
    box.innerHTML='';
    if(!d.rows||!d.rows.length){
      box.textContent='매핑된 계정이 없습니다 · 위에서 계정 매핑 자료를 가져오세요.';
      return;
    }
    const t=xbTable(d.columns,'계정 / 원소');
    d.rows.forEach(r=>{
      const tr=document.createElement('tr');
      const td=document.createElement('td');
      td.style.cssText='padding:6px 8px;border-bottom:1px solid var(--line);padding-left:'+(8+r.depth*16)+'px';
      const b=document.createElement('div');b.textContent=r.label;
      const e=document.createElement('div');
      e.className='muted';e.style.fontSize='11.5px';
      e.textContent=(r.prefix?r.prefix+':':'')+r.element+(r.status==='draft'?' · 초안':'');
      td.appendChild(b);td.appendChild(e);tr.appendChild(td);
      d.columns.forEach(c=>{
        const v=document.createElement('td');
        v.style.cssText='padding:6px 8px;border-bottom:1px solid var(--line);text-align:right;font-variant-numeric:tabular-nums';
        v.textContent=num((r.values[c]||{}).amount);
        tr.appendChild(v);
      });
      t.appendChild(tr);
    });
    box.appendChild(t);
    st.textContent=d.row_count+'개 원소 · '+d.columns.length+'개 기간';
  }catch(e){box.textContent='조회 실패: '+e.message;}
}
async function loadXbrlNotes(){
  const box=el('xbNotes');box.textContent='불러오는 중…';
  try{
    const d=await (await fetch('/api/xbrl/notes')).json();
    box.innerHTML='';
    if(!d.groups||!d.groups.length){
      box.textContent='주석 자료가 없습니다 · 위에서 주석 자료를 가져오세요.';
      return;
    }
    d.groups.forEach(g=>{
      const h=document.createElement('div');
      h.style.cssText='font-weight:600;margin:12px 0 4px';
      h.textContent=g.note_id+' ('+g.row_count+'행)';
      box.appendChild(h);
      const t=xbTable(d.columns,'원소');
      g.rows.forEach(r=>{
        const tr=document.createElement('tr');
        const td=document.createElement('td');
        td.style.cssText='padding:6px 8px;border-bottom:1px solid var(--line)';
        const b=document.createElement('div');b.textContent=r.note||r.element;
        const e=document.createElement('div');
        e.className='muted';e.style.fontSize='11.5px';
        e.textContent=r.element+(r.dims?' · '+r.dims:'');
        td.appendChild(b);td.appendChild(e);tr.appendChild(td);
        d.columns.forEach(c=>{
          const v=document.createElement('td');
          v.style.cssText='padding:6px 8px;border-bottom:1px solid var(--line);text-align:right;font-variant-numeric:tabular-nums';
          const cell=r.values[c]||{};
          v.textContent=(r.kind==='textblock')?(cell.value||''):num(cell.value);
          tr.appendChild(v);
        });
        t.appendChild(tr);
      });
      box.appendChild(t);
    });
  }catch(e){box.textContent='조회 실패: '+e.message;}
}
async function inspectXbrl(btn){
  return busy(btn,'검사 중…',async()=>{
    const f=el('xbFile').files[0],st=el('xbIsSt'),box=el('xbIssues');
    if(!f){st.className='status err';st.textContent='파일을 선택하세요.';return;}
    st.className='status';st.textContent='검사 중…';box.innerHTML='';
    try{
      const fd=new FormData();fd.append('file',f);
      const r=await fetch('/api/xbrl/inspect',{method:'POST',body:fd});
      const d=await r.json();
      if(!r.ok)throw new Error(d.detail||'검사 실패');
      sayOk(st,''+d.verdict+' · fact '+d.fact_count+'건 · 택소노미 '+d.taxonomy);
      if(!d.issues.length){
        const p=document.createElement('div');p.className='muted';
        p.textContent='자체 점검 항목에서 발견된 문제가 없습니다.';box.appendChild(p);return;
      }
      d.issues.forEach(i=>{
        const c=document.createElement('div');
        const tone=i.severity==='error'?'urgent':'soon';
        c.style.cssText='border:1px solid color-mix(in srgb,var(--'+tone+') 30%,transparent);background:var(--'+tone+'-bg);border-radius:8px;padding:8px 10px;margin-bottom:6px';
        const h=document.createElement('div');
        h.style.cssText='font-weight:600;font-size:13px';
        h.textContent='['+i.severity_ko+'] '+i.title;
        const m=document.createElement('div');
        m.className='muted';m.style.fontSize='12.5px';m.textContent=i.message;
        c.appendChild(h);c.appendChild(m);box.appendChild(c);
      });
    }catch(e){st.className='status err';st.textContent=e.message;}
  });
}
function settingsDirty(){
  return SET_BASE!==null && setSnapshot()!==SET_BASE;
}
function leaveSettingsOk(p){
  const cur=document.querySelector('.panel.on');
  if(p==='settings' || !cur || cur.dataset.panel!=='settings') return true;
  if(!settingsDirty()) return true;
  if(!confirm('저장하지 않은 변경사항이 있습니다. 그대로 나갈까요?')) return false;
  markSettingsClean();
  return true;
}
const PANEL_SCROLL = new Map();
let ROUTE_REPLAY=false;
function navigateUrl(url){
  if(!ROUTE_REPLAY && location.search!==url) history.pushState(null,'',url);
}
const SHOW_CALENDAR=false;
const TOOL_PANELS=['convert','search','autos','xbrl'];
function setTools(open, remember){
  const list=el('sbToolsList'), btn=el('sbToolsBtn'); if(!list||!btn) return;
  list.classList.toggle('closed', !open); btn.setAttribute('aria-expanded', open?'true':'false');
  if(remember){ try{ localStorage.setItem('kindart.toolsOpen', open?'1':'0'); }catch(e){} }
}
function toggleTools(){ const l=el('sbToolsList'); setTools(l?l.classList.contains('closed'):false, true); }
function markNav(key){
  document.querySelectorAll('.sbi[data-p]').forEach(t=>t.setAttribute('aria-selected', t.dataset.p===key?'true':'false'));
  const tg=el('sbToolsBtn'); if(tg) tg.classList.toggle('has-active', TOOL_PANELS.includes(key));
  if(TOOL_PANELS.includes(key)) setTools(true,false);
}
(function initTools(){ let o=false; try{ o=localStorage.getItem('kindart.toolsOpen')==='1'; }catch(e){} setTools(o,false); })();
function showTab(p){
  let view=p;
  if(p==='newwork') p='works';
  if(p==='cal' && !SHOW_CALENDAR){ p='home'; view='home'; }
  if(!leaveSettingsOk(p)) return;
  const previous=document.querySelector('.panel.on');
  if(previous?.dataset.panel==='research') saveResearchView();
  if(previous?.dataset.panel==='works') saveDocumentView();
  document.querySelector('main').classList.toggle('research-wide',p==='research');
  if(previous) PANEL_SCROLL.set(previous.dataset.panel, window.scrollY);
  markNav(view==='newwork'?'newwork':p);
  navClose();
  document.querySelectorAll('.panel').forEach(x=>x.classList.toggle('on',x.dataset.panel===p));
  navigateUrl('?p='+(view==='newwork'?'newwork':p)+(view==='newwork'&&WK.tid?('&tid='+encodeURIComponent(WK.tid)):(p==='research'&&RS_TID?('&tid='+encodeURIComponent(RS_TID)):'')));
  requestAnimationFrame(()=>window.scrollTo(0,PANEL_SCROLL.get(p)||0));
  const rail=!['home','guide'].includes(p);
  el('app').classList.toggle('rail',rail); document.querySelector('main').classList.toggle('wide',rail);
  if(p==='works'){
    bindNwDrop();
    if(view==='newwork') openDocumentHome();
    else closeWork(false);
  }
  if(p==='home')loadHome();
  if(p==='guide')renderSetup(el('guideSetup'), el('guideSetupCard'), true);
  if(p==='search'){ runUnifiedSearch(); }
  if(p==='cal')loadCalendar();
  if(p==='research'){ bindAttach('rs'); loadResearch(); if(RS_TID) openResearch(RS_TID,true); }
  if(p==='autos'){ loadAutos(); }
  if(p==='xbrl'){loadXbrl();loadXbrlNotes();}
  if(p==='settings'){ loadUpdate();loadSkills();loadAgentSkills();loadMcp();loadShared();loadDatasets();loadCompanyStatus();loadGuideStats();loadTaxonomyStats();pollForms();loadSetupStatus();loadMemory();loadStatus();loadSettings();}
}
let ACTIVE_CAT = '전체';


let FP_RESOLVE=null;

function closeFormPick(){
  el('formPickModal').style.display='none';
  if(FP_RESOLVE){ const f=FP_RESOLVE; FP_RESOLVE=null; f(null); }
}

function pickForm(cands, want){
  el('fpMeta').textContent='"'+want+'" 에 해당하는 서식이 여러 개입니다';
  const body=el('fpBody'); body.innerHTML='';
  cands.forEach(c=>{
    const row=document.createElement('button');
    row.type='button';
    row.style.cssText='display:block;width:100%;text-align:left;margin:0 0 6px;padding:9px 12px;font-size:13.5px';
    row.textContent=c.name+'  ('+c.code+')'+(c.held===false?'  · 미보유':'');
    row.onclick=()=>{ el('formPickModal').style.display='none';
      const f=FP_RESOLVE; FP_RESOLVE=null; if(f)f(c); };
    body.appendChild(row);
  });
  el('formPickModal').style.display='flex';
  return new Promise(res=>{ FP_RESOLVE=res; });
}


function toggleAdvSettings(h){
  const b=el('advSettings'); const open=b.style.display==='none';
  b.style.display=open?'block':'none';
  const a=el('advArrow'); if(a)a.classList.toggle('open',open);
}


async function calcDeadlineByBtn(btn){
  const eid=btn.dataset.eid;
  const card=btn.closest('.tree-evt');
  if(!card)return;
  const base=el('evBase').value.trim()||new Date().toISOString().slice(0,10);
  const out=card.querySelector('.evout');
  out.innerHTML='<div class="muted">기한 계산 중…</div>';
  try{
    const d=await (await fetch('/api/deadlines?event='+encodeURIComponent(eid)+'&base='+encodeURIComponent(base))).json();
    let html='<div style="background:#fff;border:1px solid var(--line);padding:10px;border-radius:8px">'
      +'<div style="font-weight:700;margin-bottom:6px">기준일 '+esc(d.baseDate)+' 기준 법정 기한</div>';
    (d.disclosures||[]).forEach(x=>{
      html+='<div style="font-size:13px;padding:3px 0">· <b>'+esc(x.name)+'</b> → <b style="color:var(--primary)">'+esc(x.deadline||'-')+'</b> <span class="muted">('+esc(x.deadlineLabel||'')+')</span></div>';
    });
    html+='</div>';
    out.innerHTML=html;
    const keep=(d.disclosures||[]).filter(x=>x.deadline);
    if(keep.length){
      const bar=document.createElement('div');
      bar.className='row'; bar.style.cssText='margin-top:8px;gap:8px;align-items:center';
      const b=document.createElement('button');
      b.type='button'; b.style.fontSize='12.5px';
      b.textContent='이 기한들을 일정에 추가 ('+keep.length+'건)';
      b.onclick=()=>saveDeadlines(keep, d.baseDate, b);
      bar.appendChild(b);
      const note=document.createElement('span');
      note.className='muted'; note.style.fontSize='12px';
      note.textContent='기한·일정 화면에 남습니다';
      bar.appendChild(note);
      out.appendChild(bar);
    }
  }catch(err){
    out.innerHTML='<div class="status err">기한 계산 실패: '+esc(err.message)+'</div>';
  }
}

async function loadSimilarByBtn(btn){
  const sname=btn.dataset.sname;
  const cat=btn.dataset.cat;
  const dty=btn.dataset.dty;
  const card=btn.closest('.tree-evt');
  if(!card)return;
  const out=card.querySelector('.evout');
  out.innerHTML='<div class="muted">DART 유사 사례 조회 중…</div>';
  try{
    const r=await fetch('/api/similar?name='+encodeURIComponent(sname)+'&category='+encodeURIComponent(cat)+'&detail_ty='+encodeURIComponent(dty));
    const d=await r.json();
    if(!r.ok)throw new Error(d.detail||r.status);
    const all=d.all||[];
    if(!all.length){
      out.innerHTML='<div class="muted" style="padding:6px">최근 1년간 유사 사례를 찾지 못했습니다.</div>';
      return;
    }
    let html='<div style="background:#fff;border:1px solid var(--line);padding:10px;border-radius:8px">'
      +'<div style="font-weight:700;margin-bottom:6px">최근 타사 유사 공시 사례 ('+all.length+'건)</div>';
    all.slice(0,10).forEach(x=>{
      html+='<div style="font-size:13px;padding:3px 0">· <a href="'+esc(x.url)+'" target="_blank" rel="noopener" style="color:var(--primary);text-decoration:underline"><b>'+esc(x.reportNm)+'</b></a> <span class="muted">'+esc(x.company)+' · '+esc(x.date)+'</span></div>';
    });
    html+='</div>';
    out.innerHTML=html;
  }catch(err){
    out.innerHTML='<div class="status err">유사사례 조회 실패: '+esc(err.message)+'</div>';
  }
}

async function loadPickModels(prefix){
  const eng=el(prefix+'Eng'), mdl=el(prefix+'Mdl');
  if(!eng||!mdl)return;
  mdl.innerHTML='<option value="">'+(eng.value?'기본 모델':'설정 모델')+'</option>';
  mdl.dataset.filledFor='';
  mdl.onchange=()=>pickTierNote(prefix);
  await pickTierNote(prefix);
}
async function fillPickModels(prefix,settingsEngine){
  const eng=el(prefix+'Eng'), mdl=el(prefix+'Mdl');
  if(!eng||!mdl)return;
  const picked=eng.value, key=picked||('='+(settingsEngine||''));
  if(mdl.dataset.filledFor===key)return;
  mdl.dataset.filledFor=key;
  try{
    const d=await (await fetch('/api/settings/models?engine='+encodeURIComponent(picked))).json();
    if(eng.value!==picked)return;
    const keep=mdl.value;
    const mine=picked?'':(d.current||d.default||'');
    while(mdl.options.length>1)mdl.remove(1);
    (d.models||[]).forEach(m=>{ if(m.id!==mine)mdl.add(new Option(m.label||m.id,m.id)); });
    if(picked&&d.default)mdl.options[0].textContent=d.default;
    if([...mdl.options].some(o=>o.value===keep))mdl.value=keep;
  }catch(e){ mdl.dataset.filledFor=''; }
}
const PICK_TASK={rs:'research',rf:'research',wk:'document',nw:'document'};
async function pickTierNote(prefix){
  const eng=el(prefix+'Eng'), mdl=el(prefix+'Mdl');
  if(!eng||!mdl)return;
  if(!mdl.onchange)mdl.onchange=()=>pickTierNote(prefix);
  let note=el(prefix+'Tier');
  if(!note){note=document.createElement('span');note.id=prefix+'Tier';note.className='tier-note';note.setAttribute('role','status');note.hidden=true;mdl.after(note);}
  try{
    const q=new URLSearchParams({engine:eng.value,model:mdl.value,task:PICK_TASK[prefix]||'document'});
    const d=await (await fetch('/api/settings/pick?'+q)).json();
    if(!eng.allOptions)eng.allOptions=[...eng.options].map(o=>({value:o.value,text:o.textContent}));
    if(Array.isArray(d.connected)){
      const keep=new Set(d.connected), cur=eng.value;
      const want=eng.allOptions.filter(o=>!o.value||keep.has(o.value)||o.value===cur);
      if(want.map(o=>o.value).join()!==[...eng.options].map(o=>o.value).join()){
        const first=eng.options[0].textContent;
        eng.innerHTML=''; for(const o of want)eng.add(new Option(o.text,o.value));
        eng.options[0].textContent=first; eng.value=cur;
      }
    }
    await fillPickModels(prefix,d.settings_engine||'');
    const label=eng.allOptions.find(o=>o.value&&o.value===d.settings_engine)?.text||d.settings_engine||'';
    eng.options[0].textContent=label||'기본 LLM공급자';
    if(!eng.value)mdl.options[0].textContent=d.settings_model||'설정 모델';
    note.textContent=d.notice||''; note.hidden=!d.notice;
  }catch(e){}
}
function refreshPickNotes(){for(const p of Object.keys(PICK_TASK))if(el(p+'Eng'))pickTierNote(p);}
if(typeof document!=='undefined'&&typeof window!=='undefined'){
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',refreshPickNotes);else setTimeout(refreshPickNotes,0);
  window.addEventListener('focus',refreshPickNotes);
}
function pickEngine(prefix){
  return {engine:(el(prefix+'Eng')||{}).value||'', model:(el(prefix+'Mdl')||{}).value||''};
}


async function importXbrlDataset(btn){
  await busy(btn,'검증 중…',async()=>{
    const status=el('xbImportStatus'), file=el('xbDatasetFile').files[0];
    if(!file){ status.textContent='자료 파일을 선택하세요.'; return; }
    try{
      const body=new FormData(); body.append('file',file);
      const r=await fetch('/api/xbrl/datasets/'+el('xbDataset').value,{method:'POST',body});
      const d=await r.json(); if(!r.ok) throw new Error(d.detail||'가져오기 실패');
      status.textContent=d.count+'건 반영'+(d.backup?' · 기존 자료 보존: '+d.backup:'');
      loadXbrl(); loadXbrlNotes();
    }catch(e){ status.textContent=e.message; }
  });
}

function selectGuideFeature(name,focus=false){
  ['Doc','Convert','Research'].forEach(key=>{
    const tab=el('gf'+key),panel=el('gf'+key+'Panel');
    const selected=key===name;
    tab.setAttribute('aria-selected',String(selected));tab.tabIndex=selected?0:-1;
    panel.hidden=!selected;
    if(selected&&focus)tab.focus();
  });
}
document.addEventListener('keydown',e=>{
  if(!e.target?.matches?.('.guide-feature-tabs [role="tab"]'))return;
  const names=['Doc','Convert','Research'];let n=names.findIndex(key=>'gf'+key===e.target.id);
  if(e.key==='ArrowRight')n=(n+1)%3;
  else if(e.key==='ArrowLeft')n=(n+2)%3;
  else if(e.key==='Home')n=0;
  else if(e.key==='End')n=2;
  else return;
  e.preventDefault();selectGuideFeature(names[n],true);
});
bindColumnSplit({grid:document.getElementById('app'), bar:document.getElementById('navSplit'), key:'kindart.navW', prop:'--navw', side:'.sbnav', min:170, max:420});
(function railTips(){
  const tip=document.createElement('div');tip.className='rail-tip';tip.hidden=true;tip.setAttribute('aria-hidden','true');document.body.appendChild(tip);
  const show=item=>{if(!el('app').classList.contains('rail'))return;const label=item.querySelector('.lbl');if(!label)return;tip.textContent=label.textContent.trim();tip.hidden=false;const r=item.getBoundingClientRect();tip.style.left=Math.round(r.right+8)+'px';tip.style.top=Math.round(r.top+r.height/2)+'px';};
  const hide=()=>{tip.hidden=true;};
  for(const item of document.querySelectorAll('.sbnav .sbi')){item.addEventListener('mouseenter',()=>show(item));item.addEventListener('focus',()=>show(item));item.addEventListener('mouseleave',hide);item.addEventListener('blur',hide);item.addEventListener('click',hide);}
  window.addEventListener('scroll',hide,true);
})();

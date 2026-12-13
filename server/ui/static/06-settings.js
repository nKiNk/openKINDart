let MODEL_CHOICES={},MODEL_DEFAULTS={};
let RS_TID=null;
let RS_POLL=null;
let WK_POLL=null;
function currentModel(){
  const v=el('stModel').value;
  return v==='__custom' ? el('stModelCustom').value.trim() : v;
}
async function fillModels(saved){
  const eng=el('stEngine').value, sel=el('stModel');
  let list=MODEL_CHOICES[eng]||[], def=MODEL_DEFAULTS[eng]||'', src='fallback', note='';
  for(let i=0;i<2;i++){
    try{
      const d=await (await fetch('/api/settings/models?engine='+encodeURIComponent(eng))).json();
      if(d.source==='cli'){ src='cli'; note=d.note||''; list=d.models||[]; break; }
      if(d.models&&d.models.length){ list=d.models; def=d.default||def; src=d.source; break; }
    }catch(e){}
    if(i===0) await new Promise(r=>setTimeout(r,900));
  }
  sel.disabled=false;
  if(src==='cli'){
    el('stModelHint').textContent=note||'';
    sel.innerHTML='';
    const o0=document.createElement('option');
    o0.value=''; o0.textContent='CLI 기본값';
    sel.appendChild(o0);
    list.forEach(m=>{
      const o=document.createElement('option');
      o.value=m.id; o.textContent=m.label;
      sel.appendChild(o);
    });
    const oc=document.createElement('option');
    oc.value='__custom'; oc.textContent='직접 입력…';
    sel.appendChild(oc);
    if(!saved){ sel.value=''; }
    else if(list.some(m=>m.id===saved)){ sel.value=saved; }
    else{ sel.value='__custom'; el('stModelCustom').value=saved; }
    onModelPick();
    checkSettingsDirty();
    return;
  }
  el('stModelHint').textContent = (src==='live')
    ? 'LLM공급자의 모델 목록'
    : (src==='no_key' ? '키 미등록, 모델은 직접 입력'
                      : '조회 실패, 모델은 직접 입력');
  sel.innerHTML='';
  const o0=document.createElement('option');
  o0.value='';
  o0.textContent='기본값 · '+def+(src==='live'?'':' (낡았을 수 있음)');
  sel.appendChild(o0);
  list.forEach(m=>{
    const o=document.createElement('option');
    o.value=m.id;o.textContent=m.label;
    sel.appendChild(o);
  });
  const oc=document.createElement('option');
  oc.value='__custom';oc.textContent='직접 입력…';
  sel.appendChild(oc);
  if(!saved){sel.value='';}
  else if(list.some(m=>m.id===saved)){sel.value=saved;}
  else{sel.value='__custom';el('stModelCustom').value=saved;}
  onModelPick();
  checkSettingsDirty();
}
async function checkEngine(btn){
  const st=el('stCheckSt');
  st.style.color=''; st.textContent='작동 확인 중…';
  await busy(btn,'확인 중…',async()=>{
    try{
      const r=await fetch('/api/settings/models/check',{method:'POST',
        headers:{'Content-Type':'application/json'},
        body:JSON.stringify({engine:el('stEngine').value, model:currentModel()})});
      const d=await r.json();
      if(!r.ok){ throw new Error(formatErrorMsg(d.detail,'확인하지 못했습니다')); }
      if(d.ok){
        st.style.color='var(--ok, #0a7d5a)';
        st.textContent='정상 · '+(d.model||'')+' · '+(d.took||0)+'초';
        await fillModels(currentModel());
      }else{
        st.style.color='var(--urgent)';
        st.textContent=(d.detail||'응답이 없습니다')+(d.hint?(' · '+d.hint):'');
        if(d.recovery){const box=document.createElement('div');st.appendChild(box);renderEngineRecovery(box,d.recovery,Date.now().toString());}
        const canInstall=d.missing && ['claude_code','codex','antigravity'].includes(d.engine);
        if(d.fix && !canInstall){
          st.appendChild(document.createTextNode(' '));
          const c=document.createElement('code');
          c.textContent=d.fix;
          c.title='눌러서 복사';
          c.style.cssText='cursor:pointer;background:var(--bg);border:1px solid var(--line);'
            +'border-radius:5px;padding:1px 6px;font-size:12px;color:var(--text);overflow-wrap:anywhere';
          c.onclick=()=>{ navigator.clipboard.writeText(d.fix); c.textContent=d.fix+' · 복사됨'; };
          st.appendChild(c);
        }
        const ins=d.install||{};
        if(ins.url){
          st.appendChild(document.createTextNode(' '));
          const a=document.createElement('a');
          a.textContent='설치 방법'; a.href='/?p=guide#guideCli'; a.target='_blank';
          a.rel='noopener'; a.style.cssText='color:var(--primary);text-decoration:underline';
          st.appendChild(a);
        }
        if(canInstall){
          const b=document.createElement('button'); b.type='button'; b.textContent='설치';
          b.style.cssText='margin-left:6px;color:var(--text)';
          const note=document.createElement('div'); note.className='status';
          b.onclick=()=>openCliInstall(d.engine,b,note);
          st.appendChild(b); st.appendChild(note);
        }
      }
    }catch(e){
      st.style.color='var(--urgent)';
      st.textContent=e.message;
    }
  });
}
function onModelPick(){
  el('stModelCustom').style.display = el('stModel').value==='__custom' ? 'block' : 'none';
}
function onEngineChange(){
  el('stExtractionModel').value='';
  const cs=el('stCheckSt');
  if(cs){ cs.style.color=''; cs.textContent='LLM 작동 여부 확인'; }
  fillModels('').then(checkSettingsDirty);
  const eng=el('stEngine').value;
  const p=OB_PROVIDERS[eng];
  const hint=el('stModelHint');
  if(p && !p.secret && p.cli){
    const has=(OB_CLI||{})[p.cli];
    hint.innerHTML=esc(p.note||'')
      +(has===false?(' <b style="color:var(--urgent)">'+esc(p.cli)+' 를 찾지 못했습니다</b>')
        :(has===true?(' <span style="color:var(--ok)">'+esc(p.cli)+' 확인됨</span>'):''));
  }
}
async function loadDesktop(){
  try{
    const d=await (await fetch('/api/settings/desktop')).json();
    const box=el('stAutostart'), btn=el('stShortcut');
    if(!box||!btn) return;
    box.checked=!!d.autostart;
    box.disabled=btn.disabled=!d.installed;
    el('runtimeIdentity').textContent=d.executable?'실행 파일: '+d.executable:'';
    el('stReveal').hidden=!d.installed;
    if(!d.installed) el('desktopSt').textContent='설치한 실행파일에서만 쓸 수 있습니다';
  }catch(e){}
}
async function setAutostart(box){
  const st=el('desktopSt'); st.className='status'; st.textContent='';
  return busy(box,'',async()=>{
    try{
      const r=await fetch('/api/settings/desktop/autostart',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({on:box.checked})});
      const d=await r.json();
      if(!r.ok) throw new Error(formatErrorMsg(d.detail,'바꾸지 못했습니다'));
      box.checked=!!d.autostart;
      sayOk(st,d.autostart?'다음에 컴퓨터를 켤 때부터 자동으로 실행합니다':'자동 실행을 껐습니다');
    }catch(e){ box.checked=!box.checked; st.className='status err'; st.textContent=e.message; }
  });
}
async function makeShortcuts(btn){
  const st=el('desktopSt'); st.className='status';
  return busy(btn,'만드는 중…',async()=>{
    try{
      const r=await fetch('/api/settings/desktop/shortcuts',{method:'POST'});
      const d=await r.json();
      if(!r.ok) throw new Error(formatErrorMsg(d.detail,'바로가기를 만들지 못했습니다'));
      sayOk(st,d.message||'바로가기를 만들었습니다');
    }catch(e){ st.className='status err'; st.textContent=e.message; }
  });
}
async function loadSettings(){
  loadDesktop();
  try{
    const d=await (await fetch('/api/settings')).json();
    OB_CLI=d.engine_cli||OB_CLI;
    el('stName').value=(d.company||{}).name||'';
    el('stCorp').value=(d.company||{}).corp_code||'';
    el('stPeriod').value=(d.company||{}).period_current||'';
    el('stMarket').value=(d.company||{}).market||'';
    el('stListing').value=(d.company||{}).listing_date||'';
    el('stFYE').value=String((d.company||{}).fiscal_year_end_month||12);
    el('stAuth').value=d.auth||'none';
    el('stDomain').value=d.allowed_domain||'';
    const sec=d.secrets||{};
    el('stGcid').placeholder=sec.google_client_id?('저장됨: '+shortKey(sec.google_client_id)):'…apps.googleusercontent.com';
    el('stGcs').placeholder=sec.google_client_secret?('저장됨: '+shortKey(sec.google_client_secret)):'(비우면 변경 없음)';
    el('stWs').value=d.workspace||'';
    el('stRunner').value=d.runner||'local';
    el('stEngine').value=d.engine||'anthropic';
    el('stExtractionModel').value=d.extraction_model||'';
    el('stJev').value=d.jev_enabled?'on':'off';
    el('stKeyJev').value='';
    el('stJevKeyStatus').textContent=(sec.vercel_api_key?'등록됨 '+shortKey(sec.vercel_api_key):'미등록')+' · 별도 API 이용료';
    el('stKeyJev').placeholder=sec.vercel_api_key?'비우면 저장된 키 유지':'키 입력';
    el('stKeyTypesafe').value='';
    el('stTsKeyStatus').textContent=(sec.typesafe_api_key?'등록됨 '+shortKey(sec.typesafe_api_key)+' · 이 키를 먼저 씁니다':'미등록')+' · 별도 API 이용료';
    el('stKeyTypesafe').placeholder=sec.typesafe_api_key?'비우면 저장된 키 유지':'키 입력';
    el('stKeyLaw').value='';
    el('stLawStatus').textContent=sec.law_oc?('등록됨 '+shortKey(sec.law_oc)):'미등록';
    el('stKeyLaw').placeholder=sec.law_oc?'비우면 저장된 ID 유지':'ID 입력';
    MODEL_CHOICES=d.model_choices||{};MODEL_DEFAULTS=d.model_defaults||{};
    await fillModels(d.model||'');
    const s=d.secrets||{};
    el('stKeyA').placeholder=s.anthropic_api_key?('저장됨: '+shortKey(s.anthropic_api_key)):'sk-ant-… (비우면 변경 없음)';
    el('stKeyG').placeholder=s.gemini_api_key?('저장됨: '+shortKey(s.gemini_api_key)):'AIza… (비우면 변경 없음)';
    el('stKeyO').placeholder=s.openai_api_key?('저장됨: '+shortKey(s.openai_api_key)):'sk-… (비우면 변경 없음)';
    el('stKeyS').placeholder=s.solar_api_key?('저장됨: '+shortKey(s.solar_api_key)):'up_… (비우면 변경 없음)';
    renderDartKeys(s.opendart_api_keys||[]);
    setKeyCap('stCliA', s.anthropic_api_key);
    setKeyCap('stCliG', s.gemini_api_key);
    setKeyCap('stCliO', s.openai_api_key);
    setKeyCap('stCliS', s.solar_api_key);
    bindSettingsDirty(); markSettingsClean();
    LAST_SETTINGS=d; updateConnBadges(d); restoreSetTab(); loadExchangeStatus();
  }catch(e){el('stSt').textContent='설정 조회 실패: '+e.message;}
}
function shortKey(m){
  m=String(m||'');
  return m.length>8 ? m.slice(0,4)+'••••'+m.slice(-4) : '••••';
}
function setKeyCap(id, saved){
  const n=el(id); if(!n)return;
  n.textContent = saved ? '등록됨, 사용가능' : '미등록';
}

async function loadTaxonomyStats(){
  const st=el('taxSt'); if(!st)return;
  try{
    const d=await (await fetch('/api/forms/taxonomy')).json();
    st.className='status';
    st.textContent = d.count
      ? ((d.source==='user'?'올리신 분류표':'기본 분류표')
         +' · 서식 '+d.count+'종 · 분류 '+(d.tree||[]).length+' · 보유 코드 결합 '+d.linked+'건')
      : '분류표가 없습니다';
  }catch(e){ st.textContent=''; }
}

async function syncTaxonomy(btn){
  return busy(btn,'동기화 중…',async()=>{
    const st=el('taxSt'), f=el('taxFile').files[0];
    if(!f){ st.className='status err'; st.textContent='엑셀 파일을 선택하세요.'; return; }
    try{
      const fd=new FormData(); fd.append('file', f);
      fd.append('modified', String(f.lastModified||0));
      const r=await fetch('/api/forms/taxonomy',{method:'POST',body:fd});
      const d=await r.json();
      if(!r.ok)throw new Error(formatErrorMsg(d.detail, r.status));
      st.className='status';
      sayOk(st,'서식 '+d.count+'종 · 분류 '+d.categories+' · 업무 '+d.businesses
        +' · 보유 코드 결합 '+d.linked+'건');
      loadDatasets();
    }catch(e){ st.className='status err'; st.textContent=e.message; }
  });
}


let SETUP_POLL=null;

async function loadSetupStatus(){
  const st=el('setupSt'); if(!st)return;
  try{
    const d=await (await fetch('/api/settings/setup')).json();
    if(d.running){
      st.className='status';
      st.textContent='준비 중… '+((d.steps||[]).slice(-1)[0]||'');
      if(!SETUP_POLL) SETUP_POLL=setTimeout(()=>{SETUP_POLL=null;loadSetupStatus();},3000);
      return;
    }
    st.className=d.error?'status err':'status';
    if(d.error) st.textContent=d.error;
    else if(d.needed) st.textContent='아직 업데이트하지 않았습니다';
    else sayOk(st,'서식확보 완료');
    loadGuideStats(); loadTaxonomyStats();
  }catch(e){ st.textContent=''; }
}

let LAST_DATASETS=[];
async function loadDatasets(){
  const box=el('dsBox'); if(!box)return;
  try{
    const d=await (await fetch('/api/settings/datasets')).json();
    LAST_DATASETS=d.datasets||[];
    box.innerHTML=''; box.className='';
    const t=document.createElement('table');
    t.style.cssText='width:100%;font-size:12.5px';
    const hd=document.createElement('tr');
    ['','자료','내용','보유','기준일','주기(일)',''].forEach(h=>{
      const th=document.createElement('th'); th.textContent=h;
      th.style.cssText='font-size:12px;padding:4px 6px'; hd.appendChild(th); });
    t.appendChild(hd);
    (d.datasets||[]).filter(x=>['auto','info'].includes(x.group||'auto')).forEach(x=>{
      const tr=document.createElement('tr');
      const td=(v,al)=>{ const c=document.createElement('td');
        c.style.cssText='padding:4px 6px'+(al?(';text-align:'+al):''); 
        if(typeof v==='string') c.textContent=v; else c.appendChild(v); 
        tr.appendChild(c); return c; };
      const ck=document.createElement('input');
      ck.type='checkbox'; ck.dataset.pick=x.id;
      ck.checked = !x.slow;
      ck.style.cssText='width:15px;height:15px;accent-color:var(--primary);margin:0';
      if(x.group==='info') td(''); else td(ck,'center');
      const nm=document.createElement('span');
      nm.innerHTML='<b>'+esc(x.name)+'</b>'
        +(x.needs_key?' <span class="muted" style="font-size:12px">키 필요</span>':'')
        +(x.cost?(' <span class="muted" style="font-size:12px">'+esc(x.cost)+'</span>'):'');
      td(nm);
      td(x.what||'');
      const cnt=document.createElement('span');
      cnt.textContent=(x.count||0).toLocaleString()+(x.unit||'')
        +(x.detail?(' · '+x.detail):'');
      td(cnt,'right');
      const up=document.createElement('span');
      up.textContent=x.updated||(x.bundled?('기본('+x.bundled+')'):'기본');
      if(x.stale) up.style.color='var(--soon)';
      td(up);
      if(x.group==='info' || (x.source && x.source.indexOf('기본')===0)){
        td('');
        td('');
      }else{
        const inp=document.createElement('input');
        inp.type='text'; inp.dataset.every=x.id; inp.value=String(x.every_days||0);
        inp.style.cssText='width:48px;font-size:12px;padding:2px 6px;text-align:right';
        inp.title = (Number(x.every_days)>0)
          ? ((x.auto_at?('마지막 자동 '+x.auto_at):'아직 자동으로 받지 않음')
             +' · '+x.every_days+'일마다')
          : '0 이면 자동으로 받지 않습니다';
        td(inp,'right');
        td('');
      }
      t.appendChild(tr);
    });
    box.appendChild(t);
    const bd=(d.datasets||[]).filter(x=>x.group==='bundled');
    if(bd.length){
      const p2=document.createElement('div');
      p2.className='muted'; p2.style.cssText='font-size:12px;margin-top:6px';
      p2.textContent='기본 포함: 사례집 내 '+bd.map(x=>x.name+' '+(x.count||0).toLocaleString()
        +(x.unit||'')).join(' · ');
      box.appendChild(p2);
    }
    (d.datasets||[]).filter(x=>x.group==='manual').forEach(x=>{
      const el2=el(x.id==='taxonomy'?'taxHave':'krxHave');
      if(el2) el2.textContent=(x.count||0).toLocaleString()+(x.unit||'')
        +(x.detail?(' · '+x.detail):'')
        +(x.updated?(' · '+x.updated+(x.id==='taxonomy'?' 기준':' 저장')):'');
    });
  }catch(e){ box.className='muted'; box.textContent='기본 데이터를 읽지 못했습니다.'; }
}
async function runPicked(btn){
  const st=el('coSt');
  const picks=[...document.querySelectorAll('[data-pick]')]
    .filter(c=>c.checked).map(c=>c.dataset.pick);
  if(!picks.length){ st.className='status err'; st.textContent='받을 자료를 고르세요'; return; }
  const meta={};
  (LAST_DATASETS||[]).forEach(x=>{ meta[x.id]=x; });
  const parts=picks.filter(id=>meta[id]&&meta[id].part).map(id=>meta[id].part);
  const plain=picks.filter(id=>!(meta[id]&&meta[id].part));
  await busy(btn,'받는 중…',async()=>{
    st.className='status'; st.textContent='받는 중… '+picks.length+'항목';
    try{
      for(const id of plain){
        const r=await fetch('/api/settings/datasets/refresh',{method:'POST',
          headers:{'Content-Type':'application/json'},body:JSON.stringify({id})});
        if(!r.ok){ const e=await r.json().catch(()=>({}));
          throw new Error(meta[id].name+' · '+formatErrorMsg(e.detail,'실패')); }
      }
      if(parts.length){
        const r=await fetch('/api/settings/setup',{method:'POST',
          headers:{'Content-Type':'application/json'},
          body:JSON.stringify({parts, refresh: !!el('setupRefresh').checked})});
        if(!r.ok){ const e=await r.json().catch(()=>({}));
          throw new Error(formatErrorMsg(e.detail,'문서 받기 실패')); }
        st.textContent='받는 중… 문서는 시간이 걸립니다';
        loadSetupStatus();
      }else{
        st.className='status ok'; sayOk(st,'받았습니다');
      }
      loadDatasets(); loadCompanyStatus(); loadGuideStats();
    }catch(e){ st.className='status err'; st.textContent=e.message; }
  });
}
async function refreshDataset(id, btn){
  const st=el('coSt');
  await busy(btn,'받는 중…',async()=>{
    try{
      const r=await fetch('/api/settings/datasets/refresh',{method:'POST',
        headers:{'Content-Type':'application/json'},body:JSON.stringify({id})});
      const d=await r.json();
      if(!r.ok)throw new Error(formatErrorMsg(d.detail,'실패'));
      st.className='status ok'; sayOk(st,'받았습니다');
      loadDatasets(); loadCompanyStatus();
    }catch(e){ st.className='status err'; st.textContent=e.message; }
  });
}
async function saveEvery(btn){
  const st=el('coSt');
  const every={};
  document.querySelectorAll('input[data-every]').forEach(i=>{
    every[i.dataset.every]=Number(i.value)||0; });
  await busy(btn,'저장 중…',async()=>{
    try{
      const r=await fetch('/api/settings/datasets/every',{method:'POST',
        headers:{'Content-Type':'application/json'},body:JSON.stringify({every})});
      if(!r.ok)throw new Error('실패');
      st.className='status ok'; sayOk(st,'주기를 저장했습니다');
    }catch(e){ st.className='status err'; st.textContent=e.message; }
  });
}
async function loadCompanyStatus(){
  const st=el('coSt'); if(!st)return;
  try{
    const d=await (await fetch('/api/settings/companies')).json();
    st.className='muted';
    st.textContent='상장사 '+d.listed.toLocaleString()+'건 (시장 '+d.with_market.toLocaleString()
      +' · 재무 '+d.with_financials.toLocaleString()+(d.fy_end?(' · '+d.fy_end+' 기준'):'')
      +') · 고유번호 '+d.corp_codes.toLocaleString()+'건'
      +(d.updated?(' · 갱신 '+d.updated):'');
  }catch(e){ st.textContent=''; }
}
async function refreshCompanies(btn){
  const st=el('coSt');
  return busy(btn,'받는 중… (수 분)',async()=>{
    st.className='status'; st.textContent='고유번호·시장·재무를 받는 중…';
    try{
      const r=await fetch('/api/settings/companies/refresh',{method:'POST',
        headers:{'Content-Type':'application/json'},body:JSON.stringify({what:'all'})});
      const d=await r.json(); if(!r.ok)throw new Error(formatErrorMsg(d.detail,'실패'));
      const f=d.financials||{}, m=d.market||{}, c=d.corp||{};
      st.className='status';
      sayOk(st,'고유번호 '+(c.rows||0).toLocaleString()+'건 · 시장 '+(m.matched||0)
        +'건 · 재무 '+(f.with_value||0)+'건'+(f.fy_end?(' ('+f.fy_end+' 기준)'):''));
      loadCompanyStatus();
    }catch(e){ st.className='status err'; st.textContent=e.message; }
  });
}

async function loadGuideStats(){
  const st=el('kbSt'); if(!st)return;
  try{
    const d=await (await fetch('/api/forms/guide/stats')).json();
    st.className='status';
    st.textContent = d.chunks
      ? ('색인 '+d.chunks.toLocaleString()+'조각 (거래소 '+d.krx+' · DART '+d.dart
         +(d.ref?(' · 참고자료 '+d.ref):'')+')')
      : '아직 색인하지 않았습니다';
  }catch(e){ st.textContent=''; }
}


const SET_TAB_KEY={basic:'Basic',conn:'Conn',adv:'Adv'};
let LAST_SETTINGS=null, SET_TAB_RESTORED=false;
function showSetTab(name){
  if(!SET_TAB_KEY[name]) name='basic';
  Object.keys(SET_TAB_KEY).forEach(n=>{
    const on=n===name, k=SET_TAB_KEY[n];
    const tab=el('setTab'+k), pane=el('setPane'+k);
    if(tab) tab.setAttribute('aria-selected', on?'true':'false');
    if(pane) pane.hidden=!on;
  });
  try{ localStorage.setItem('kindart.setTab', name); }catch(e){}
  if(name==='adv' && typeof loadLogList==='function') loadLogList();
}
function restoreSetTab(){
  if(SET_TAB_RESTORED) return;
  SET_TAB_RESTORED=true;
  let n='basic';
  try{ n=localStorage.getItem('kindart.setTab')||'basic'; }catch(e){}
  showSetTab(n);
}

function setBadge(id, text, kind){
  const n=el(id); if(!n) return;
  n.textContent=text; n.className='cbd'+(kind?(' '+kind):'');
}
function connState(d){
  const sec=d.secrets||{};
  const out={};
  const pv=(typeof OB_PROVIDERS!=='undefined'&&OB_PROVIDERS[d.engine])||{};
  if(d.runner==='none') out.ai={text:'사용 안 함',kind:'off'};
  else if(d.engine==='ollama') out.ai={text:'준비됨',kind:'ok'};
  else if(pv.cli){
    const has=!!((d.engine_cli||{})[pv.cli]);
    out.ai={text:has?'준비됨':'설치 필요',kind:has?'ok':'wn'};
  }else{
    const has=!!(pv.secret&&sec[pv.secret]);
    out.ai={text:has?'준비됨':'키 필요',kind:has?'ok':'wn'};
  }
  const n=(sec.opendart_api_keys||[]).length;
  out.dart=n?{text:'키 '+n+'개',kind:'ok'}:{text:'키 필요',kind:'wn'};
  if(d.jev_enabled){
    const has=!!(sec.typesafe_api_key||sec.vercel_api_key);
    out.jev={text:has?'사용':'키 필요',kind:has?'ok':'wn'};
  }else out.jev={text:'사용 안 함',kind:'off'};
  out.warn=[out.ai,out.dart,out.jev].some(x=>x.kind==='wn');
  return out;
}
function updateConnBadges(d){
  const c=connState(d);
  setBadge('bdAi',c.ai.text,c.ai.kind==='ok'||c.ai.kind==='wn'?c.ai.kind:'');
  setBadge('bdDart',c.dart.text,c.dart.kind);
  setBadge('bdJev',c.jev.text,c.jev.kind==='ok'||c.jev.kind==='wn'?c.jev.kind:'');
  const dot=el('setDotConn'); if(dot) dot.hidden=!c.warn;
}

function renderDartKeys(keys){
  const box=el('dartKeyList'); if(!box) return;
  box.replaceChildren();
  keys.forEach((m,i)=>{
    const row=document.createElement('div'); row.className='kr';
    const l=document.createElement('span'); l.className='kl'; l.textContent='키 '+(i+1);
    const v=document.createElement('span'); v.className='kv'; v.textContent=shortKey(m);
    const ks=document.createElement('span'); ks.className='ks'; ks.dataset.i=i; ks.textContent='';
    const b=document.createElement('button'); b.type='button'; b.textContent='삭제';
    b.setAttribute('aria-label','키 '+(i+1)+' 삭제');
    b.onclick=()=>delDartKey(i,m,b);
    row.append(l,v,ks,b); box.appendChild(row);
  });
  loadDartKeyStatus();
}
async function loadDartKeyStatus(){
  const box=el('dartKeyList'), st=el('dartHoldSt'); if(!box) return;
  try{
    const r=await fetch('/api/settings/dart-keys/status'); const d=await r.json(); if(!r.ok) return;
    (d.keys||[]).forEach((k,i)=>{ const n=box.querySelector('.ks[data-i="'+i+'"]'); if(!n) return;
      n.textContent=k.text||''; n.classList.toggle('warn', !!k.status); });
    if(st){
      const h=d.hold||{};
      if(h.active){ st.className='status err'; st.textContent='OpenDART 정지 중 · '+Math.ceil((h.remaining||0)/60)+'분 남음 · '+(h.cause_text||'')+(h.calls_in_window!=null?' · 직전 75초 호출 '+h.calls_in_window+'건':''); }
      else { st.className='status'; st.textContent=''; }
    }
  }catch(e){}
}
function dartKeysChanged(keys){
  renderDartKeys(keys);
  if(LAST_SETTINGS){ (LAST_SETTINGS.secrets=LAST_SETTINGS.secrets||{}).opendart_api_keys=keys; updateConnBadges(LAST_SETTINGS); }
}
async function addDartKeys(btn){
  const ta=el('stKeyDNew'), st=el('dartKeySt'); st.className='status'; st.textContent='';
  const text=ta.value.trim();
  if(!text){ st.className='status err'; st.textContent='키를 붙여넣으세요'; return; }
  return busy(btn,'추가 중…',async()=>{
    try{
      const r=await fetch('/api/settings/dart-keys',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({keys:text})});
      const d=await r.json();
      if(!r.ok) throw new Error(formatErrorMsg(d.detail,'추가하지 못했습니다'));
      ta.value=''; dartKeysChanged(d.keys||[]);
      sayOk(st, d.added+'개 추가'+(d.duplicate?(' · 이미 있음 '+d.duplicate+'개'):'')+(d.rejected?(' · 형식 오류 '+d.rejected+'개'):''));
    }catch(e){ st.className='status err'; st.textContent=e.message; }
  });
}
async function delDartKey(i, masked, btn){
  if(!confirm('키 '+(i+1)+'을 삭제합니다.')) return;
  const st=el('dartKeySt'); st.className='status'; st.textContent='';
  return busy(btn,'',async()=>{
    try{
      const r=await fetch('/api/settings/dart-keys/remove',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({index:i,masked:masked})});
      const d=await r.json();
      if(!r.ok) throw new Error(formatErrorMsg(d.detail,'삭제하지 못했습니다'));
      dartKeysChanged(d.keys||[]);
      sayOk(st,'삭제했습니다');
    }catch(e){ st.className='status err'; st.textContent=e.message; }
  });
}

let EX_POLL=null, EX_WAS_RUNNING=false;
async function takeExchange(btn){
  const st=el('exSt'); st.className='status'; st.textContent='';
  return busy(btn,'받는 중…',async()=>{
    try{
      let add=0, skip=0, found=0, upd=0;
      for(const what of ['taxonomy','forms']){
        st.textContent='받는 중… '+(what==='taxonomy'?'분류표':'서식 파일');
        const r=await fetch('/api/contrib/exchange/take',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({what:what})});
        const d=await r.json();
        if(!r.ok) throw new Error(formatErrorMsg(d.detail,'받지 못했습니다'));
        add+=d.added||0; skip+=d.skipped||0; found+=d.found||0; upd+=d.updated||0;
      }
      if(!found){ st.className='status err'; st.textContent='서버에 올라온 것이 없습니다'; return; }
      sayOk(st,'신규 '+add+'건'+(upd?(' · 개정 '+upd+'건'):'')+(skip?(' · 그대로 '+skip+'건'):''));
      loadDatasets(); loadTaxonomyStats();
    }catch(e){ st.className='status err'; st.textContent=e.message; }
  });
}
async function loadExchangeStatus(){
  const st=el('exSt'); if(!st) return;
  try{
    const d=await (await fetch('/api/contrib/exchange/status')).json();
    if(d.running){
      EX_WAS_RUNNING=true; st.className='status';
      st.textContent='받는 중… '+(d.step==='forms'?'서식 파일':'분류표');
      if(!EX_POLL) EX_POLL=setTimeout(()=>{EX_POLL=null;loadExchangeStatus();},4000);
      return;
    }
    if(EX_WAS_RUNNING){ EX_WAS_RUNNING=false; loadDatasets(); loadTaxonomyStats(); }
    if(d.error){ st.className='status err'; st.textContent=d.error; }
  }catch(e){}
}

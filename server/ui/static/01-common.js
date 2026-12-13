const el=id=>document.getElementById(id);
const WIN=(()=>{let id='';try{id=new URLSearchParams(location.search).get('win')||sessionStorage.getItem('kindart.win')||'';if(/^s?\d{1,3}$/.test(id))sessionStorage.setItem('kindart.win',id);}catch(_){}return /^s?\d{1,3}$/.test(id)?id:'1';})();
const SPLIT_WIN=WIN.startsWith('s');
function winKey(k){return WIN==='1'?k:k+'@'+WIN;}
const ICON={
  check:'<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  close:'<path d="M6 6l12 12M18 6 6 18"/>',
  left:'<path d="M15 6l-6 6 6 6"/>',
  right:'<path d="M9 6l6 6-6 6"/>',
  circle:'<circle cx="12" cy="12" r="7.5"/>',
  down:'<path d="M6 9l6 6 6-6"/>',
  minus:'<path d="M6 12h12"/>',
  plus:'<path d="M12 6v12M6 12h12"/>'
};
function icon(name, cls){
  return '<span class="ic'+(cls?' '+cls:'')+'" aria-hidden="true"><svg viewBox="0 0 24 24">'+ICON[name]+'</svg></span>';
}
function sayOk(node, text){
  if(!node) return;
  node.classList.remove('err');
  node.innerHTML=icon('check','ok-mark');
  node.appendChild(document.createTextNode(text));
}
const _rawFetch=window.fetch.bind(window);
window.fetch=async function(...a){
  try{ return await _rawFetch(...a); }
  catch(e){
    if(e && e.name==='AbortError') throw e;
    throw new Error('서버에 연결하지 못했습니다. KINDart 를 다시 켜세요');
  }
};
function formatErrorMsg(detail, fallback){
  if(!detail) return fallback||'요청 실패';
  if(typeof detail==='string') return detail;
  if(Array.isArray(detail)){
    return detail.map(d=>{
      const loc=Array.isArray(d.loc)?d.loc.filter(x=>x!=='body').join('.'):'';
      return (loc?loc+': ':'')+(d.msg||JSON.stringify(d));
    }).join(' / ');
  }
  try{ return JSON.stringify(detail); }catch(e){ return fallback||'요청 실패'; }
}
const INFLIGHT=new Set();
async function guard(key, fn){
  if(INFLIGHT.has(key))return;
  INFLIGHT.add(key);
  try{ return await fn(); } finally{ INFLIGHT.delete(key); }
}

async function openCliInstall(engine, btn, statusEl){
  return busy(btn,'여는 중…',async()=>{
    try{
      const r=await fetch('/api/settings/engines/install',{method:'POST',
        headers:{'Content-Type':'application/json'},body:JSON.stringify({engine})});
      const d=await r.json().catch(()=>({}));
      if(!r.ok) throw new Error(formatErrorMsg(d.detail,'설치 창을 열지 못했습니다'));
      if(statusEl) sayOk(statusEl,d.message||'설치 창을 열었습니다');
    }catch(e){ if(statusEl){ statusEl.className='status err'; statusEl.textContent=e.message; } }
  });
}
async function busy(btn, label, fn, restore){
  const b=(typeof btn==='string')?el(btn):btn;
  const isInput=b && b.tagName==='INPUT';
  const t0=(b&&!isInput)?b.textContent:'';
  if(b){ b.disabled=true; if(!isInput) b.textContent=label; }
  try{ return await fn(); }
  finally{
    if(restore) restore();
    else if(b){ b.disabled=false; if(!isInput) b.textContent=t0; }
  }
}
const BADGE={ok:'var(--ok)',urgent:'var(--urgent)',soon:'var(--soon)',calm:'var(--muted)',info:'var(--primary)'};
const STATUS_TONE={'제출완료':'ok','완료':'ok','실패':'urgent','보류':'urgent',
                   '대기':'soon','준비중':'soon','진행중':'info','검증중':'info','작성중':'calm','확인 필요':'urgent'};
function badgeHtml(status){
  if(!status)return '';
  const c=BADGE[STATUS_TONE[status]||'calm'];
  const label=(status==='진행중')?'진행중':status;
  return '<span style="font-size:12px;color:'+c+';border:1px solid '+c
    +';border-radius:4px;padding:1px 6px;white-space:nowrap">'+esc(label)+'</span>';
}
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
async function loadStatus(){
  try{
    const s=await (await fetch('/api/status')).json();
    const agent=s.runner==='local'?('LLM '+s.engine):'LLM 사용 안 함';
    el('hdSub').textContent=(s.company||'')+' · '+agent;
    const core=Object.entries(s.core).map(([k,v])=>'<span class="badge'+(v?'':' off')+'">'+k+'</span>').join('');
    el('status').innerHTML='코어 모듈: '+core+'<div class="muted" style="margin-top:6px">'
      +(s.runner==='local'
        ? 'LLM: 이 컴퓨터에서 실행 ('+esc(s.engine)+')'
        : 'LLM: 사용 안 함 · 지시는 대기 목록에 쌓이고, 변환·편집 등 코어 기능은 그대로 동작합니다')
      +' · 데이터: 이 컴퓨터의 워크스페이스 폴더</div>';
  }catch(e){el('status').textContent='상태 조회 실패: '+e.message;}
}
async function convert(kind,btn){
  return busy(btn,'변환 중…',async()=>{
    const f=el('cvFile').files[0];const st=el('cvSt');
    if(!f){st.className='status err';st.textContent='파일을 선택하세요.';return;}
    st.className='status';st.textContent='변환 중…';
    const fd=new FormData();fd.append('file',f);
    try{
      const r=await fetch('/api/convert/'+kind,{method:'POST',body:fd});
      if(!r.ok){let m=await r.text();try{m=JSON.parse(m).detail||m}catch(e){};throw new Error(m);}
      const blob=await r.blob();
      const cd=r.headers.get('Content-Disposition')||'';
      const m=/filename\*=UTF-8''([^;]+)/.exec(cd);
      const name=m?decodeURIComponent(m[1]):'download';
      const a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download=name;a.click();
      const message=decodeURIComponent(r.headers.get('X-Convert-Messages')||'');
      sayOk(st,name+' 받기 완료'+(message?' · '+message:''));
    }catch(e){st.className='status err';st.textContent=e.message;}
  });
}
async function ksdConvert(btn){
  return busy(btn,'변환 중…',async()=>{
    const f=el('ksdFile').files[0];const st=el('ksdSt');
    if(!f){st.className='status err';st.textContent='파일을 선택하세요.';return;}
    st.className='status';st.textContent='변환 중…';
    const fd=new FormData();fd.append('file',f);
    try{
      const r=await fetch('/api/krx/ksd-to-excel',{method:'POST',body:fd});
      if(!r.ok){let m=await r.text();try{m=JSON.parse(m).detail||m}catch(e){};throw new Error(m);}
      const blob=await r.blob();const cd=r.headers.get('Content-Disposition')||'';
      const m=/filename\*=UTF-8''([^;]+)/.exec(cd);
      const a=document.createElement('a');a.href=URL.createObjectURL(blob);
      a.download=m?decodeURIComponent(m[1]):'krx.xlsx';a.click();
      sayOk(st,'받기 완료');
    }catch(e){st.className='status err';st.textContent=e.message;}
  });
}
async function ksdFormExcel(btn){
  return busy(btn,'만드는 중…',async()=>{
    const code=(el('ksdFormCode').value||'').trim(), st=el('ksdSt');
    if(!code){ st.className='status err'; st.textContent='서식 코드를 입력하세요.'; return; }
    st.className='status'; st.textContent='만드는 중…';
    try{
      const r=await fetch('/api/krx/'+encodeURIComponent(code)+'/form-excel');
      if(!r.ok){ let m=r.status; try{m=formatErrorMsg((await r.json()).detail,m);}catch(e){} throw new Error(m); }
      const blob=await r.blob();
      const a=document.createElement('a');
      a.href=URL.createObjectURL(blob); a.download=code+'_입력.xlsx'; a.click();
      URL.revokeObjectURL(a.href);
      sayOk(st,'받았습니다 · 채운 뒤 [엑셀 → KSD]로 되돌리세요');
    }catch(e){ st.className='status err'; st.textContent=e.message; }
  });
}
async function ksdBuild(btn){
  return busy(btn,'변환 중…',async()=>{
    const f=el('ksdFile').files[0];const st=el('ksdSt');
    if(!f){st.className='status err';st.textContent='엑셀 파일을 선택하세요.';return;}
    st.className='status';st.textContent='변환 중…';
    try{
      const fd=new FormData(); fd.append('file',f);
      const r=await fetch('/api/krx/excel-to-ksd',{method:'POST',body:fd});
      if(!r.ok){ let m=r.status; try{m=(await r.json()).detail||m;}catch(e){} throw new Error(m); }
      const blob=await r.blob();
      const a=document.createElement('a');
      a.href=URL.createObjectURL(blob);
      a.download=f.name.replace(/\.xlsx?$/i,'')+'.ksd';
      a.click(); URL.revokeObjectURL(a.href);
      sayOk(st,'파일 받기 완료');
    }catch(e){st.className='status err';st.textContent=e.message;}
  });
}
async function ksdInspect(btn){
  return busy(btn,'확인 중…',async()=>{
    const f=el('ksdFile').files[0];const st=el('ksdSt');const out=el('ksdOut');
    if(!f){st.className='status err';st.textContent='파일을 선택하세요.';return;}
    st.className='status';st.textContent='분석 중…';
    const fd=new FormData();fd.append('file',f);
    try{
      const r=await fetch('/api/krx/inspect',{method:'POST',body:fd});
      const d=await r.json();if(!r.ok)throw new Error(d.detail||r.status);
      out.textContent='사실(fact) '+d.fact_count+'건 · 단위서식 '+(d.unit_forms||[]).length+'종';
      sayOk(st,'확인');
    }catch(e){st.className='status err';st.textContent=e.message;}
  });
}
let WK_FORM=null;
const WK_GUIDE={
  blank:'비어 있는 작업 생성시에는 작업 이름을 입력해주세요.',
  form:'DART(금융감독원), 거래소 서식을 검색하여 선택하세요.',
  file:'가지고 계신 DSD, KSD파일, KINDart에서 생성된 엑셀 서식을 업로드하여 작업을 재개하세요.',
  url:'이미 공시된 보고서를 가져와 시작하세요.'
};
function wkSrc(){
  const r=document.querySelector('input[name="wkSrc"]:checked');
  return r ? r.value : 'blank';
}
function wkSetForm(code, kind, name){
  WK_FORM={code:code, kind:kind, name:name||code};
  el('wkFormName').textContent=WK_FORM.name;
  el('wkFormChip').style.display='inline-flex';
  el('wkS2').checked=true;
  wkPick();
}
function wkClearForm(){
  WK_FORM=null;
  el('wkFormChip').style.display='none';
  wkPick();
}
function wkPick(){
  const src=wkSrc(), nm=el('wkTitle'), f=el('wkFile');
  let ph='예: 2027년 1분기보고서 작성';
  if(src==='form'&&WK_FORM) ph=WK_FORM.name;
  if(src==='file'&&f.files.length) ph=f.files[0].name.replace(/\.[^.]+$/,'');
  if(src==='url'&&el('wkUrl').value.trim()) ph='공시 제목';
  nm.placeholder=ph;

  el('wkGo').disabled =
    (src==='blank'&&!nm.value.trim()) ||
    (src==='form'&&!WK_FORM) ||
    (src==='file'&&!f.files.length) ||
    (src==='url'&&!el('wkUrl').value.trim());
  el('wkNeed').textContent=WK_GUIDE[src]||'';
  el('wkSourceRoleRow').hidden=!['file','url'].includes(src);
}
function wkReset(){
  el('wkTitle').value=''; el('wkUrl').value=''; el('wkFile').value='';
  el('wkS1').checked=true; wkClearForm();
  if(el('nwInst')){ el('nwInst').value=''; el('nwFiles').value=''; el('nwDir').value=''; NW_FILES=[]; nwFileNote(); }
}
async function createWork(btn){
  return busy(btn,'생성 중…',async()=>{
    const src=wkSrc(), t=el('wkTitle').value.trim(), st=el('wkSt');
    st.className='status';
    st.textContent='작업 생성 중…';
    try{
      let d, r;
      if(src==='url'){
        st.textContent='DART 공시 읽는 중…';
        const fd=new FormData();
        fd.append('url', el('wkUrl').value.trim());
        if(t)fd.append('title', t);
        r=await fetch('/api/works/import-url',{method:'POST', body:fd});
        d=await r.json().catch(()=>({}));
      }else if(src==='form'){
        r=await fetch('/api/works',{method:'POST',
          headers:{'Content-Type':'application/json'},
          body:JSON.stringify({code:WK_FORM.code, kind:WK_FORM.kind, title:t})});
        d=await r.json();
      }else{
        const fd=new FormData();
        if(t)fd.append('title', t);
        const fi=el('wkFile');
        if(src==='file'&&fi.files.length){fd.append('file', fi.files[0]);fd.append('source_role',el('wkSourceRole').value);}
        r=await fetch('/api/works',{method:'POST', body:fd});
        d=await r.json();
      }
      if(!r.ok)throw new Error(formatErrorMsg(d.detail, r.status));
      if(src==='url'&&el('wkSourceRole').value==='reference'){
        const rr=await fetch('/api/works/'+d.tid+'/reference-document',{method:'POST'});
        if(!rr.ok)throw new Error('참고 자료 분리 실패. 생성된 작업에서 문서 상태를 확인하세요.');
      }
      const inst=(el('nwInst')||{value:''}).value.trim();
      const picked=NW_FILES.slice();
      if(d.tid && picked.length){
        st.textContent='자료 올리는 중…';
        const sf=new FormData();
        for(const f of picked) sf.append('files', f, f.webkitRelativePath || f.name);
        const sr=await fetch('/api/works/'+d.tid+'/sources',{method:'POST', body:sf});
        if(!sr.ok){ const sd=await sr.json().catch(()=>({}));
          throw new Error('작업은 생성됨 · 자료 올리기 실패: '+(sd.detail||sr.status)); }
      }
      if(d.tid && inst){
        st.textContent='에이전트 전송 중…';
        const fr=await fetch('/api/works/'+d.tid+'/fire',{method:'POST',
          headers:{'Content-Type':'application/json'},
          body:JSON.stringify(Object.assign({instructions:inst,
            role:(el('nwRole')||{}).value||'작성'}, pickEngine('nw')))});
        if(!fr.ok){ const fd2=await fr.json().catch(()=>({}));
          throw new Error('작업은 생성됨 · 지시 전송 실패: '+(fd2.detail||fr.status)); }
      }
      wkReset();
      st.className='status';
      sayOk(st,'새 작업이 생성되었습니다.');
      loadWorks();
      if(d.tid)openWork(d.tid);
    }catch(e){
      st.className='status err';
      st.textContent=e.message;
      loadWorks();
    }
  });
}

function pastedFiles(e){
  const cd=e.clipboardData; const files=[...((cd&&cd.files)||[])];
  if(!files.length) return [];
  if((cd.getData('text/plain')||'').trim() && [...cd.types].includes('text/html') && files.every(f=>/^image\//.test(f.type))) return [];
  const t=new Date(), p=x=>String(x).padStart(2,'0');
  const stamp=p(t.getMonth()+1)+p(t.getDate())+'_'+p(t.getHours())+p(t.getMinutes())+p(t.getSeconds());
  return files.map((f,i)=>{
    if(f.name && !/^image\.[a-z]+$/i.test(f.name)) return f;
    const ext=((f.type.split('/')[1]||'png').replace('jpeg','jpg').replace(/[^a-z0-9]/gi,''))||'png';
    return new File([f],'붙여넣기_'+stamp+(files.length>1?'_'+(i+1):'')+'.'+ext,{type:f.type});
  });
}
function bindPaste(input, take){
  if(!input||input.dataset.pasteBound) return;
  input.dataset.pasteBound='1';
  input.addEventListener('paste',e=>{
    const files=pastedFiles(e); if(!files.length) return;
    e.preventDefault(); take(files);
  });
}

let NW_FILES=[];
function nwFileNote(){
  for(const id of ['nwFiles','nwDir']){
    const inp=el(id);
    if(inp && inp.files.length){
      for(const f of inp.files) NW_FILES.push(f);
      inp.value='';
    }
  }
  const st=el('nwFileSt');
  if(!st) return;
  if(!NW_FILES.length){ st.textContent=''; return; }
  const names=NW_FILES.map(f=>f.webkitRelativePath||f.name);
  st.textContent='자료 '+NW_FILES.length+'개: '+names.slice(0,3).join(' · ')
    +(names.length>3?(' 외 '+(names.length-3)+'개'):'')+' ';
  const btn=document.createElement('button');
  btn.type='button'; btn.textContent='비우기';
  btn.style.cssText='font-size:12px;padding:1px 8px;margin-left:4px';
  btn.onclick=()=>{ NW_FILES=[]; nwFileNote(); };
  st.appendChild(btn);
}
function bindNwDrop(){
  const zone=el('nwInst'), inp=el('nwFiles');
  if(!zone||!inp||zone.dataset.dropBound)return;
  zone.dataset.dropBound='1';
  zone.addEventListener('dragover', e=>{e.preventDefault(); zone.style.borderColor='var(--primary)';});
  zone.addEventListener('dragleave', ()=>{zone.style.borderColor='';});
  zone.addEventListener('drop', e=>{
    e.preventDefault(); zone.style.borderColor='';
    if(!e.dataTransfer.files.length)return;
    for(const f of e.dataTransfer.files) NW_FILES.push(f);
    nwFileNote();
  });
  bindPaste(zone, files=>{ for(const f of files) NW_FILES.push(f); nwFileNote(); });
}


const MODAL_FOCUS = new Map();
function modalVisible(modal){ return getComputedStyle(modal).display!=='none'; }
function modalFocusable(modal){
  return [...modal.querySelectorAll('button,input,select,textarea,a[href],summary,[tabindex]')]
    .filter(n=>!n.disabled && n.tabIndex>=0 && n.getClientRects().length);
}
const modalObserver=new MutationObserver(()=>{
  document.querySelectorAll('.fmodal').forEach(modal=>{
    if(modalVisible(modal) && !MODAL_FOCUS.has(modal)){
      MODAL_FOCUS.set(modal, document.activeElement);
      modal.setAttribute('role','dialog'); modal.setAttribute('aria-modal','true');
      modal.setAttribute('aria-label',modal.querySelector('.fmodal-hdr')?.innerText.trim()||'상세 보기');
      modal.tabIndex=-1; (modalFocusable(modal)[0]||modal).focus();
    }else if(!modalVisible(modal) && MODAL_FOCUS.has(modal)){
      const prior=MODAL_FOCUS.get(modal); MODAL_FOCUS.delete(modal);
      if(prior?.isConnected) prior.focus();
    }
  });
});
document.querySelectorAll('.fmodal').forEach(modal=>modalObserver.observe(modal,{attributes:true,attributeFilter:['style']}));
document.addEventListener('keydown',e=>{
  const modal=document.querySelector('dialog[open]')||[...MODAL_FOCUS.keys()].filter(modalVisible).at(-1);
  if(!modal) return;
  if(e.key==='Escape'){
    const close=[...modal.querySelectorAll('.fmodal-hdr button')].find(b=>/닫기/.test(b.textContent+' '+(b.getAttribute('aria-label')||'')));
    if(close){ e.preventDefault(); close.click(); }
  }
  if(e.key==='Tab'){
    const nodes=modalFocusable(modal), first=nodes[0]||modal, last=nodes.at(-1)||modal;
    if(!modal.contains(document.activeElement) || (e.shiftKey && document.activeElement===first) || (!e.shiftKey && document.activeElement===last)){
      e.preventDefault(); (e.shiftKey?last:first).focus();
    }
  }
});

function renderEngineRecovery(host,action,signature){
  if(!host)return;
  const sig=JSON.stringify([signature,action]);
  if(host.dataset.recovery===sig)return;
  host.dataset.recovery=sig;host.replaceChildren();host.hidden=!action;
  if(!action)return;
  const title=document.createElement('strong');title.textContent=action.title;
  const note=document.createElement('p');note.textContent=action.message;
  const controls=document.createElement('div');controls.className='recovery-actions';
  const status=document.createElement('p');status.setAttribute('role','status');
  const button=(label,fn)=>{const b=document.createElement('button');b.type='button';b.textContent=label;b.onclick=()=>fn(b);controls.appendChild(b);return b;};
  if(action.action==='login'){
    button('로그인 창 열기',async b=>{
      b.disabled=true;
      try{const r=await fetch('/api/settings/engines/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({engine:action.engine})});const d=await r.json();if(!r.ok)throw new Error(d.detail||'창을 열지 못했습니다');status.textContent=d.message;}
      catch(e){status.textContent=e.message;}
      finally{b.disabled=false;}
    }).classList.add('pri');
    button('연결 확인',async b=>{
      b.disabled=true;status.textContent='연결 확인 중…';
      try{const r=await fetch('/api/settings/models/check',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({engine:action.engine,transport:'cli'})});const d=await r.json();if(!r.ok)throw new Error(d.detail||'확인 실패');status.textContent=d.ok?'연결을 확인했습니다. 기존 요청을 다시 보내세요.':(d.detail||'아직 연결되지 않았습니다');}
      catch(e){status.textContent=e.message;}
      finally{b.disabled=false;}
    });
    const details=document.createElement('details'), summary=document.createElement('summary'), code=document.createElement('code');
    summary.textContent='직접 로그인';code.textContent=action.command;details.append(summary,code);controls.appendChild(details);
  }
  button('환경설정 열기',()=>showTab('settings'));
  host.append(title,note,controls,status);
}

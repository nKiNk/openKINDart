const RELDATE=/^(today|yesterday|-\d{1,3}[dwmy]|month_start|month_end|year_start|year_end|quarter_start)$/i;
async function stopWork(tid, btn){
  if(!tid)return;
  return busy(btn,'중단 중…',async()=>{
    try{
      const r=await fetch('/api/works/'+tid+'/cancel',{method:'POST'});
      if(!r.ok)throw new Error((await r.json()).detail||r.status);
    }catch(e){ alert('중단 실패: '+e.message); }
  });
}

function fmtDur(sec){ sec=Math.max(0,Math.round(sec)); const m=Math.floor(sec/60);
  return (m? m+'분 ':'')+(sec%60)+'초'; }
function askHost(btn){
  const row=btn&&btn.closest?btn.closest('div'):null;
  const card=row?row.parentNode:document.body;
  let h=card.querySelector(':scope > [data-askhost]');
  if(!h){ h=document.createElement('div'); h.dataset.askhost='1'; card.appendChild(h); }
  return h;
}
async function askRun(host, url, fetchOpts, label){
  const r=await fetch(url, fetchOpts);
  const d=await safeJson(r);
  if(!r.ok) throw new Error(d.detail||('HTTP '+r.status));
  if(!d.ask) return d;
  return askWatch(host, d.ask, label);
}
function askWatch(host, id, label){
  return new Promise((res, rej)=>{
    host.innerHTML='';
    const bn=document.createElement('div');
    bn.style.cssText='display:flex;align-items:center;gap:10px;border:1px solid var(--line);'
      +'border-radius:8px 8px 0 0;padding:7px 11px;font-size:12.5px;background:var(--bg);margin-top:8px';
    const det=document.createElement('details');
    det.style.cssText='border:1px solid var(--line);border-top:0;border-radius:0 0 8px 8px;'
      +'font-size:12px;background:var(--surface)';
    det.open=true;
    const sum=document.createElement('summary');
    sum.style.cssText='padding:5px 11px;font-size:12px;cursor:pointer';
    sum.className='muted';
    const log=document.createElement('div'); log.style.cssText='padding:2px 13px 9px;line-height:1.9';
    det.appendChild(sum); det.appendChild(log);
    host.appendChild(bn); host.appendChild(det);
    let stop=false, why=null, drawn=0, lastSt='', elSp=null;
    const draw=(d)=>{
      const tok=(d.usage&&((d.usage.in||0)+(d.usage.out||0)))||0;
      sum.textContent='세부 작업내역 '+(d.steps||[]).length+'단계'
        +(tok?(' · 토큰 '+tok.toLocaleString()):'');
      const steps=d.steps||[];
      if(steps.length<drawn){ log.innerHTML=''; drawn=0; }
      for(let i=drawn;i<steps.length;i++){
        const sp=steps[i];
        const ln=document.createElement('div');
        ln.innerHTML='<span class="muted" style="font-size:12px;margin-right:8px">'
          +esc(sp.ts)+'</span>['+(i+1)+'단계] '+esc(sp.text);
        log.appendChild(ln);
      }
      drawn=steps.length;
      const mdl=(d.engine||'')+(d.model?(' · '+d.model):'');
      if(d.status==='진행중'){
        if(lastSt!=='진행중'){
          bn.innerHTML='<span style="width:12px;height:12px;border:2px solid var(--line);'
            +'border-top-color:var(--primary);border-radius:50%;display:inline-block;'
            +'animation:kdspin 1s linear infinite"></span><b>'+esc(label)+'</b>'
            +'<span class="muted">'+esc(mdl)+'</span>';
          elSp=document.createElement('span'); elSp.className='muted';
          elSp.style.marginLeft='auto'; bn.appendChild(elSp);
          const c=document.createElement('button'); c.type='button'; c.textContent='중단';
          c.style.cssText='font-size:12px;padding:1px 9px';
          c.onclick=async()=>{ c.disabled=true;
            try{ await fetch('/api/ask/'+id+'/cancel',{method:'POST'}); }catch(_e){} };
          bn.appendChild(c);
        }
        if(elSp) elSp.textContent='경과 '+fmtDur(d.took);
      }else if(d.status==='완료'){
        det.open=false;
        bn.innerHTML=icon('check','ok-mark')+'<b>'+esc(label)+' 완료</b>'
          +'<span class="muted" style="margin-left:auto">'+fmtDur(d.took)+' · '+esc(mdl)+'</span>';
      }else{
        bn.innerHTML=icon('close','err-mark')+'<b>'+esc(label)+' '+esc(d.status)+'</b>'
          +'<span class="muted" style="margin-left:auto">'+fmtDur(d.took)+' · '+esc(mdl)+'</span>';
        if(d.error&&!why){ why=document.createElement('div');
          why.style.cssText='padding:5px 13px 9px;font-size:12px;white-space:pre-line;color:var(--urgent)';
          why.textContent=d.error; det.appendChild(why); }
      }
      lastSt=d.status;
    };
    const tick=async()=>{
      if(stop) return;
      if(!host.isConnected){ stop=true; return; }
      try{
        const r=await fetch('/api/ask/'+id);
        const d=await safeJson(r);
        if(!r.ok) throw new Error(d.detail||r.status);
        draw(d);
        if(d.status==='완료'){ stop=true;
          notifyBrowser(label+' 완료',''); res(d.result||{}); return; }
        if(d.status==='실패'||d.status==='중단'){ stop=true;
          notifyBrowser(label+' '+d.status, d.error||'');
          rej(new Error(d.error||d.status)); return; }
      }catch(e){ stop=true; rej(e); return; }
      setTimeout(tick, 1000);
    };
    tick();
  });
}
function askNotifyPermission(){
  try{ if(window.Notification && Notification.permission==='default')
    Notification.requestPermission(); }catch(_e){}
}
function notifyBrowser(title, body){
  const web=()=>{
    try{
      if(!document.hidden || !window.Notification
         || Notification.permission!=='granted') return;
      new Notification(title, {body:String(body||'').slice(0,120)});
    }catch(_e){}
  };
  fetch('/api/window/notify',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({title:String(title||''),body:String(body||'').slice(0,160)})})
    .then(r=>{ if(!r.ok) web(); }).catch(web);
}
async function safeJson(r){
  const t=await r.text();
  try{ return JSON.parse(t); }catch(_){ return {detail:(t||('HTTP '+r.status)).slice(0,160)}; }
}
let automationView='registered', automationDraftId=null, automationData=null, autoSaveCurrent=null, automationLoadSequence=0;
let automationTrialNote=null;
async function openAutomationHistory(name){
  showTab('autos');
  await showAutoView('registered');
  let card=null;
  for(let i=0;i<40 && !card;i++){
    card=document.querySelector('#auList [data-auto-name]')&&[...document.querySelectorAll('#auList [data-auto-name]')].find(c=>c.dataset.autoName===name);
    if(!card) await new Promise(r=>setTimeout(r,100));
  }
  if(!card) return;
  const hist=card.querySelector('[data-hist]');
  if(hist && !hist.open) hist.open=true;
  card.scrollIntoView({block:'start',behavior:'smooth'});
}
async function showAutoView(view){
  if(autoSaveCurrent){try{await autoSaveCurrent();}catch(_){return;}}
  autoSaveCurrent=null;automationView=view;automationDraftId=null;renderAutomationView();
  if(view==='candidates')await loadCatalog(null,'auCatalog');
}
function renderAutomationView(){
  for(const [id,view] of [['auList','registered'],['auDrafts','drafts'],['auCand','candidates'],['auEditor','editor']])el(id).hidden=automationView!==view;
  document.querySelectorAll('[data-au-view]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.auView===automationView)));
  if(automationView==='editor'){
    const draft=(automationData?.drafts||[]).find(x=>x.id===automationDraftId);
    if(draft){el('auEditor').replaceChildren(autoDraft(draft));}
    else {automationView='drafts';renderAutomationView();}
  }
}
async function openAutomationDraft(id){
  if(autoSaveCurrent){try{await autoSaveCurrent();}catch(_){return;}}
  autoSaveCurrent=null;automationDraftId=id;automationView='editor';renderAutomationView();
  el('auEditor').querySelector('h3')?.focus();
}
function automationEmpty(box,text,label,action){
  box.className='automation-empty';box.replaceChildren();
  const p=document.createElement('p');p.textContent=text;box.appendChild(p);
  if(label){const b=document.createElement('button');b.type='button';b.textContent=label;b.onclick=action;box.appendChild(b);}
}
async function loadAutos(){
  const box=el('auList'), cand=el('auLocalCandidates'); if(!box)return;
  if(autoSaveCurrent){try{await autoSaveCurrent();}catch(_){return;}}autoSaveCurrent=null;
  const sequence=++automationLoadSequence;el('auSt').textContent='불러오는 중…';
  try{
    const r=await fetch('/api/automations');
    const d=await safeJson(r);
    if(!r.ok)throw new Error(d.detail||r.status);
    if(sequence!==automationLoadSequence)return;
    el('auSt').textContent='';
    cand.innerHTML='';cand.className='';el('auDrafts').className='';
    automationData=d;const drafts=el('auDrafts');drafts.replaceChildren();
    for(const x of d.drafts||[]){const row=document.createElement('div');row.className='automation-draft-summary';
      const label=document.createElement('div');label.textContent=x.name+' · '+({review:'설정 중',passed:'시험 통과',failed:'시험 실패',testing:'시험 중',analyzing:'분석 중'}[x.state]||x.state);
      const button=document.createElement('button');button.textContent='계속 설정';button.onclick=()=>openAutomationDraft(x.id);row.append(label,button);drafts.appendChild(row);}
    if(!(d.drafts||[]).length)automationEmpty(drafts,'등록 준비 중인 작업이 없습니다.','후보·카탈로그 보기',()=>showAutoView('candidates'));
    renderAutomationView();
    (d.candidates||[]).forEach(c=>cand.appendChild(autoCand(c)));
    (d.adopted||[]).forEach(c=>cand.appendChild(autoAdopted(c)));
    if(!cand.children.length)automationEmpty(cand,'설정할 로컬 후보가 없습니다. 아래 카탈로그에서 스킬을 받으세요.');
    if((d.hidden||[]).length){const details=document.createElement('details');details.className='automation-hidden';const summary=document.createElement('summary');summary.textContent='숨긴 항목 '+d.hidden.length+'개';details.appendChild(summary);
      for(const x of d.hidden){const row=document.createElement('div');row.className='automation-draft-summary';const label=document.createElement('span');label.textContent=x.skill;row.append(label,skBtn('후보로 복원',function(){restoreAutoCandidate(x.skill,this);}));details.appendChild(row);}cand.appendChild(details);}
    if(automationView==='candidates')loadCatalog(null,'auCatalog');
    box.innerHTML='';
    if(!(d.items||[]).length){
      automationEmpty(box,'등록된 자동 작업이 없습니다.','후보·카탈로그 보기',()=>showAutoView('candidates'));
      reattachAsks();
      return;
    }
    box.className='';
    d.items.forEach(x=>box.appendChild(autoRow(x)));
    reattachAsks();
  }catch(e){if(sequence!==automationLoadSequence)return;const st=el('auSt');st.className='status err';st.setAttribute('role','alert');st.textContent='목록을 불러오지 못했습니다: '+e.message;}
}
function autoAdopted(c){
  const d=document.createElement('div');
  d.dataset.autoName=c.skill;
  d.style.cssText='border:1px solid var(--line);border-radius:8px;padding:10px 12px;'
    +'margin-bottom:8px';
  const t=document.createElement('div');
  t.style.cssText='font-size:13px;font-weight:600';
  t.textContent=c.skill+' ';
  const b=document.createElement('span');
  b.style.cssText='font-weight:400;font-size:12px;background:var(--bg);border-radius:6px;padding:2px 8px;display:inline-block;white-space:nowrap';
  b.textContent='받은 스킬'; t.appendChild(b);
  d.appendChild(t);
  if((c.refs||[]).length){
    const f=document.createElement('div');
    f.className='muted'; f.style.cssText='font-size:12px;margin-top:4px';
    f.textContent='참고 파일 '+c.refs.length+'개 · '+c.refs.join(' · ');
    d.appendChild(f);
  }
  if(c.risk){
    const r=document.createElement('div');
    r.style.cssText='font-size:12px;margin-top:4px;color:var(--soon)';
    r.textContent='확인 필요: '+c.risk;
    d.appendChild(r);
  }
  const row=document.createElement('div'); row.className='row';
  row.style.cssText='gap:6px;margin-top:8px;align-items:center';
  if(c.settings){
    const rs=document.createElement('button');
    rs.type='button'; rs.className='pri'; rs.textContent='작성자 설정으로 등록';
    rs.style.cssText='padding:4px 12px;font-size:12px';
    rs.onclick=function(){ registerShared(c.skill, this); };
    row.appendChild(rs);
    const si=document.createElement('span'); si.className='muted'; si.style.cssText='font-size:12px';
    si.textContent='설정 포함 · 인자 '+(c.settings_params||0)+'개';
    row.appendChild(si);
  }
  if((c.refs||[]).some(function(n){return String(n).toLowerCase().endsWith('.py');})){
    const ac=document.createElement('button');
    ac.type='button'; ac.textContent='자동 작업 설정';
    ac.style.cssText='padding:4px 12px;font-size:12px';
    ac.onclick=function(){ adoptCode(c.skill, this); };
    row.appendChild(ac);
  }
  const go=document.createElement('button');
  go.type='button'; go.textContent='돌려 보기';
  go.style.cssText='padding:4px 12px;font-size:12px';
  go.onclick=function(){ tryoutSkill(c.skill, this); };
  row.appendChild(go);
  const hint=document.createElement('span');
  hint.className='muted'; hint.style.cssText='font-size:12px';
  hint.textContent='기존 코드를 사용해 설정하고 시험합니다. 스킬은 그대로 유지됩니다.';
  row.appendChild(hint);
  row.appendChild(dismissBtn(c.skill));
  d.appendChild(row);
  return d;
}

async function adoptCode(name, btn){
  return busy(btn,'검토 중…',async()=>{
    const st=el('auSt'); if(st){ st.className='status'; st.textContent=''; }
    try{
      let r=await fetch('/api/automations/adopt-code',{method:'POST',
        headers:{'Content-Type':'application/json'}, body:JSON.stringify({skill:name})});
      let d=await safeJson(r); if(!r.ok)throw new Error(d.detail||r.status);
      const lines=(d.scripts||[]).map(function(sc){
        let flag=sc.block.length?('막힘: '+sc.block.join(', '))
          :(sc.warn.length?('경고: '+sc.warn.join(', ')):'특이점 없음');
        return sc.name+' ('+sc.lines+'줄 · 인자 '+sc.args+'개) · '+flag;
      }).join('\n');
      const msg='기존 코드로 등록 준비를 시작합니다.\n\n'+lines
        +'\n\n실행 파일: '+d.runner
        +(d.blocked&&d.blocked.length?'\n\n위험 조합이 있어 등록할 수 없습니다.':'\n\n이 코드로 설정할까요?');
      if(d.blocked&&d.blocked.length){ alert(msg); return; }
      if(!confirm(msg)) return;
      d=await askRun(askHost(btn),'/api/automations/adopt-code',{method:'POST',
        headers:{'Content-Type':'application/json'},
        body:JSON.stringify({skill:name, accept:true})},'코드·지침 분석');
      automationDraftId=d.draft.id;automationView='editor';await loadAutos();
    }catch(e){ if(st){ st.className='status err'; st.textContent=e.message; } }
  });
}

async function registerShared(name, btn){
  return busy(btn,'등록 중…',async()=>{
    const st=el('auSt'); if(st){ st.className='status'; st.textContent=''; }
    try{
      const r=await fetch('/api/automations/register-shared',{method:'POST',
        headers:{'Content-Type':'application/json'}, body:JSON.stringify({skill:name})});
      const d=await safeJson(r); if(!r.ok)throw new Error(d.detail||r.status);
      await showAutoView('registered'); await loadAutos();
      if(st){ st.textContent=d.name+' 등록됨 · 실행으로 첫 결과를 확인하세요'; }
    }catch(e){ if(st){ st.className='status err'; st.textContent=e.message; } }
  });
}
async function tryoutSkill(name, btn){
  return busy(btn,'여는 중…',async()=>{
    const r=await fetch('/api/automations/tryout',{method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({skill:name})});
    const d=await r.json();
    if(!r.ok)throw new Error(formatErrorMsg(d.detail,'돌리지 못했습니다'));
    if((d.warn||[]).length){
      const what=[...new Set(d.warn.map(w=>w.what+' · '+w.why))].join('\n');
      if(!confirm('이 절차서에서 확인할 점이 있습니다.\n\n'+what
                  +'\n\n그대로 돌릴까요?')) return;
    }
    showTab('research');
    newResearch();
    const q=el('rsQ'); q.value=d.prompt; q.focus();
  });
}

function autoCand(c){
  const d=document.createElement('div');
  d.dataset.autoName=c.skill;
  d.style.cssText='border:1px solid var(--primary);border-radius:8px;padding:10px 12px;'
    +'margin-bottom:8px;background:var(--surface)';
  const t=document.createElement('div');
  t.style.cssText='font-size:13px;font-weight:600';
  t.textContent=c.skill+' ';
  const b=document.createElement('span');
  b.style.cssText='font-weight:400;font-size:12px;background:var(--tint);border-radius:6px;padding:2px 8px';
  b.textContent='후보'; t.appendChild(b);
  d.appendChild(t);
  const said=[c.script?('스크립트 '+c.script):'', c.missing||''].filter(Boolean);
  if(said.length){
    const w=document.createElement('div');
    w.className='muted'; w.style.cssText='font-size:12px;margin-top:3px';
    w.textContent=said.join(' · ');
    d.appendChild(w);
  }
  const note=document.createElement('textarea');
  note.rows=2; note.dataset.note='1';
  note.placeholder='예: 대상은 코스닥만, 기간은 최근 1주, 결과는 회사별 시트로';
  note.style.cssText='width:100%;margin-top:8px;padding:8px 10px;border:1px solid var(--line);'
    +'border-radius:8px;font:inherit;font-size:12.5px;resize:vertical';
  d.appendChild(note);
  const row=document.createElement('div'); row.className='row'; row.style.cssText='gap:6px;margin-top:8px;align-items:center';
  const mk=document.createElement('button');
  mk.type='button'; mk.textContent='설정 분석·검토';
  mk.style.cssText='padding:4px 12px;font-size:12px';
  mk.onclick=function(){ makeAuto(c.skill, this, note.value); };
  row.appendChild(mk);
  row.appendChild(dismissBtn(c.skill));

  d.appendChild(row);
  return d;
}
async function restoreAutoCandidate(skill,btn){
  return busy(btn,'복원 중…',async()=>{const r=await fetch('/api/automations/restore-candidate',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({skill})});const d=await safeJson(r);if(!r.ok)throw new Error(d.detail);await loadAutos();await loadCatalog();});
}
function dismissBtn(skill){
  const b=document.createElement('button');
  b.type='button'; b.textContent='후보에서 숨기기';
  b.style.cssText='padding:4px 12px;font-size:12px;margin-left:auto';
  b.onclick=async function(){
    try{
      const r=await fetch('/api/automations/dismiss',{method:'POST',
        headers:{'Content-Type':'application/json'}, body:JSON.stringify({skill})});
      const d=await safeJson(r); if(!r.ok)throw new Error(d.detail||r.status);
      loadAutos();
    }catch(e){ alert('감추지 못했습니다: '+e.message); }
  };
  return b;
}
async function makeAuto(skill, btn, note){
  const host=askHost(btn);
  return busy(btn,'만드는 중…',async()=>{
    try{
      const d=await askRun(host, '/api/automations/from-skill',
        {method:'POST', headers:{'Content-Type':'application/json'},
         body:JSON.stringify({skill:skill, note:note||''})}, '자동 작업으로 만들기');
      automationView='drafts';await loadAutos();
      const draft=(automationData?.drafts||[]).find(x=>x.source===skill&&!x.editing);if(draft)await openAutomationDraft(draft.id);
    }catch(e){automationView='drafts';await loadAutos();}
  });
}
const AU_TRIG={manual:'수동', schedule:'주기', trial:'등록 시험', repair_trial:'코드 수정 시험', agent:'에이전트'};
function auFileLabel(f){
  return String(f||'').split('/').pop().replace(/^[0-9]{8}_[0-9]{6}_/,'');
}
function auReasonOf(t){
  const ls=(t||'').trim().split('\n').map(x=>x.trim()).filter(Boolean);
  if(!ls.length) return '';
  const guide=ls.filter(x=>x.startsWith('[안내]')).pop()||'';
  let core=ls[0];
  if(core.startsWith('Traceback')){
    core=ls.filter(x=>!x.startsWith('[안내]')&&!x.startsWith('File ')
      &&!x.startsWith('Traceback')).pop()||core;
  }
  return (core+(guide?(' · '+guide):'')).slice(0,160);
}
function autoRunLabel(run){return run.cancelled||run.stderr==='사용자 중단'?'사용자가 중단함':run.ok?'성공':'실패';}
function auBadgeSet(b, last){
  if(!last||!last.ts){ b.style.display='none'; return; }
  b.style.display='';
  const when=String(last.ts||'').replace('T',' ').slice(5,16);
  if(last.ok){
    sayOk(b,'성공 · '+(last.took||0)+'초 · '+when);
    b.style.background='var(--ok-bg)'; b.style.color='var(--ok)'; b.style.border='1px solid var(--line)';
  }else{
    b.textContent=autoRunLabel(last)+' · '+(last.took||0)+'초 · '+when;
    b.style.background=last.cancelled?'var(--surface)':'var(--urgent-bg)'; b.style.color=last.cancelled?'var(--muted)':'var(--urgent)'; b.style.border='1px solid var(--line)';
  }
}
function auBadgeRunning(card){
  const b=card&&card.querySelector('[data-badge]'); if(!b) return;
  b.style.display=''; b.textContent='진행 중';
  b.style.background='var(--tint)'; b.style.color='var(--primary)'; b.style.border='1px solid var(--line)';
}
function auChip(label, fn){
  const b=document.createElement('button'); b.type='button'; b.textContent=label;
  b.style.cssText='padding:4px 13px;font-size:12px;border-radius:999px;'
    +'border:1px solid var(--line);background:var(--surface)';
  b.onclick=fn; return b;
}
function auMenu(items){
  const wrap=document.createElement('span');
  wrap.style.cssText='margin-left:auto;position:relative';
  const b=document.createElement('button'); b.type='button'; b.textContent='⋯';
  b.title='관리';
  b.style.cssText='padding:4px 11px;font-size:13px;color:var(--muted)';
  const m=document.createElement('div'); m.dataset.aumenu='1';
  m.style.cssText='display:none;position:absolute;right:0;top:30px;background:var(--surface);'
    +'border:1px solid var(--line);border-radius:10px;box-shadow:0 8px 24px rgba(0,0,0,.12);'
    +'min-width:110px;z-index:5';
  items.forEach(function(it3){
    const it=document.createElement('div');
    it.textContent=it3[0];
    it.style.cssText='padding:8px 14px;cursor:pointer;font-size:12.5px'
      +(it3[2]?';color:var(--urgent);border-top:1px solid var(--line)':'');
    it.onmouseenter=function(){ it.style.background='var(--bg)'; };
    it.onmouseleave=function(){ it.style.background=''; };
    it.onclick=function(ev){ ev.stopPropagation(); m.style.display='none'; it3[1].call(it, ev); };
    m.appendChild(it);
  });
  b.onclick=function(ev){ ev.stopPropagation();
    document.querySelectorAll('[data-aumenu]').forEach(function(x){ if(x!==m) x.style.display='none'; });
    m.style.display=(m.style.display==='none')?'block':'none'; };
  wrap.appendChild(b); wrap.appendChild(m);
  return wrap;
}
document.addEventListener('click', function(){
  document.querySelectorAll('[data-aumenu]').forEach(function(x){ x.style.display='none'; });
});
async function auHistLoad(name, sm, body){
  body.innerHTML='<div class="muted" style="font-size:12px;padding:6px 2px">불러오는 중…</div>';
  try{
    const d=await (await fetch('/api/automations/'+encodeURIComponent(name))).json();
    const runs=d.history||[];
    const asks=(d.asks||[]).map(a=>({ask:true, ts:a.ts, ok:a.status==='완료', cancelled:a.status==='중단',
      label:a.label, took:a.took, stderr:a.error||'', id:a.id, summary:a.summary||''}));
    const hs=runs.concat(asks).sort((a,b)=>String(b.ts||'').localeCompare(String(a.ts||'')));
    const okN=runs.filter(function(h){return h.ok;}).length;const stopped=runs.filter(h=>autoRunLabel(h)==='사용자가 중단함').length;
    sm.textContent='실행 기록 '+(d.runs||runs.length)+'회 · 성공 '+okN+' · 실패 '+(runs.length-okN-stopped)+' · 중단 '+stopped
      +(asks.length?' · 코드 수정 '+asks.length+'회':'');
    if(!hs.length){
      body.innerHTML='<div class="muted" style="font-size:12px;padding:6px 2px">아직 실행한 적이 없습니다.</div>';
      return;
    }
    const tb=document.createElement('table');
    tb.style.cssText='width:100%;border-collapse:collapse;font-size:12px;margin-top:2px';
    const hr=document.createElement('tr');
    ['결과','시각','계기','소요','만든 파일','사유'].forEach(function(h){
      const th=document.createElement('th');
      th.style.cssText='text-align:left;color:var(--muted);font-weight:500;padding:5px 8px;'
        +'border-top:1px solid var(--line)';
      th.textContent=h; hr.appendChild(th);
    });
    tb.appendChild(hr);
    hs.forEach(function(h, hi){
      const tr=document.createElement('tr');
      if(hi===0 && !h.ok && !h.cancelled) tr.style.background='var(--urgent-bg)';
      [h.ask?(h.cancelled?'중단':h.ok?'완료':'실패'):autoRunLabel(h),
       String(h.ts||'').replace('T',' ').slice(5,16),
       h.ask?(h.label||'코드 고치기'):(AU_TRIG[h.trigger]||h.trigger||''),
       (h.took||0)+'초', null, h.ask?(h.stderr||h.summary||''):auReasonOf(h.stderr)].forEach(function(c, i){
        const td=document.createElement('td');
        td.style.cssText='padding:5px 8px;border-top:1px solid var(--line)'
          +(i===0?(h.ok?';color:var(--ok)':h.cancelled?';color:var(--muted)':';color:var(--urgent)'):'');
        if(i===4 && h.ask){
          const a=document.createElement('a');
          a.href='/api/ask/'+encodeURIComponent(h.id)+'/log'; a.target='_blank'; a.rel='noopener';
          a.textContent='원문 로그'; a.style.cssText='color:var(--primary);text-decoration:underline';
          td.appendChild(a);
        }else if(i===4){
          (h.files||[]).forEach(function(f, j){
            if(j) td.appendChild(document.createTextNode(' · '));
            const a=document.createElement('a');
            a.href=autoFileUrl(name, f);a.onclick=ev=>{ev.preventDefault();autoPreview(name,f,h);}; a.target='_blank'; a.rel='noopener';
            a.textContent=auFileLabel(f); a.style.cssText='color:var(--primary);text-decoration:underline';
            td.appendChild(a);td.appendChild(autoDownload(name,f));
          });
        }else td.textContent=c;
        tr.appendChild(td);
      });
      tb.appendChild(tr);
    });
    body.innerHTML=''; body.appendChild(tb);
  }catch(e){
    body.innerHTML='<div class="status err" style="font-size:12px">'+esc(e.message)+'</div>';
  }
}
function auAfterRun(out, run){
  const card=out.closest('[data-auto-name]'); if(!card) return;
  const b=card.querySelector('[data-badge]');
  if(b) auBadgeSet(b, Object.assign({ts:new Date().toISOString()}, run));
  const hist=card.querySelector('[data-hist]');
  if(!hist) return;
  hist.dataset.loaded='';
  const sm=hist.querySelector('summary'), body=hist.querySelector('[data-histbody]');
  if(!run.ok && !hist.open){ hist.open=true; }
  else if(hist.open && sm && body){ hist.dataset.loaded='1'; auHistLoad(card.dataset.autoName, sm, body); }
}
function autoRow(x){
  const d=document.createElement('div');
  d.dataset.autoName=x.name;
  d.className='automation-card';
  d.style.cssText='border:1px solid var(--line);border-radius:8px;padding:10px 12px;'
    +'margin-bottom:8px;background:var(--surface)';
  const t=document.createElement('div');
  t.style.cssText='font-size:13px;font-weight:600;display:flex;align-items:center;gap:8px';
  const tn=document.createElement('span'); tn.textContent=x.name; t.appendChild(tn);
  const meta=document.createElement('span');
  meta.className='muted'; meta.style.cssText='font-weight:400;font-size:12px';
  meta.textContent=(x.schedule_ko||'수동 실행')+' · '+(x.runs||0)+'회'+(x.next_run?' · 다음 '+x.next_run.replace('T',' '):'');
  t.appendChild(meta);
  const badge=document.createElement('span');
  badge.dataset.badge='1';
  badge.style.cssText='margin-left:auto;font-weight:500;font-size:12px;padding:2px 10px;'
    +'border-radius:999px;cursor:pointer;white-space:nowrap';
  badge.title='실행 기록';
  auBadgeSet(badge, x.last);
  t.appendChild(badge);
  const s=document.createElement('div');
  s.className='muted'; s.style.cssText='font-size:12px;margin-top:3px';
  s.textContent=x.summary||'';
  d.appendChild(t); d.appendChild(s);
  const pbox=document.createElement('div');
  pbox.className='grid2 automation-run-fields';
  (x.params||[]).filter(p=>(p.mode||'exposed')==='exposed' || p.secret).forEach(p=>{
    const lab=document.createElement('div');
    lab.className='automation-run-field';
    const caption=document.createElement('label');
    caption.textContent=p.label||p.key;
    lab.appendChild(caption);
    if(p.secret){
      const tag=document.createElement('span');
      tag.style.cssText='margin-left:4px;font-size:12px;background:var(--tint);'
        +'border-radius:6px;padding:3px 8px';
      tag.textContent='저장된 키 사용';
      lab.appendChild(tag); pbox.appendChild(lab);
      return;
    }
    const inp=automationParamInput(p, p.default??'');
    inp.placeholder=p.help||'';
    inp.dataset.key=p.key;
    const control=inp.matches('input,select,textarea')?inp:inp.querySelector('input:not([hidden]),select');
    if(control){control.id='auto-field-'+crypto.randomUUID();caption.htmlFor=control.id;}
    if(RELDATE.test(String(p.default||''))){
      inp.title='실행 시점 기준으로 계산됩니다';
    }
    lab.appendChild(inp); pbox.appendChild(lab);
  });
  const conditions=document.createElement('details');conditions.className='automation-conditions';
  const caption=document.createElement('summary');caption.textContent='실행 조건 변경';
  const summary=document.createElement('div');summary.className='muted automation-condition-summary';
  const updateSummary=()=>{
    const fields=[...pbox.querySelectorAll('[data-key]')].map(i=>{
      const p=x.params.find(p=>p.key===i.dataset.key);
      return (p?.label||i.dataset.key)+': '+autoConditionValue(i.value,p);
    });
    summary.textContent=(fields.slice(0,3).join(' · ')||'저장된 조건으로 실행')+(fields.length>3?' · 외 '+(fields.length-3)+'개':'');
  };
  pbox.addEventListener('change',updateSummary);updateSummary();conditions.append(caption,pbox);d.append(summary,conditions);
  const row=document.createElement('div'); row.className='row';
  row.style.cssText='gap:8px;margin-top:8px;align-items:center';
  const runB=document.createElement('button');
  runB.type='button'; runB.textContent='실행'; runB.className='pri';
  runB.style.cssText='padding:5px 20px;font-size:12.5px;font-weight:600';
  runB.onclick=function(){ runAuto(x.name, d, this); };
  row.appendChild(runB);
  row.appendChild(auChip('주기 '+(x.schedule?(x.schedule_ko||x.schedule):'없음'),
    function(){ setAutoSchedule(x.name, x.schedule||'', this); }));
  row.appendChild(auChip('제한 '+Math.round((x.timeout||900)/60)+'분',
    function(){ setAutoTimeout(x.name, x.timeout||900, this); }));
  row.appendChild(auChip('입력 설정 수정', async function(){
    try{const data=await askRun(askHost(this),'/api/automations/'+encodeURIComponent(x.name)+'/review-settings',{method:'POST'},'코드·지침 분석');automationDraftId=data.draft.id;automationView='editor';await loadAutos();}
    catch(e){alert(e.message);}
  }));
  row.appendChild(auMenu([
    ['코드 보기', function(){ viewAuto(x.name,'code'); }],
    ['폴더 열기', function(){ revealAuto(x.name, this); }],
    ['삭제', function(){ autoRemove(x.name, this); }, true]
  ]));
  d.appendChild(row);
  const hist=document.createElement('details'); hist.dataset.hist='1';
  hist.style.cssText='margin-top:8px;border:1px solid var(--line);border-radius:8px;background:var(--bg)';
  const hsm=document.createElement('summary');
  hsm.className='muted'; hsm.style.cssText='cursor:pointer;font-size:12px;padding:6px 10px';
  hsm.textContent='실행 기록 '+(x.runs||0)+'회';
  const hbody=document.createElement('div');
  hbody.dataset.histbody='1'; hbody.style.cssText='padding:0 10px 8px;overflow-x:auto';
  hist.appendChild(hsm); hist.appendChild(hbody);
  hist.ontoggle=function(){
    if(hist.open && !hist.dataset.loaded){ hist.dataset.loaded='1'; auHistLoad(x.name, hsm, hbody); }
  };
  badge.onclick=function(){ hist.open=!hist.open; };
  d.appendChild(hist);
  const rev=document.createElement('details');
  rev.dataset.rev='1';
  rev.style.cssText='margin-top:8px';
  const sm=document.createElement('summary');
  sm.className='muted'; sm.style.cssText='cursor:pointer;font-size:12px';
  sm.textContent='코드 고치기 (AI 에게 요청)';
  rev.appendChild(sm);
  const ta=document.createElement('textarea');
  ta.rows=2; ta.dataset.revta='1';
  ta.placeholder='예: 원문 캐시는 .cache 폴더에 저장 · 결과에 회사명 열 추가 · 기간 인자를 -1m 기본으로';
  ta.style.cssText='width:100%;margin-top:6px;padding:8px 10px;border:1px solid var(--line);'
    +'border-radius:8px;font:inherit;font-size:12.5px;resize:vertical';
  rev.appendChild(ta);
  const rrow=document.createElement('div');
  rrow.className='row'; rrow.style.cssText='gap:6px;margin-top:6px';
  let stageSel=null;
  if((x.pipeline||[]).length>1){
    stageSel=document.createElement('select');
    stageSel.style.cssText='font-size:12px;padding:3px 6px;border:1px solid var(--line);border-radius:7px';
    x.pipeline.forEach(function(st){
      const o=document.createElement('option'); o.value=st; o.textContent=st;
      stageSel.appendChild(o);
    });
    stageSel.value=x.pipeline[x.pipeline.length-1];
    rrow.appendChild(stageSel);
  }
  const rb=document.createElement('button');
  rb.type='button'; rb.textContent='고치기'; rb.style.cssText='padding:4px 12px;font-size:12px';
  rb.onclick=function(){ reviseAuto(x.name, ta.value, this, stageSel?stageSel.value:''); };
  rrow.appendChild(rb);
  rrow.appendChild(skBtn('이전 판', ()=>viewAuto(x.name,'versions')));
  rev.appendChild(rrow);
  d.appendChild(rev);
  const outBox=document.createElement('div');
  outBox.style.cssText='margin-top:8px'; outBox.dataset.out='1';
  d.appendChild(outBox);
  setTimeout(()=>pollAuto(x.name,outBox),0);
  return d;
}
async function reviseAuto(name, note, btn, file){
  const host=askHost(btn);
  if(!(note||'').trim()){ host.innerHTML='';
    const m=document.createElement('div'); m.className='status err';
    m.style.cssText='font-size:12.5px;margin-top:6px';
    m.textContent='무엇을 고칠지 적어 주세요.'; host.appendChild(m); return; }
  return busy(btn,'고치는 중…',async()=>{
    try{
      await askRun(host,
        '/api/automations/'+encodeURIComponent(name)+'/revise',
        {method:'POST', headers:{'Content-Type':'application/json'},
         body:JSON.stringify({note:note, file:file||''})}, '코드 고치기');
      await keepAskResult(host, name);
    }catch(e){  }
  });
}
async function runAuto(name, card, btn){
  const params={};
  card.querySelectorAll('[data-key]').forEach(i=>params[i.dataset.key]=i.value);
  const out=card.querySelector('[data-out]');
  out.className='muted'; out.style.fontSize='12px'; out.textContent='시작하는 중…';
  auBadgeRunning(card);
  return busy(btn,'실행 중…',async()=>{
    try{
      const r=await fetch('/api/automations/'+encodeURIComponent(name)+'/run',{method:'POST',
        headers:{'Content-Type':'application/json'},body:JSON.stringify({params:params})});
      const d=await r.json();
      if(!r.ok)throw new Error(formatErrorMsg(d.detail,'실패'));
      out.dataset.started='1';
    }catch(e){ out.className='status err'; out.textContent=e.message; }
  });
}
async function pollAuto(name, out){
  let active=false, lastStamp=null, panel=null;
  const card=out.closest('.automation-card');
  const runButton=card.querySelector('button');
  while(out.isConnected){
    try{
      const response=await fetch('/api/automations/'+encodeURIComponent(name)+'/status');
      if(!response.ok)throw new Error('진행 상태를 확인하지 못했습니다. 다시 연결하는 중입니다.');
      const d=await response.json();
      if(!out.isConnected)return;
      if(d.running){
        active=true;runButton.disabled=true;auBadgeRunning(card);
        if(!panel){
          out.replaceChildren();out.className='automation-live';
          const head=document.createElement('div');head.className='row';
          const label=document.createElement('span');label.setAttribute('role','status');
          const stop=document.createElement('button');stop.type='button';stop.textContent='중단';
          stop.onclick=async()=>{stop.disabled=true;stop.textContent='중단 요청 중…';try{const r=await fetch('/api/automations/'+encodeURIComponent(name)+'/cancel',{method:'POST'});if(!r.ok)throw new Error('중단 요청 실패');}catch(e){label.textContent=e.message;stop.disabled=false;stop.textContent='중단';}};
          const current=document.createElement('div');
          const details=document.createElement('details');details.open=true;
          const summary=document.createElement('summary');summary.textContent='실시간 실행 로그';
          const log=document.createElement('pre');log.className='automation-live-log';
          details.append(summary,log);head.append(label,stop);out.append(head,current,details);
          panel={label,current,log};
        }
        const st=d.running, sec=st.since?Math.max(0,Math.round((Date.now()-new Date(st.since).getTime())/1000)):0;
        panel.label.textContent=(st.state==='queued'?'실행 대기 중':(st.trigger==='schedule'?'예약 실행 중':'실행 중'))+' · '+sec+'초';
        panel.current.textContent=st.message||'실행 환경을 준비하고 있습니다.';
        const follow=panel.log.scrollHeight-panel.log.scrollTop-panel.log.clientHeight<24;
        panel.log.textContent=st.output||'처리 로그가 출력되면 여기에 표시됩니다.';
        if(follow)panel.log.scrollTop=panel.log.scrollHeight;
      }else{
        if(active||out.dataset.started||(lastStamp!==null&&lastStamp!==(d.last?.ts||''))){
          showAutoRun(out,d.last||{},name);auAfterRun(out,d.last||{});
        }
        runButton.disabled=false;active=false;panel=null;delete out.dataset.started;
      }
      lastStamp=d.last?.ts||'';
    }catch(e){if(!out.isConnected)return;if(panel)panel.label.textContent='연결 재시도 중';}
    await new Promise(r=>setTimeout(r,1500));
  }
}
function autoFileUrl(name, rel){
  return '/api/automations/'+encodeURIComponent(name)+'/files/'
    +rel.split('/').map(encodeURIComponent).join('/');
}
function showAutoRun(out, run, name){
  out.className=''; out.style.fontSize='';
  out.innerHTML='';
  const head=document.createElement('div');
  head.className=run.ok||run.cancelled?'status':'status err';
  head.style.fontSize='12.5px';
  const rel=Object.entries(run.resolved||{}).filter(([k,v])=>String((run.params||{})[k]||'')!==String(v));
  head.textContent=autoRunLabel(run)+' · '+(run.took||0)+'초'
    +(rel.length?(' · 기간 '+rel.map(([k,v])=>k+'='+v).join(' ')):'');
  if(!run.ok&&!run.cancelled&&run.stderr!=='사용자 중단'){
    const fx=document.createElement('button');
    fx.type='button'; fx.textContent='이 사유로 코드 고치기';
    fx.style.cssText='font-size:12px;padding:2px 10px;margin-left:10px';
    fx.onclick=function(){
      const card=out.closest('[data-auto-name]'); if(!card) return;
      const rev=card.querySelector('[data-rev]'), ta=card.querySelector('[data-revta]');
      if(rev) rev.open=true;
      if(ta){ ta.value=auReasonOf(run.stderr)||ta.value; ta.scrollIntoView({block:'center'}); ta.focus(); }
    };
    head.appendChild(fx);
  }
  out.appendChild(head);
  if((run.files||[]).length){
    const fl=document.createElement('div');
    fl.style.cssText='font-size:12.5px;margin-top:4px';
    fl.appendChild(document.createTextNode('만든 파일: '));
    run.files.forEach((f,i)=>{
      if(i) fl.appendChild(document.createTextNode(' · '));
      const a=document.createElement('a');
      a.href=autoFileUrl(name,f);a.onclick=ev=>{ev.preventDefault();autoPreview(name,f,run);}; a.target='_blank'; a.rel='noopener';
      a.textContent=auFileLabel(f); a.style.cssText='color:var(--primary);text-decoration:underline';
      fl.appendChild(a);fl.appendChild(autoDownload(name,f));
    });
    out.appendChild(fl);
  }
  const log=document.createElement('pre');
  log.className='muted';
  log.style.cssText='white-space:pre-wrap;font-size:12px;line-height:1.6;max-height:200px;'
    +'overflow:auto;border:1px solid var(--line);border-radius:8px;padding:8px;margin:6px 0 0';
  log.textContent=(run.stdout||'')+(run.stderr?('\n--- 오류 ---\n'+run.stderr):'');
  if(log.textContent.trim()) out.appendChild(log);
}
async function viewAuto(name, what){
  try{
    const d=await (await fetch('/api/automations/'+encodeURIComponent(name))).json();
    el('fmTitle').textContent=name;
    el('fmMeta').textContent=(what==='code'?'run.py':'실행 기록');
    el('fmCopyBtn').style.display='none'; el('fmDlBtn').style.display='none';
    if(what==='code'){
      const pre=document.createElement('pre');
      pre.style.cssText='white-space:pre-wrap;font-family:ui-monospace,monospace;font-size:12px;line-height:1.6';
      pre.textContent=d.code||'(없음)';
      el('fmBody').innerHTML=''; el('fmBody').appendChild(pre);
    }else{
      const fileLinks=(files)=>(files||[]).map(f=>
        '<a data-auto-file="'+esc(f)+'" href="'+autoFileUrl(name,f)+'" target="_blank" rel="noopener" '
        +'style="color:var(--primary);text-decoration:underline">'+esc(f)+'</a>').join(' · ');
      const reasonOf=(t)=>{
        const ls=(t||'').trim().split('\n').map(x=>x.trim()).filter(Boolean);
        if(!ls.length) return '';
        const guide=ls.filter(x=>x.startsWith('[안내]')).pop()||'';
        let core=ls[0];
        if(core.startsWith('Traceback')){
          core=ls.filter(x=>!x.startsWith('[안내]')&&!x.startsWith('File ')
            &&!x.startsWith('Traceback')).pop()||core;
        }
        return (core+(guide?(' · '+guide):'')).slice(0,120);
      };
      const trigKo=AU_TRIG;
      const rows=(d.history||[]).map(h=>[
        esc(String(h.ts||'').replace('T',' ').slice(5,16)),
        esc(trigKo[h.trigger]||h.trigger||''),
        autoRunLabel(h), esc((h.took||0)+'초'), fileLinks(h.files),
        esc(reasonOf(h.stderr))]);
      el('fmBody').innerHTML=(rows.length
        ? tableHtml([['시각','계기','결과','소요','만든 파일','사유']].concat(rows), null, true)
        : '<div class="muted">아직 실행한 적이 없습니다.</div>')
        + '<div class="muted" style="font-size:12px;margin-top:10px">폴더: '
        + esc(d.dir||'') + '</div>';
    }
    el('fmBody').querySelectorAll('[data-auto-file]').forEach(a=>{a.onclick=e=>{e.preventDefault();autoPreview(name,a.dataset.autoFile);};a.after(autoDownload(name,a.dataset.autoFile));});
    el('fileModal').style.display='flex';
  }catch(e){ el('auSt').className='status err'; el('auSt').textContent=e.message; }
}
let AUTO_SETTINGS=null;
function closeAutoSettings(){ el('autoSettingsModal').style.display='none'; }
function autoScheduleFields(){
  const f=el('autoFrequency').value;
  for(const [id,show] of [['autoWeekLabel',f==='weekly'],['autoDayLabel',f==='monthly'],['autoTimeLabel',!!f]]){
    el(id).hidden=!show; el(id).querySelector('input,select').disabled=!show;
  }
}
function setAutoSchedule(name, cur){
  AUTO_SETTINGS={name,kind:'schedule'};
  const parts=(cur||'').split(' ');
  el('autoFrequency').disabled=false; el('autoFrequency').value=parts[0]||'';
  el('autoWeek').value=parts[0]==='weekly'?parts[1]:'0';
  el('autoDay').value=parts[0]==='monthly'?parts[1]:'1';
  el('autoTime').value=parts.at(-1)?.includes(':')?parts.at(-1).padStart(5,'0'):'09:00';
  el('autoScheduleFields').hidden=false; el('autoTimeoutLabel').hidden=true;
  el('autoMinutes').disabled=true; autoScheduleFields();
  el('autoSettingsStatus').textContent=''; el('autoSettingsModal').style.display='flex';
}
async function saveAutoSettings(form){
  if(!form.reportValidity()) return;
  const {name,kind}=AUTO_SETTINGS;
  let payload;
  if(kind==='schedule'){
    const f=el('autoFrequency').value;
    payload={schedule:f?[f,...(f==='weekly'?[el('autoWeek').value]:f==='monthly'?[el('autoDay').value]:[]),el('autoTime').value].join(' '):''};
  }else payload={timeout:Math.round(Number(el('autoMinutes').value)*60)};
  await busy(form.querySelector('[type=submit]'),'저장 중…',async()=>{
    try{
      const r=await fetch('/api/automations/'+encodeURIComponent(name)+'/'+kind,{
        method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
      const d=await r.json(); if(!r.ok) throw new Error(formatErrorMsg(d.detail,'저장 실패'));
      closeAutoSettings(); loadAutos();
    }catch(e){ el('autoSettingsStatus').textContent=e.message; }
  });
}
async function restoreAuto(name, file, btn){
  return busy(btn,'되돌리는 중…',async()=>{
    try{
      const r=await fetch('/api/automations/'+encodeURIComponent(name)+'/restore',{method:'POST',
        headers:{'Content-Type':'application/json'},body:JSON.stringify({file:file})});
      if(!r.ok)throw new Error((await r.json()).detail||r.status);
      el('auSt').className='status'; sayOk(el('auSt'),'되돌렸습니다');
      closeFileModal(); loadAutos();
    }catch(e){ el('auSt').className='status err'; el('auSt').textContent=e.message; }
  });
}

async function revealAuto(name, btn){
  return busy(btn,'여는 중…',async()=>{
    const st=el('auSt'); st.className='status';
    try{
      const r=await fetch('/api/automations/'+encodeURIComponent(name)+'/reveal',{method:'POST'});
      const d=await r.json(); if(!r.ok)throw new Error(formatErrorMsg(d.detail,'실패'));
      sayOk(st,''+d.dir);
    }catch(e){ st.className='status err'; st.textContent=e.message; }
  });
}

function setAutoTimeout(name, cur){
  AUTO_SETTINGS={name,kind:'timeout'};
  el('autoScheduleFields').hidden=true; el('autoTimeoutLabel').hidden=false;
  el('autoScheduleFields').querySelectorAll('input,select').forEach(n=>n.disabled=true);
  el('autoMinutes').disabled=false; el('autoMinutes').value=(cur||900)/60;
  el('autoSettingsStatus').textContent=''; el('autoSettingsModal').style.display='flex';
}
async function autoRemove(name, btn){
  return busy(btn,'삭제 중…',async()=>{
    try{
      await fetch('/api/automations/'+encodeURIComponent(name)+'/remove',{method:'POST'});
      loadAutos();
    }catch(e){ el('auSt').className='status err'; el('auSt').textContent=e.message; }
  });
}
async function keepAskResult(host, name){
  const html=host?host.innerHTML:'';
  await loadAutos();
  if(!html||!name) return;
  const sel='[data-auto-name="'+((window.CSS&&CSS.escape)?CSS.escape(name):name)+'"]';
  const card=document.querySelector(sel);
  if(!card) return;
  let h=card.querySelector(':scope > [data-askhost]');
  if(!h){ h=document.createElement('div'); h.dataset.askhost='1'; card.appendChild(h); }
  h.innerHTML=html;
}
async function reattachAsks(){
  try{
    const d=await safeJson(await fetch('/api/ask/active'));
    (d.items||[]).forEach(j=>{
      const card=document.querySelector('[data-auto-name="'+(window.CSS&&CSS.escape?CSS.escape(j.target):j.target)+'"]');
      let host;
      if(card){
        host=card.querySelector(':scope > [data-askhost]');
        if(!host){ host=document.createElement('div'); host.dataset.askhost='1'; card.appendChild(host); }
      }else{
        const anchor=el('auCand'); if(!anchor) return;
        host=document.createElement('div'); host.dataset.askhost='1';
        anchor.parentNode.insertBefore(host, anchor);
      }
      askWatch(host, j.id, j.label).then(()=>loadAutos()).catch(()=>{});
    });
  }catch(_e){}
}
async function autoTick(btn){
  return busy(btn,'검사 중…',async()=>{
    const st=el('auSt'); st.className='status';
    try{
      const r=await fetch('/api/automations/tick',{method:'POST'});
      const d=await safeJson(r);
      if(!r.ok)throw new Error(d.detail||r.status);
      if((d.fired||[]).length) sayOk(st,'실행: '+d.fired.join(', ')); else st.textContent='지금 돌릴 것이 없습니다.';
      loadAutos();
    }catch(e){ st.className='status err'; st.textContent=e.message; }
  });
}

function _xsRow(name, desc, btnLabel, fn){
  const d=document.createElement('div');
  d.className='row';
  d.style.cssText='gap:8px;align-items:center;padding:4px 8px;border-bottom:1px solid var(--line);font-size:12.5px';
  const b=document.createElement('b'); b.textContent=name; d.appendChild(b);
  const sp=document.createElement('span');
  sp.className='muted'; sp.style.cssText='flex:1;font-size:12px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap';
  sp.textContent=desc||''; d.appendChild(sp);
  if(btnLabel){
    const bt=document.createElement('button'); bt.type='button';
    bt.style.cssText='padding:2px 10px;font-size:12px';
    bt.textContent=btnLabel; bt.dataset.name=name;
    bt.onclick=function(){ fn(this); };
    d.appendChild(bt);
  }
  return d;
}
async function loadAgentSkills(){
  const bs=document.getElementById('bsNames'), box=document.getElementById('xsList');
  if(!bs||!box) return;
  try{
    const d=await (await fetch('/api/skills/agent/list')).json();
    const base=(d.skills||[]).filter(x=>x.kind==='기본포함'||x.kind==='기본');
    const user=(d.skills||[]).filter(x=>!(x.kind==='기본포함'||x.kind==='기본'));
    BASE_SKILLS.agent=base.map(x=>x.name);drawBaseSkills();
    box.textContent='';
    if(!user.length){ box.textContent='설치한 스킬이 없습니다'; return; }
    box.className='';
    user.forEach(x=>box.appendChild(_xsRow(x.name, x.desc, '삭제', async function(el){
      await busy(el, '삭제 중…', async()=>{
        const r=await fetch('/api/skills/agent/'+encodeURIComponent(el.dataset.name)+'/remove',{method:'POST'});
        if(r.ok) loadAgentSkills();
      });
    })));
  }catch(e){ box.textContent='목록을 불러오지 못했습니다'; }
}
function _xsError(id, msg, warn){
  const e=document.getElementById(id);
  if(!e) return;
  if(!msg){ e.style.display='none'; e.textContent=''; return; }
  e.style.color = warn ? 'var(--soon)' : 'var(--urgent)';
  e.style.display=''; e.textContent=msg;
}
async function installSkillUrl(btn, name){
  const url=(document.getElementById('xsUrl').value||'').trim();
  if(!url){ _xsError('xsErr','GitHub 주소를 적어 주세요.'); return; }
  _xsError('xsErr');
  await busy(btn, '설치 중…', async()=>{
    try{
      const body={url}; if(name) body.name=name;
      const r=await fetch('/api/skills/agent/fetch',{method:'POST',
        headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
      const d=await r.json().catch(()=>({}));
      if(!r.ok){ _xsError('xsErr', d.detail||('설치 실패 ('+r.status+')')); return; }
      const pick=document.getElementById('xsPick');
      if(d.collection){
        pick.style.display=''; pick.textContent='';
        const hd=document.createElement('div');
        hd.className='muted'; hd.style.cssText='padding:5px 8px;font-size:12px';
        hd.textContent='저장소에서 찾은 스킬 '+d.skills.length+'건';
        pick.appendChild(hd);
        d.skills.forEach(x=>pick.appendChild(_xsRow(x.name, x.path, '설치', function(el){
          installSkillUrl(el, el.dataset.name);
        })));
        return;
      }
      pick.style.display='none';
      if(d.warns&&d.warns.length) _xsError('xsErr', d.name+' 설치됨 · 확인할 것: '+d.warns.join(' / '), true);
      loadAgentSkills();
    }catch(e){ _xsError('xsErr','설치 실패: '+e); }
  });
}
async function installSkillFile(inp){
  const f=inp.files&&inp.files[0];
  if(!f) return;
  _xsError('xsErr');
  const fd=new FormData(); fd.append('file', f);
  await busy(inp, '설치 중…', async()=>{
    try{
      const r=await fetch('/api/skills/agent/upload',{method:'POST', body:fd});
      const d=await r.json().catch(()=>({}));
      if(!r.ok){ _xsError('xsErr', d.detail||('설치 실패 ('+r.status+')')); return; }
      if(d.warns&&d.warns.length) _xsError('xsErr', d.name+' 설치됨 · 확인할 것: '+d.warns.join(' / '), true);
      loadAgentSkills();
    }catch(e){ _xsError('xsErr','설치 실패: '+e); }
    finally{ inp.value=''; }
  });
}
async function loadMcp(){
  const box=document.getElementById('mcpList');
  if(!box) return;
  try{
    const d=await (await fetch('/api/mcp/list')).json();
    box.textContent='';
    if(!(d.servers||[]).length){ box.textContent='등록한 MCP 서버가 없습니다'; return; }
    box.className='';
    d.servers.forEach(x=>box.appendChild(_xsRow(x.name, x.command||x.url, '삭제', async function(el){
      await busy(el, '삭제 중…', async()=>{
        const r=await fetch('/api/mcp/'+encodeURIComponent(el.dataset.name)+'/remove',{method:'POST'});
        if(r.ok) loadMcp();
      });
    })));
  }catch(e){ box.textContent='목록을 불러오지 못했습니다'; }
}
async function addMcp(btn){
  const name=(document.getElementById('mcpName').value||'').trim();
  const spec=(document.getElementById('mcpSpec').value||'').trim();
  _xsError('mcpErr');
  await busy(btn, '등록 중…', async()=>{
    try{
      const r=await fetch('/api/mcp/add',{method:'POST',
        headers:{'Content-Type':'application/json'}, body:JSON.stringify({name,spec})});
      const d=await r.json().catch(()=>({}));
      if(!r.ok){ _xsError('mcpErr', d.detail||('등록 실패 ('+r.status+')')); return; }
      document.getElementById('mcpName').value='';
      document.getElementById('mcpSpec').value='';
      loadMcp();
    }catch(e){ _xsError('mcpErr','등록 실패: '+e); }
  });
}
const BASE_SKILLS={agent:null,catalog:null};
function drawBaseSkills(){
  const bs=el('bsNames');if(!bs||BASE_SKILLS.agent===null&&BASE_SKILLS.catalog===null)return;
  const parts=[];
  for(const name of BASE_SKILLS.agent||[])parts.push(document.createTextNode(name));
  for(const name of BASE_SKILLS.catalog||[]){const b=document.createElement('button');b.type='button';b.className='text-link';b.textContent=name;b.onclick=()=>viewSkill(name,false);parts.push(b);}
  bs.replaceChildren();
  if(!parts.length){bs.textContent='(없음)';return;}
  parts.forEach((p,i)=>{if(i)bs.append(' · ');bs.append(p);});
}
async function loadSkills(){
  const box=el('skList'), pend=el('skPending'); if(!box)return;
  try{
    const d=await (await fetch('/api/skills')).json();
    const s=d.settings||{};
    el('skEnabled').checked=!!s.enabled; el('skAuto').checked=!!s.auto;
    el('skMinTurns').value=s.min_turns||10;
    pend.innerHTML='';
    (d.pending||[]).forEach(x=>pend.appendChild(skillRow(x, true)));
    box.innerHTML='';
    BASE_SKILLS.catalog=(d.skills||[]).filter(x=>x.bundled).map(x=>x.name);drawBaseSkills();
    const mine=(d.skills||[]).filter(x=>!x.bundled);
    if(!mine.length){
      box.className='muted';
      box.textContent='아직 없습니다 · 큰 작업이 끝나면 여기에 쌓입니다.';
      return;
    }
    box.className='';
    mine.forEach(x=>box.appendChild(skillRow(x, false)));
  }catch(e){ box.className='muted'; box.textContent='불러오지 못했습니다: '+e.message; }
}
function skillRow(x, pending){
  const d=document.createElement('div');
  d.style.cssText='border:1px solid var(--'+(pending?'primary':'line')+');border-radius:8px;'
    +'padding:9px 11px;margin-bottom:6px;background:var(--surface)';
  const t=document.createElement('div');
  t.style.cssText='font-size:13px;font-weight:600';
  t.textContent=x.name+' ';
  const b=document.createElement('span');
  b.className='muted'; b.style.cssText='font-weight:400;font-size:12px';
  b.textContent=pending ? '대기' : ('v'+(x.version||1)+' · '+(x.uses||0)+'회 사용');
  t.appendChild(b);
  const w=document.createElement('div');
  w.className='muted'; w.style.cssText='font-size:12px;margin-top:3px';
  w.textContent=x.when_to_use||'';
  d.appendChild(t); d.appendChild(w);
  const row=document.createElement('div');
  row.className='row'; row.style.cssText='gap:6px;margin-top:7px';
  row.appendChild(skBtn('보기', ()=>viewSkill(x.name, pending)));
  if(pending){
    row.appendChild(skBtn('채택', function(){ skillAct(x.name,'adopt',this); }));
    row.appendChild(skBtn('버림', function(){ skillAct(x.name,'drop',this); }));
  }else{
    if(x.bundled){
      const t=document.createElement('span');
      t.className='muted'; t.style.cssText='font-size:12px;padding:0 6px';
      t.textContent='기본 · 삭제 불가';
      row.appendChild(t);
    }else{
      row.appendChild(skBtn('삭제', function(){ skillAct(x.name,'remove',this); }));
    }
    if(!x.bundled){
      const sp=document.createElement('span');
      sp.style.cssText='margin-left:auto;display:flex;gap:6px;align-items:center';
      sp.dataset.share=x.name;
      row.appendChild(sp);
      drawShare(sp, x.name);
    }
  }
  d.appendChild(row);
  return d;
}
function updateLine(d){
  if(!d) return '';
  if(d.note) return d.note;
  if(!d.release) return '개발본';
  if(!d.remote) return '업데이트 확인 실패';
  if(d.update) return '새 버전 '+d.remote;
  return '최신입니다';
}
async function shareKindart(btn){
  try{
    const d=await (await fetch('/api/contrib/share')).json();
    if(!d.ok||!d.url) throw new Error(d.detail||'주소를 만들지 못했습니다');
    await copyMessageText(btn,d.url);
  }catch(e){
    const prev=btn.textContent; btn.textContent='복사 실패'; btn.disabled=true;
    setTimeout(()=>{ btn.textContent=prev; btn.disabled=false; },1500);
  }
}
async function checkUpdateNow(btn){
  const now=el('updNow');
  await busy(btn,'확인 중…',async()=>{
    now.textContent='';
    try{
      const d=await (await fetch('/api/update/check?force=true')).json();
      now.textContent=updateLine(d);
      await loadUpdate();
      await updateBanner();
    }catch(e){ now.textContent='확인하지 못했습니다 · '+e.message; }
  });
}
async function updateBanner(){
  const bar=el('updBar'); if(!bar)return;
  let d=null;
  try{ d=await (await fetch('/api/update/check')).json(); }catch(e){ return; }
  const sb=el('sbVer');
  if(sb) sb.textContent=(d && d.local) || '';
  if(!d || !d.update || SPLIT_WIN){ bar.style.display='none'; document.body.classList.remove('hasupd'); return; }
  bar.className='updbar'; bar.style.display='flex'; bar.innerHTML='';
  document.body.classList.add('hasupd');
  const t=document.createElement('span'); t.style.flex='1';
  t.textContent='새 버전 '+(d.remote||'')+' · 현재 '+(d.local||'');
  bar.appendChild(t);
  const go=document.createElement('button'); go.className='pri'; go.type='button';
  go.textContent='지금 받기';
  go.onclick=function(){ showTab('settings'); };
  bar.appendChild(go);
  const x=document.createElement('button'); x.type='button'; x.textContent='나중에';
  x.onclick=function(){ bar.style.display='none'; document.body.classList.remove('hasupd'); };
  bar.appendChild(x);
}
async function loadUpdate(){
  const go=el('updGo');
  if(!go)return;
  try{
    const d=await (await fetch('/api/update/check')).json();
    const now=el('updNow');
    if(now) now.textContent=updateLine(d);
    const sv=el('sysVer');
    if(sv) sv.textContent=d.local||'(모름)';
    const sb=el('sbVer');
    if(sb) sb.textContent=d.local||'';
    go.hidden=!d.update;
    if(!d.update) return;
    go.disabled=false;
    go.textContent=d.restart?'업데이트 후 다시 시작':'업데이트 받기';
    go.onclick=d.restart?function(){ applyUpdate(this); }:function(){ downloadUpdate(this); };
  }catch(e){ go.hidden=true; }
}
function downloadUpdate(btn){
  const st=el('updSt'); st.className='status'; st.textContent='';
  return busy(btn,'주소 받는 중…',async()=>{
    try{
      const r=await fetch('/api/update/link'); const j=await r.json();
      if(!r.ok)throw new Error(formatErrorMsg(j.detail,'받지 못했습니다'));
      window.open(j.url,'_blank','noopener');
    }catch(e){ st.className='status err'; st.textContent=e.message; }
  });
}
async function applyUpdate(btn){
  const st=el('updSt');
  let failed=false, restarted=false;
  await busy(btn,'받는 중…',async()=>{
    st.className='status'; st.textContent='';
    try{
      const r=await fetch('/api/update/apply',{method:'POST',
        headers:{'Content-Type':'application/json'},body:'{}'});
      const d=await r.json();
      if(!r.ok)throw new Error(formatErrorMsg(d.detail,'바꾸지 못했습니다'));
      st.className='status ok';
      st.textContent=d.note;
      if(d.restarting){
        restarted=true;
        let connected=false;
        for(let i=0;i<120;i++){
          await new Promise(resolve=>setTimeout(resolve,1000));
          try{
            const health=await fetch('/health',{cache:'no-store',signal:AbortSignal.timeout(1500)});
            const info=await health.json();
            if(health.ok && info.app==='kindart' && info.version===d.version){connected=true;break;}
          }catch(_){}
        }
        if(connected){location.reload();return;}
        throw new Error('새 버전에 연결하지 못했습니다. KINDart 실행파일을 다시 여세요. 브라우저는 그대로 두어도 됩니다.');
      }
      btn.disabled=true;
    }catch(e){ st.className='status err'; st.textContent=e.message; failed=!restarted; }
  });
  if(failed){ btn.textContent='업데이트 받기'; btn.onclick=function(){ downloadUpdate(this); }; }
}
async function revealSelf(btn){
  await busy(btn,'여는 중…',async()=>{
    const r=await fetch('/api/update/reveal',{method:'POST',
      headers:{'Content-Type':'application/json'},body:'{}'});
    const d=await r.json();
    if(!r.ok)throw new Error(formatErrorMsg(d.detail,'열지 못했습니다'));
  });
}
let SHARED={};
const CAT_KIND={skill:'스킬', automation:'자동 작업', reference:'기준정보'};
async function takeRefKind(what, btn){
  const st=el(what==='taxonomy'?'taxSt':'krxSt');
  await busy(btn,'받는 중…',async()=>{
    st.className='status'; st.textContent='목록 보는 중…';
    try{
      const c=await (await fetch('/api/contrib/catalog')).json();
      const want=(what==='taxonomy')?'분류표':'정의';
      const hits=(c.items||[]).filter(x=>x.kind==='reference'
        && String(x.name||'').indexOf(want)>=0);
      if(!hits.length){ st.className='status err';
        st.textContent='서버에 올라온 것이 없습니다'; return; }
      let add=0, skip=0;
      for(let i=0;i<hits.length;i++){
        st.textContent='받는 중… '+(i+1)+'/'+hits.length;
        const r=await fetch('/api/contrib/reference/take',{method:'POST',
          headers:{'Content-Type':'application/json'},
          body:JSON.stringify({skill_id:hits[i].skill_id})});
        const d=await r.json();
        if(!r.ok)throw new Error(formatErrorMsg(d.detail,'받지 못했습니다'));
        add+=d.added||0; skip+=d.skipped||0;
      }
      st.className='status ok';
      sayOk(st,'신규 '+add+'건'+(skip?(' · 이미 있어 건너뜀 '+skip+'건'):''));
      loadDatasets(); loadTaxonomyStats(); loadGuideStats();
    }catch(e){ st.className='status err'; st.textContent=e.message; }
  });
}
async function takeRef(sid, btn){
  await busy(btn,'받는 중…',async()=>{
    const r=await fetch('/api/contrib/reference/take',{method:'POST',
      headers:{'Content-Type':'application/json'},body:JSON.stringify({skill_id:sid})});
    const d=await r.json();
    if(!r.ok)throw new Error(formatErrorMsg(d.detail,'받지 못했습니다'));
    alert('받았습니다 · 신규 '+d.added+'건'+(d.skipped?(' · 이미 있어 건너뜀 '+d.skipped+'건'):''));
    loadCatalog(); loadDatasets(); loadTaxonomyStats();
  });
}
function filterAutomationCatalog(){
  const q=el('auCatalogSearch').value.trim().toLocaleLowerCase();
  const rows=[...el('auCatalog').querySelectorAll('.catalog-row')];
  rows.forEach(row=>row.hidden=!row.dataset.search.includes(q));
  const empty=el('auCatalog').querySelector('[data-catalog-empty]');
  if(empty)empty.hidden=rows.some(row=>!row.hidden);
}
async function loadCatalog(btn,target='skCat'){
  const box=el(target);if(!box)return;const inAutos=target==='auCatalog';
  box.setAttribute('aria-busy','true');
  const run=async()=>{
    try{
      const r=await fetch('/api/contrib/catalog');
      const d=await r.json();
      if(!r.ok)throw new Error(formatErrorMsg(d.detail,'목록 실패'));
      box.innerHTML=''; box.className='';
      const items=(d.items||[]).filter(x=>!inAutos||x.kind!=='reference');
      if(!items.length){automationEmpty(box,'카탈로그에 등록된 스킬이 없습니다.');return;}
      items.forEach(x=>{
        const row=document.createElement('div');
        row.className='catalog-row';row.dataset.search=((x.name||'')+' '+(x.when_to_use||'')).toLocaleLowerCase();
        const nm=document.createElement('div');nm.className='catalog-title';
        const title=document.createElement('strong');title.textContent=x.name||'';nm.appendChild(title);
        if(x.when_to_use){const p=document.createElement('p');p.textContent=x.when_to_use;nm.appendChild(p);}
        row.appendChild(nm);
        const tag=document.createElement('span');tag.className='catalog-meta';
        tag.textContent=(CAT_KIND[x.kind]||CAT_KIND.skill)+' · v'+(x.version||1);row.appendChild(tag);
        const act=document.createElement('span');
        act.className='catalog-actions';
        act.appendChild(skBtn('보기', function(){ peekSkill(x, this); }));
        if(x.mine){
          const b=document.createElement('span');b.className='catalog-meta';b.textContent=x.kind==='reference'?'받은 기준정보':(x.installed_names||[]).length&&(x.hidden_names||[]).length===(x.installed_names||[]).length?'후보에서 숨김':'받은 스킬';act.appendChild(b);
          if(inAutos){
            const names=x.installed_names||[x.name];
            const draft=(automationData?.drafts||[]).find(d=>names.includes(d.source));
            const item=(automationData?.items||[]).find(d=>names.includes(d.source)||names.includes(d.name));
            const local=[...(automationData?.adopted||[]),...(automationData?.candidates||[])].find(d=>names.includes(d.skill));
            if(draft)act.appendChild(skBtn('계속 설정',()=>openAutomationDraft(draft.id)));
            else if(item)act.appendChild(skBtn('등록된 작업 보기',()=>showAutoView('registered')));
            else if(local)act.appendChild(skBtn('설정할 스킬 보기',()=>{const row=[...el('auLocalCandidates').children].find(e=>e.dataset.autoName===local.skill);row?.scrollIntoView({block:'center'});}));
            else if(!(x.hidden_names||[]).length)act.appendChild(skBtn('스킬 관리',()=>showTab('settings')));
          }
          for(const name of x.hidden_names||[])act.appendChild(skBtn('후보로 복원',function(){restoreAutoCandidate(name,this);}));
          act.appendChild(skBtn(x.installed_version&&Number(x.version)>x.installed_version?'새 버전 받기':'다시 받기',function(){(x.kind==='reference'?takeRef:adoptSkill)(x.skill_id,this);}));
        }else{
          act.appendChild(skBtn('받기',function(){(x.kind==='reference'?takeRef:adoptSkill)(x.skill_id,this);}));
        }
        row.appendChild(act);
        box.appendChild(row);
      });
      if(inAutos){const empty=document.createElement('p');empty.dataset.catalogEmpty='';empty.className='empty-note';empty.textContent='검색 조건에 맞는 스킬이 없습니다.';box.appendChild(empty);filterAutomationCatalog();}
    }catch(e){automationEmpty(box,'카탈로그를 불러오지 못했습니다: '+e.message,'다시 시도',()=>loadCatalog(null,target));}
    finally{box.setAttribute('aria-busy','false');}
  };
  return btn ? busy(btn,'받는 중…',run) : run();
}
async function peekSkill(x, btn){
  await busy(btn,'여는 중…',async()=>{
    const r=await fetch('/api/contrib/peek?skill_id='+encodeURIComponent(x.skill_id));
    const d=await r.json();
    if(!r.ok)throw new Error(formatErrorMsg(d.detail,'열지 못했습니다'));
    const back=document.createElement('dialog');back.className='catalog-preview';back.setAttribute('aria-label',d.name||x.name||'스킬 보기');
    const box=document.createElement('div');
    box.style.cssText='background:var(--card);border-radius:12px;max-width:720px;width:100%;'
      +'max-height:88vh;overflow:auto';
    const hd=document.createElement('div');
    hd.style.cssText='padding:13px 17px;background:var(--primary);color:#fff;font-weight:700;'
      +'font-size:15px;border-radius:12px 12px 0 0';
    hd.textContent=d.name||x.name||'';
    const bd=document.createElement('div'); bd.style.padding='17px';
    const meta=document.createElement('div');
    meta.className='muted'; meta.style.cssText='font-size:12px;margin-bottom:10px';
    meta.textContent='v'+(d.version||1)+' · 받음 '+(d.downloads||0)+'회 · 실행 '
      +(x.runs||0)+'회 · 갱신 '+String(d.updated||'').slice(0,10);
    bd.appendChild(meta);
    if(d.when_to_use){
      const w=document.createElement('div');
      w.style.cssText='font-size:13px;margin-bottom:10px';
      w.textContent=d.when_to_use;
      bd.appendChild(w);
    }
    if((d.files||[]).length){
      const fl=document.createElement('div');
      fl.style.cssText='font-size:12.5px;margin-bottom:10px;padding:8px 11px;'
        +'border:1px solid var(--line);border-radius:8px';
      fl.textContent='포함된 파일 '+d.files.length+'개 · '
        +d.files.map(f=>f.name).join(' · ');
      bd.appendChild(fl);
    }
    const body=document.createElement('div');
    body.className='fmodal-body';
    body.style.cssText='padding:0;max-height:46vh;overflow:auto';
    body.innerHTML=renderMarkdown(d.body||'');
    bd.appendChild(body);
    const ft=document.createElement('div');
    ft.className='row'; ft.style.cssText='gap:8px;justify-content:flex-end;margin-top:14px';
    const close=()=>back.close();back.addEventListener('close',()=>{back.remove();if(btn?.isConnected)btn.focus();});back.addEventListener('keydown',e=>{if(e.key==='Escape')e.stopPropagation();});
    const bc=document.createElement('button'); bc.type='button'; bc.textContent='닫기';
    bc.onclick=close; ft.appendChild(bc);
    {
      const ba=document.createElement('button');
      ba.type='button'; ba.className='pri'; ba.textContent=x.mine?'다시 받기':'받기';
      ba.onclick=function(){ adoptSkill(x.skill_id,this).then(ok=>{if(ok)close();}); };
      ft.appendChild(ba);
    }
    bd.appendChild(ft);
    box.appendChild(hd); box.appendChild(bd); back.appendChild(box);
    back.onclick=(e)=>{ if(e.target===back) close(); };
    document.body.appendChild(back);back.showModal();
  });
}
async function adoptSkill(sid, btn){
  let adopted=false;await busy(btn,'받는 중…',async()=>{
    const r=await fetch('/api/contrib/adopt',{method:'POST',
      headers:{'Content-Type':'application/json'},body:JSON.stringify({skill_id:sid})});
    const d=await r.json();
    if(!r.ok)throw new Error(formatErrorMsg(d.detail,'받지 못했습니다'));
    adopted=true;await loadSkills();await loadAutos();await loadCatalog();
  });
  return adopted;
}
function drawShare(box, name){
  box.innerHTML='';
  if(SHARED[name]){
    const b=document.createElement('span');
    b.className='badge'; b.style.cssText='font-size:12px;padding:1px 9px';
    b.textContent=SHARED[name].status==='대기'?'검토 중':'shared';
    box.appendChild(b);
    box.appendChild(skBtn('내리기', function(){ shareDown(name,this); }));
  }else{
    box.appendChild(skBtn('서버에 공유', function(){ shareUp(name,this); }));
  }
}
function redrawShares(){
  document.querySelectorAll('[data-share]').forEach(e=>drawShare(e, e.dataset.share));
}
async function loadShared(){
  try{
    const d=await (await fetch('/api/contrib/state')).json();
    SHARED=d.shared||{}; redrawShares();
  }catch(e){}
}
async function shareUp(name, btn){
  let got=null;
  await busy(btn,'검사 중…',async()=>{
    const r=await fetch('/api/contrib/scan?name='+encodeURIComponent(name));
    const d=await r.json();
    if(!r.ok)throw new Error(formatErrorMsg(d.detail,'검사 실패'));
    got=d;
  });
  if(!got)return;
  if((got.warn||[]).length || (got.files||[]).length){ shareWarn(name, got, btn); return; }
  await sharePut(name,'mask',btn,[]);
}
async function sharePut(name, mode, btn, files, inputNotes){
  let success=false;
  await busy(btn,'올리는 중…',async()=>{
    const r=await fetch('/api/contrib/upload',{method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({name, mode, files: files||[], input_notes:inputNotes||''})});
    const d=await r.json();
    if(!r.ok)throw new Error(formatErrorMsg(d.detail,'올리지 못했습니다'));
    if(d.note) alert(d.note);
    SHARED[name]={id:d.id,status:d.status}; redrawShares(); success=true;
  });
  return success;
}
async function shareDown(name, btn){
  await busy(btn,'내리는 중…',async()=>{
    const r=await fetch('/api/contrib/down',{method:'POST',
      headers:{'Content-Type':'application/json'},body:JSON.stringify({name})});
    const d=await r.json();
    if(!r.ok)throw new Error(formatErrorMsg(d.detail,'내리지 못했습니다'));
    delete SHARED[name]; redrawShares();
  });
}
function shareWarn(name, d, trigger){
  const previous=trigger||document.activeElement;
  const back=document.createElement('dialog');
  back.style.cssText='border:0;padding:0;border-radius:12px;width:min(660px,calc(100vw - 32px));max-height:88vh;background:var(--card);color:var(--text)';
  back.setAttribute('aria-label','카탈로그 공유 검토');
  const box=document.createElement('div');
  box.style.cssText='background:var(--card);border-radius:12px;max-width:660px;width:100%;'
    +'max-height:88vh;overflow:auto';
  const hd=document.createElement('div');
  hd.style.cssText='padding:13px 17px;background:var(--primary);color:#fff;font-weight:700;'
    +'font-size:15px;border-radius:12px 12px 0 0';
  hd.textContent='서버에 공유 · '+name;
  const bd=document.createElement('div'); bd.style.padding='17px';
  const warn=d.warn||[];
  const picks=[];
  if((d.files||[]).length){
    const fl=document.createElement('div');
    fl.style.cssText='border:1px solid var(--line);border-radius:10px;padding:10px 13px;'
      +'margin-bottom:12px';
    const ft2=document.createElement('div');
    ft2.style.cssText='font-size:13px;font-weight:600;margin-bottom:6px';
    ft2.textContent='같이 올릴 파일';
    fl.appendChild(ft2);
    d.files.forEach(f=>{
      const l=document.createElement('label');
      l.style.cssText='display:flex;gap:8px;align-items:center;font-size:12.5px;padding:3px 0';
      const c=document.createElement('input');
      c.type='checkbox'; c.checked=!!f.pick; c.dataset.n=f.name;
      c.style.cssText='width:15px;height:15px;accent-color:var(--primary)';
      picks.push(c);
      const t=document.createElement('span'); t.textContent=f.name;
      const z=document.createElement('span');
      z.className='muted'; z.style.cssText='margin-left:auto;font-size:12px';
      z.textContent=(f.size||0).toLocaleString()+'자';
      l.appendChild(c); l.appendChild(t); l.appendChild(z);
      fl.appendChild(l);
    });
    bd.appendChild(fl);
  }
  if(warn.length){
    const w=document.createElement('div');
    w.style.cssText='border:2px solid var(--urgent);background:var(--urgent-bg);'
      +'border-radius:10px;padding:10px 14px;margin-bottom:12px;font-weight:700;'
      +'font-size:13.5px;color:var(--urgent)';
    w.textContent='회사 정보 '+warn.length+'곳';
    bd.appendChild(w);
    bd.appendChild(tableHtmlNode(
      ['종류','내용','줄','그 줄'],
      warn.map(h=>[h.kind, h.text, String(h.line), h.context])));
  }
  const chosen=()=>picks.filter(c=>c.checked).map(c=>c.dataset.n);
  const lab=document.createElement('div');
  lab.className='muted'; lab.style.cssText='font-size:12px;margin:14px 0 4px';
  lab.textContent='가리고 올릴 때';
  bd.appendChild(lab);
  const pre=document.createElement('pre');
  pre.style.cssText='background:var(--surface);border:1px solid var(--line);'
    +'border-radius:8px;padding:10px 12px;font-size:12px;max-height:180px;overflow:auto;'
    +'white-space:pre-wrap;word-break:break-all;margin:0';
  pre.textContent=d.preview||'';
  bd.appendChild(pre);
  const ft=document.createElement('div');
  ft.className='row'; ft.style.cssText='gap:8px;justify-content:flex-end;margin-top:16px';
  const close=()=>{ back.close(); back.remove(); previous?.focus(); };
  back.addEventListener('cancel',e=>{e.preventDefault();close();});
  back.addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();close();}});
  const bc=document.createElement('button'); bc.type='button'; bc.textContent='취소';
  bc.onclick=close;
  const braw=document.createElement('button'); braw.type='button';
  braw.textContent='그대로 올리기';
  braw.style.cssText='color:var(--urgent);border-color:var(--urgent)';
  braw.onclick=function(){ sharePut(name,'raw',this,chosen(),inputNotes.value).then(ok=>{if(ok)close();}); };
  const bm=document.createElement('button'); bm.type='button'; bm.className='pri';
  bm.textContent='가리고 올리기';
  bm.onclick=function(){ sharePut(name,'mask',this,chosen(),inputNotes.value).then(ok=>{if(ok)close();}); };
  const review=document.createElement('div'); review.setAttribute('role','status');
  review.style.cssText='margin-top:16px;font-size:13px;white-space:pre-wrap';
  const inputLabel=document.createElement('label');
  inputLabel.style.cssText='display:flex;flex-direction:column;gap:8px;margin-top:12px';
  inputLabel.appendChild(document.createTextNode('입력 파일 준비 방법'));
  const inputNotes=document.createElement('textarea'); inputNotes.rows=3;
  inputNotes.placeholder='자동 생성되는 파일인지, 별도 준비가 필요하면 어떤 파일인지 안내';
  inputNotes.maxLength=2000; inputLabel.appendChild(inputNotes); inputLabel.hidden=true;
  bd.appendChild(review); bd.appendChild(inputLabel);
  let checkId=0;
  const validate=async()=>{
    const request=++checkId; bm.disabled=true; braw.disabled=true;
    review.textContent='공유할 코드 검사 중…';
    try{
      const reports=await Promise.all(['mask','raw'].map(async mode=>{
        const r=await fetch('/api/contrib/check',{method:'POST',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({name,mode,files:chosen()})}); const result=await r.json();
        if(!r.ok)throw new Error(formatErrorMsg(result.detail,'검사 실패'));
        return result;
      }));
      if(request!==checkId)return;
      const inputs=reports[1].inputs||[]; inputLabel.hidden=!inputs.length; inputLabel.style.display=inputs.length?'flex':'none';
      const ready=!inputs.length||inputNotes.value.trim();
      bm.disabled=!reports[0].ok||!ready; braw.disabled=!reports[1].ok||!ready;
      review.textContent=[...new Set(reports.flatMap(r=>r.errors||[])),
        ...(inputs.length?['파일 경로 설정: '+inputs.join(' · ')]:[]), reports[1].note].join('\n');
    }catch(e){if(request===checkId)review.textContent=e.message;}
  };
  picks.forEach(c=>c.addEventListener('change',validate));
  inputNotes.addEventListener('change',validate);
  inputNotes.addEventListener('input',()=>{bm.disabled=true;braw.disabled=true;});
  const verify=document.createElement('button'); verify.type='button'; verify.textContent='다시 검사';
  verify.onclick=validate; ft.appendChild(verify);
  ft.appendChild(bc); ft.appendChild(braw); ft.appendChild(bm);
  bd.appendChild(ft);
  box.appendChild(hd); box.appendChild(bd); back.appendChild(box);
  back.onclick=(e)=>{ if(e.target===back) close(); };
  document.body.appendChild(back); back.showModal(); bc.focus(); validate();
}
function tableHtmlNode(head, rows){
  const t=document.createElement('table');
  t.style.cssText='width:100%;border-collapse:collapse;font-size:12.5px;margin-top:6px';
  const hr=document.createElement('tr');
  head.forEach(h=>{ const th=document.createElement('th');
    th.textContent=h; th.style.cssText='text-align:left;padding:5px 8px;'
      +'border-bottom:1px solid var(--line);color:var(--muted);font-size:12px';
    hr.appendChild(th); });
  t.appendChild(hr);
  rows.forEach(r=>{ const tr=document.createElement('tr');
    r.forEach((v,i)=>{ const td=document.createElement('td');
      td.textContent=v;
      td.style.cssText='padding:5px 8px;border-bottom:1px solid var(--line);'
        +'vertical-align:top'+(i===3?';color:var(--muted);font-size:12px':'');
      tr.appendChild(td); });
    t.appendChild(tr); });
  return t;
}
function skBtn(label, fn){
  const b=document.createElement('button');
  b.type='button'; b.textContent=label; b.style.cssText='padding:3px 10px;font-size:12px';
  b.onclick=fn; return b;
}
async function skillAct(name, act, btn){
  const st=el('skSt'); st.className='status';
  return busy(btn,'처리 중…',async()=>{
  try{
    const r=await fetch('/api/skills/'+encodeURIComponent(name)+'/'+act,{method:'POST'});
    if(!r.ok)throw new Error((await r.json()).detail||r.status);
    sayOk(st,''+name); loadSkills();
  }catch(e){ st.className='status err'; st.textContent=e.message; }
  });
}
async function viewSkill(name, pending){
  try{
    const d=await (await fetch('/api/skills/'+encodeURIComponent(name)
      +'?pending='+(pending?'true':'false'))).json();
    el('fmTitle').textContent=d.name||name;
    el('fmMeta').textContent=(pending?'대기':'v'+(d.version||1))
      +(d.why?(' · '+d.why):'');
    el('fmBody').innerHTML=renderMarkdown(d.body||'');
    el('fmCopyBtn').style.display='none'; el('fmDlBtn').style.display='none';
    el('fileModal').style.display='flex';
  }catch(e){ el('skSt').className='status err'; el('skSt').textContent=e.message; }
}
async function saveSkillSettings(box){
  const st=el('skSt'); st.className='status';
  return busy(box,'저장 중…',async()=>{
  try{
    await fetch('/api/skills/settings',{method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({enabled:el('skEnabled').checked, auto:el('skAuto').checked,
                           min_turns:Number(el('skMinTurns').value)||10})});
    sayOk(st,'저장됨');
  }catch(e){ st.className='status err'; st.textContent=e.message; }
  });
}

async function loadMemory(){
  const t=el('stMemory'); if(!t)return;
  try{
    const d=await (await fetch('/api/settings/memory')).json();
    t.value=d.text||''; t.dataset.saved=t.value;
    el('memSt').className='muted';
    el('memSt').textContent=d.text?(d.text.length+'자 저장됨'):(d.empty_reason||'아직 비어 있습니다');
    const bi=el('memBuiltin'); if(bi) bi.textContent=d.builtin||'(기본 지침을 읽지 못했습니다)';
  }catch(e){}
}

async function saveMemory(btn){
  return busy(btn,'저장 중…',async()=>{
    const st=el('memSt');
    try{
      const r=await fetch('/api/settings/memory',{method:'POST',
        headers:{'Content-Type':'application/json'},
        body:JSON.stringify({text:el('stMemory').value,previous:el('stMemory').dataset.saved,reason:el('memReason').value})});
      const d=await r.json();
      if(!r.ok)throw new Error(formatErrorMsg(d.detail, r.status));
      st.className='status'; el('stMemory').dataset.saved=el('stMemory').value; el('memReason').value=''; sayOk(st,'저장됨 · 다음 요청부터 반영됩니다');
    }catch(e){ st.className='status err'; st.textContent=e.message; }
  });
}

const SET_FIELDS=['stRunner','stEngine','stModel','stModelCustom','stExtractionModel','stWs','stAuth','stDomain',
  'stName','stCorp','stPeriod','stMarket','stListing','stFYE',
  'stKeyA','stKeyG','stKeyO','stKeyS','stGcid','stGcs','stJev','stKeyJev','stKeyTypesafe','stKeyLaw'];
let SET_BASE=null;

function setSnapshot(){
  const o={};
  SET_FIELDS.forEach(id=>{ const n=el(id); if(n) o[id]=n.value; });
  return JSON.stringify(o);
}
function markSettingsClean(){ SET_BASE=setSnapshot(); setDirtyUI(false); }
function setDirtyUI(dirty){
  const b=el('setSaveBtn'); if(b) b.disabled=!dirty;
}
function checkSettingsDirty(){
  if(SET_BASE===null)return;
  setDirtyUI(setSnapshot()!==SET_BASE);
}
function bindSettingsDirty(){
  SET_FIELDS.forEach(id=>{
    const n=el(id); if(!n||n.dataset.dirtyBound)return;
    n.dataset.dirtyBound='1';
    n.addEventListener('input', checkSettingsDirty);
    n.addEventListener('change', checkSettingsDirty);
  });
}

async function saveSettings(btn){
  return busy(btn,'저장 중…',async()=>{
    const st=el('stSt');st.className='status';st.textContent='저장 중…';
    const body={runner:el('stRunner').value,engine:el('stEngine').value,model:currentModel(),workspace:el('stWs').value.trim(),
      extraction_model:el('stExtractionModel').value.trim(),
      jev_enabled:el('stJev').value==='on',
      auth:el('stAuth').value,allowed_domain:el('stDomain').value.trim(),
      company:{name:el('stName').value.trim(),corp_code:el('stCorp').value.trim(),
        period_current:el('stPeriod').value.trim(),market:el('stMarket').value,
        is_listed:!!el('stMarket').value,listing_date:el('stListing').value.trim(),
        fiscal_year_end_month:Number(el('stFYE').value)},
      secrets:{anthropic_api_key:el('stKeyA').value.trim(),gemini_api_key:el('stKeyG').value.trim(),
        openai_api_key:el('stKeyO').value.trim(),solar_api_key:el('stKeyS').value.trim(),
        vercel_api_key:el('stKeyJev').value.trim(),
        typesafe_api_key:el('stKeyTypesafe').value.trim(),
        law_oc:el('stKeyLaw').value.trim(),
        google_client_id:el('stGcid').value.trim(),google_client_secret:el('stGcs').value.trim()}};
    try{
      const r=await fetch('/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
      if(!r.ok)throw new Error((await r.json()).detail||r.status);
      el('stKeyA').value='';el('stKeyG').value='';el('stKeyJev').value='';el('stKeyTypesafe').value='';el('stKeyLaw').value='';
      el('stGcid').value='';el('stGcs').value='';
      sayOk(st,'저장됨');await loadSettings();loadStatus();if(typeof refreshPickNotes==='function')refreshPickNotes();
    }catch(e){st.className='status err';st.textContent=e.message;}
  });
}


function autoDraft(draft){
  const card=document.createElement('section');card.className='card automation-editor';
  const node=(tag,text,cls)=>{const e=document.createElement(tag);if(text)e.textContent=text;if(cls)e.className=cls;return e;};
  const back=automationTrialNote&&automationTrialNote.id===draft.id?automationTrialNote:null;automationTrialNote=null;
  const busyState=['testing','analyzing'].includes(draft.state);
  let editing=!!draft.editing||!!back?.edit;
  const status=node('span','','muted');status.setAttribute('role','status');
  const close=node('button','닫기');close.type='button';
  const head=node('div',null,'automation-editor-head');const title=node('h3',draft.editing?'자동 작업 설정 수정':'자동 작업 등록');title.tabIndex=-1;head.append(title,close);card.append(head,status);
  const saved=k=>draft.form?.fields?.[k]||null, conf=k=>draft.config?.params?.find(x=>x.key===k)||null;
  const modeOf=p=>p.secret?'fixed':(saved(p.key)?.mode||conf(p.key)?.mode||p.mode||'original');
  const valueOf=p=>saved(p.key)?.value??conf(p.key)?.default??p.suggested??p.default??'';
  const outputRules=draft.form?.output_rules||draft.config?.output_rules||draft.output_rules||{};
  const filesNow=draft.form?(draft.form.output_mode==='log'?[]:draft.form.expected||[])
    :draft.config?(draft.config.output_mode==='log'?[]:draft.config.expected||[])
    :(draft.expected?.length?draft.expected:draft.output_candidates||[]);
  const nameValue=draft.form?.name||draft.config?.name||draft.name;
  const name=node('input');name.type='text';name.value=nameValue;name.disabled=!!draft.editing;name.setAttribute('aria-label','작업 이름');
  const table=node('div',null,'automation-table');card.appendChild(table);
  const headRow=node('div',null,'automation-row automation-row-head');headRow.append(node('span','항목'),node('span','기본값'),node('span','실행할 때 변경'));
  const fields=new Map();let files=null;
  function draw(){
    table.replaceChildren(headRow);fields.clear();
    const nameRow=node('div',null,'automation-row');nameRow.append(node('span','작업 이름'),editing?name:node('span',name.value),node('span'));table.appendChild(nameRow);
    for(const p of draft.params){
      const row=node('div',null,'automation-row');const label=p.label||p.key;
      if(p.secret){row.append(node('span',label),node('span','환경설정의 인증 정보 사용','muted'),node('span'));table.appendChild(row);continue;}
      const value=String(valueOf(p)), mode=modeOf(p);
      if(!editing){
        const mark=node('span');if(mode==='exposed'){mark.innerHTML=icon('check','ok-mark');mark.setAttribute('aria-label','실행할 때 변경');}
        row.append(node('span',label),node('span',autoConditionValue(value,p)),mark);table.appendChild(row);
        fields.set(p.key,{read:()=>({mode,value})});continue;
      }
      const input=automationParamInput(p,value);
      const cell=node('div');cell.appendChild(input);
      if(p.note||p.empty_label)cell.appendChild(node('p',[p.note,p.empty_label?'미지정: '+p.empty_label:''].filter(Boolean).join(' '),'automation-field-note'));
      const exposed=node('input');exposed.type='checkbox';exposed.checked=mode==='exposed';exposed.setAttribute('aria-label',label+' 실행할 때 변경');
      row.append(node('span',label),cell,exposed);table.appendChild(row);
      fields.set(p.key,{read:()=>({mode:exposed.checked?'exposed':(String(input.value)===String(p.default??'')?'original':'fixed'),value:input.value})});
    }
    const outRow=node('div',null,'automation-row');
    if(editing){
      files=node('input');files.type='text';files.value=filesNow.join(', ');files.placeholder='실행 로그';files.setAttribute('aria-label','결과 파일');
      outRow.append(node('span','결과 파일'),files,node('span'));
    }else{files=null;outRow.append(node('span','결과 파일'),node('span',filesNow.length?filesNow.join(', '):'실행 로그'),node('span'));}
    table.appendChild(outRow);
  }
  const collect=()=>{
    const paths=files?[...new Set(files.value.split(/[,\n]/).map(x=>x.trim()).filter(Boolean))]:filesNow;
    return {name:name.value,fields:Object.fromEntries([...fields].map(([k,v])=>[k,v.read()])),output_mode:paths.length?'files':'log',expected:paths,
      output_rules:Object.fromEntries(paths.map(path=>[path,{...outputRules[path],allow_empty:outputRules[path]?.allow_empty??true}]))};
  };
  const actions=node('div',null,'row automation-actions');card.appendChild(actions);
  const asIs=node('button','그대로 등록');asIs.type='button';asIs.className='pri';
  const edit=node('button','설정 수정');edit.type='button';
  const apply=node('button',draft.editing?'변경 사항 적용':'시험 후 등록');apply.type='button';apply.className='pri';
  const cancel=node('button','취소');cancel.type='button';
  const note=node('p',back?.text,'status err automation-trial-note');note.setAttribute('role','alert');note.hidden=!back?.text;
  const host=node('div');host.dataset.askhost='1';
  const result=node('div',null,'automation-trial-result');result.setAttribute('role','status');
  card.append(note,host,result);
  const fail=text=>{note.textContent=text;note.hidden=!text;};
  function buttons(){
    actions.replaceChildren(...(editing?[apply,cancel]:[asIs,edit]));
    [asIs,edit,apply].forEach(b=>b.disabled=busyState);
  }
  function drawConditions(box,data){box.replaceChildren();for(const group of [...new Set(data.rows.map(x=>x.stage))]){box.appendChild(node('h4',group));const dl=node('dl');for(const row of data.rows.filter(x=>x.stage===group)){dl.append(node('dt',row.label),node('dd',row.value));}box.appendChild(dl);}}
  if(busyState)result.textContent='실행 중입니다. 완료 후 새로고침하면 결과를 확인할 수 있습니다.';
  else if(draft.result){
    result.appendChild(node('h4',draft.state==='passed'?'실행·파일 검사 통과':'시험 결과 확인 필요'));
    if(draft.result.stderr||draft.result.missing?.length)result.appendChild(node('p',(draft.result.stderr||'')+' '+(draft.result.missing||[]).join(', ')));
    if(draft.result.conditions){const resolved=node('div',null,'automation-condition-preview');drawConditions(resolved,draft.result.conditions);result.appendChild(resolved);}
    for(const f of draft.result.artifacts||[]){
      const row=node('div',null,'row'),ext='.'+f.path.split('.').pop().toLowerCase();
      row.appendChild(node('span',f.path+' · '+formatBytes(f.size)));
      const url='/api/automations/drafts/'+draft.id+'/files/'+f.path.split('/').map(encodeURIComponent).join('/');
      const view=node('button',['.csv','.md','.txt','.json','.py'].includes(ext)?'미리보기':'파일 받기');view.type='button';view.setAttribute('aria-label',f.path+' '+view.textContent);
      view.onclick=()=>['.csv','.md','.txt','.json','.py'].includes(ext)?openFileModal(null,f.path,f.path,ext,f.size,url):window.open(url+'?download=true','_blank');
      row.appendChild(view);result.appendChild(row);
    }
    if(draft.result.stdout||draft.result.stderr){const logs=node('details');logs.append(node('summary','실행 로그'),node('pre',(draft.result.stdout||'')+'\n'+(draft.result.stderr||'')));result.appendChild(logs);}
  }
  const enroll=btn=>busy(btn,'시험 실행 중…',async()=>{
    fail('');
    const locked=[];
    try{
      const invalid=[...table.querySelectorAll('input,select,textarea')].find(x=>!x.checkValidity());
      if(invalid){invalid.reportValidity();return;}
      const payload=collect();
      table.querySelectorAll('input,select,textarea').forEach(x=>{locked.push([x,x.disabled]);x.disabled=true;});
      const r=await fetch('/api/automations/drafts/'+draft.id+'/trial',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
      const d=await safeJson(r);if(!r.ok)throw new Error(d.detail||('HTTP '+r.status));
      let why='',passed=false;
      try{const done=await askWatch(host,d.ask,'자동 작업 시험 실행');passed=done?.draft?.state==='passed';}catch(e){why=e.message;}
      if(passed){
        const reg=await fetch('/api/automations/drafts/'+draft.id+'/register',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({schedule:''})});
        const out=await safeJson(reg);
        if(reg.ok){automationDraftId=null;automationView='registered';await loadAutos();if(out.name)openAutomationHistory(out.name);return;}
        why=out.detail||('HTTP '+reg.status);
      }
      automationTrialNote={id:draft.id,text:why,edit:editing};
      await loadAutos();
    }catch(e){fail(e.message);}
    finally{locked.forEach(([x,disabled])=>x.disabled=disabled);}
  });
  asIs.onclick=()=>enroll(asIs);apply.onclick=()=>enroll(apply);
  edit.onclick=()=>{editing=true;draw();buttons();extra.hidden=false;};
  cancel.onclick=async()=>{
    if(draft.editing){automationView='registered';automationDraftId=null;await loadAutos();return;}
    editing=false;name.value=nameValue;fail('');draw();buttons();extra.hidden=true;
  };
  const extra=node('div');extra.hidden=!editing;card.appendChild(extra);
  if(draft.analysis_error||draft.params.some(p=>!p.secret&&!p.empty_label)){
    const analysisBox=node('div',null,'automation-scope');
    analysisBox.appendChild(node('p',draft.analysis_error||'코드·스킬 지침에서 입력 생략 동작과 처리 범위 분석'));
    const analyze=node('button','코드·지침 분석');analyze.type='button';analyze.disabled=busyState;analysisBox.appendChild(analyze);extra.appendChild(analysisBox);
    analyze.onclick=()=>busy(analyze,'분석 중…',async()=>{let why='';try{await askRun(askHost(analyze),'/api/automations/drafts/'+draft.id+'/analyze',{method:'POST'},'코드·지침 분석');}catch(e){why=e.message;}automationTrialNote={id:draft.id,text:why,edit:true};await loadAutos();});
  }
  const code=node('details');code.appendChild(node('summary','실행 코드와 원본 정보'));
  const codeBody=node('div');code.appendChild(codeBody);card.appendChild(code);
  if(draft.contract?.scope?.label){
    const scope=node('section',null,'automation-scope');
    scope.append(node('h4',draft.contract.scope.label),node('p',draft.contract.scope.note));
    const list=node('details');list.appendChild(node('summary','지원 서식 '+(draft.contract.scope.choices||[]).length+'개'));
    const ul=node('ul');for(const item of draft.contract.scope.choices||[])ul.appendChild(node('li',item));list.appendChild(ul);scope.appendChild(list);code.appendChild(scope);
  }
  let codeLoaded=false,codeLoading=false;
  const loadCode=async()=>{
    if(codeLoaded||codeLoading)return;
    codeLoading=true;codeBody.replaceChildren(node('p','코드 불러오는 중…','muted'));
    try{
      const response=await fetch('/api/automations/drafts/'+encodeURIComponent(draft.id)+'/code');
      const data=await response.json();if(!response.ok)throw new Error(data.detail||'코드를 불러오지 못했습니다.');
      codeBody.replaceChildren();
      for(const [path,text] of Object.entries(data.files)){
        const file=node('details');file.open=data.pipeline.includes(path);
        file.appendChild(node('summary',path+(data.pipeline.includes(path)?' · 실행 파일':'')));
        const pre=node('pre');pre.tabIndex=0;pre.setAttribute('aria-label',path+' 코드');pre.appendChild(node('code',text));
        file.appendChild(pre);codeBody.appendChild(file);
      }
      codeLoaded=true;
    }catch(e){
      const retry=node('button','다시 시도');retry.type='button';retry.onclick=loadCode;
      codeBody.replaceChildren(node('p',e.message,'status err'),retry);
    }finally{codeLoading=false;}
  };
  code.addEventListener('toggle',()=>{if(code.open)loadCode();});
  close.onclick=async()=>{automationView=draft.editing?'registered':'drafts';automationDraftId=null;await loadAutos();};
  const discard=node('button','초안 폐기');discard.type='button';discard.disabled=busyState;
  discard.onclick=async()=>{if(!window.confirm('이 등록 초안을 폐기할까요? 기존 스킬과 자동 작업은 유지됩니다.'))return;try{const r=await fetch('/api/automations/drafts/'+draft.id,{method:'DELETE'});if(!r.ok)throw new Error((await safeJson(r)).detail);automationView='drafts';automationDraftId=null;await loadAutos();}catch(e){fail(e.message);}};
  card.appendChild(discard);
  autoSaveCurrent=null;draw();buttons();return card;
}

function automationParamInput(p,value){
  const label=p.label||p.key;
  const relative=/^-(\d{1,3})([dwmy])$/i.exec(String(value));
  const words={today:'실행 당일',yesterday:'실행 전날',month_start:'이번 달 첫날',month_end:'이번 달 말일',year_start:'올해 첫날',year_end:'올해 마지막 날',quarter_start:'이번 분기 첫날'};
  const dateLike=!p.choices&&!p.nargs&&(relative||words[value]||/날짜|시작일|종료일|yyyymmdd|(?:^|_)(?:date|bgn|end_date|start_date)(?:_|$)/i.test(label+' '+p.key));
  if(dateLike){
    const wrap=document.createElement('fieldset');wrap.className='automation-date';wrap.setAttribute('aria-label',label);
    const kind=document.createElement('select');kind.setAttribute('aria-label',label+' 날짜 기준');
    for(const [v,t] of [['direct','특정 날짜·직접 입력'],...Object.entries(words),['relative','실행일 기준 이전']]){const o=document.createElement('option');o.value=v;o.textContent=t;kind.appendChild(o);}
    const offset=document.createElement('input');offset.type='number';offset.min='0';offset.max='999';offset.value=relative?.[1]||'7';offset.setAttribute('aria-label',label+' 이전 기간');
    const unit=document.createElement('select');unit.setAttribute('aria-label',label+' 기간 단위');
    for(const [v,t] of [['d','일 전'],['w','주 전'],['m','개월 전'],['y','년 전']]){const o=document.createElement('option');o.value=v;o.textContent=t;unit.appendChild(o);}
    unit.value=relative?.[2]?.toLowerCase()||'d';
    const direct=document.createElement('input');direct.type='text';direct.value=value;direct.placeholder='YYYYMMDD';direct.setAttribute('aria-label',label+' 날짜 값');
    const hint=document.createElement('small');hint.textContent='실행할 때마다 날짜를 계산합니다.';
    kind.value=relative?'relative':words[value]?value:'direct';
    const sync=()=>{offset.hidden=unit.hidden=kind.value!=='relative';direct.hidden=kind.value!=='direct';hint.hidden=kind.value==='direct';};kind.onchange=sync;sync();
    Object.defineProperty(wrap,'value',{get:()=>kind.value==='direct'?direct.value:kind.value==='relative'?'-'+offset.value+unit.value:kind.value,set:v=>{direct.value=v;const r=/^-(\d{1,3})([dwmy])$/i.exec(String(v));kind.value=r?'relative':words[v]?v:'direct';if(r){offset.value=r[1];unit.value=r[2].toLowerCase();}sync();}});
    wrap.append(kind,direct,offset,unit,hint);return wrap;
  }
  if(p.choices&&p.nargs){
    const wrap=document.createElement('fieldset');wrap.className='automation-multiselect';wrap.setAttribute('aria-label',label);
    const mode=document.createElement('select');mode.setAttribute('aria-label',label+' 선택 범위');
    for(const [v,t] of [['all',p.empty_label||'추가 제한 없음'],['some','일부만 포함']]){const o=document.createElement('option');o.value=v;o.textContent=t;mode.appendChild(o);}
    const list=document.createElement('div');list.className='automation-choice-list';
    const checks=p.choices.map(v=>{const l=document.createElement('label'),c=document.createElement('input');c.type='checkbox';c.value=String(v);l.append(c,document.createTextNode(String(v)));list.appendChild(l);return c;});
    const set=v=>{mode.value=v?'some':'all';let picked=[];try{picked=v?JSON.parse(v):[];}catch(_){}checks.forEach(c=>c.checked=picked.includes(c.value));list.hidden=mode.value==='all';};
    mode.onchange=()=>{list.hidden=mode.value==='all';};
    Object.defineProperty(wrap,'value',{get:()=>mode.value==='all'?'':JSON.stringify(checks.filter(c=>c.checked).map(c=>c.value)),set});set(String(value||''));wrap.append(mode,list);return wrap;
  }
  if(p.nargs&&p.nargs!=='?'){
    const wrap=document.createElement('fieldset');wrap.className='automation-multiselect';wrap.setAttribute('aria-label',label);
    const text=document.createElement('textarea');text.rows=2;text.placeholder='한 줄에 하나씩 입력';text.setAttribute('aria-label',label+' 값');
    const set=v=>{try{text.value=JSON.parse(v||'[]').join('\n');}catch(_){text.value=String(v||'');}};
    Object.defineProperty(wrap,'value',{get:()=>text.value.trim()?JSON.stringify(text.value.split('\n').map(x=>x.trim()).filter(Boolean)):'',set});set(value);wrap.appendChild(text);return wrap;
  }
  const choices=p.type==='bool'?['true','false']:p.choices;
  const input=document.createElement(choices?'select':'input');
  if(choices){if(p.type!=='bool'&&!p.required){const blank=document.createElement('option');blank.value='';blank.textContent=p.empty_label||'원본 기본 동작';input.appendChild(blank);}for(const v of choices){const o=document.createElement('option');o.value=String(v);o.textContent=p.type==='bool'?(String(v)==='true'?'예':'아니요'):String(v);input.appendChild(o);}}
  else {input.type=['int','float'].includes(p.type)&&!p.nargs?'number':'text';if(input.type==='number')input.step=p.type==='int'?'1':'any';if(p.nargs)input.placeholder='예: ["값1", "값2"]';}
  input.value=String(value??'');input.setAttribute('aria-label',label+' 값');return input;
}

function autoConditionValue(value,p){
  if(!value)return p?.empty_label||'원본 기본값';
  if(value==='true')return '예';if(value==='false')return '아니요';
  const relative=String(value).match(/^-(\d+)([dwmy])$/);
  if(relative)return '실행일 '+relative[1]+({d:'일',w:'주',m:'개월',y:'년'}[relative[2]])+' 전';
  const words={today:'실행 당일',yesterday:'실행 전날',month_start:'실행 월 첫날',month_end:'실행 월 말일',year_start:'실행 연도 첫날',year_end:'실행 연도 말일',quarter_start:'실행 분기 첫날'};if(words[value])return words[value];
  try{const list=JSON.parse(value);if(Array.isArray(list))return list.join(', ');}catch(e){}
  return value;
}
async function autoPreview(name,file,run){
  await openFileModal(null,file,auFileLabel(file),'.'+file.split('.').pop(),0,autoFileUrl(name,file));
  el('fmMeta').textContent=name+(run?.ts?' · '+String(run.ts).replace('T',' '):'');
}
function autoDownload(name,file){
  const a=document.createElement('a');a.href=autoFileUrl(name,file)+'?download=true';a.textContent='받기';a.className='automation-file-download';a.setAttribute('aria-label',auFileLabel(file)+' 받기');return a;
}

function updateNotesHtml(items){
  return (items||[]).map(u=>'<div style="margin-bottom:12px"><div class="muted" style="font-size:12.5px">'+esc(u.version)+(u.date?' · '+esc(u.date):'')+'</div>'
    +u.sections.map(s=>(s.title?'<div style="font-size:12.5px;font-weight:600;margin-top:2px">'+esc(s.title)+'</div>':'')
      +'<ul style="margin:2px 0 0;padding-left:18px">'+s.items.map(i=>'<li>'+esc(i)+'</li>').join('')+'</ul>').join('')+'</div>').join('')
    || '<p class="muted">내역이 없습니다</p>';
}
async function showUpdateNotes(){
  const m=el('updNotesModal'), body=el('updNotesBody'); if(!m) return;
  body.innerHTML='<p class="muted">불러오는 중…</p>'; m.style.display='flex';
  try{ const d=await (await fetch('/api/update/notes')).json(); body.innerHTML=updateNotesHtml(d.items); }
  catch(e){ body.innerHTML='<p class="muted">불러오지 못했습니다</p>'; }
}
function closeUpdateNotes(){ const m=el('updNotesModal'); if(m) m.style.display='none'; }
async function loadWhatsNew(){
  const card=el('homeNews'); if(!card) return;
  let d=null;
  try{ d=await (await fetch('/api/update/whatsnew')).json(); }catch(e){ return; }
  if(!d||!d.show){ card.hidden=true; return; }
  card.innerHTML='<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px">'
    +'<b>업데이트 완료 · '+esc(d.previous)+' → '+esc(d.local)+'</b>'
    +'<button type="button" style="font-size:12px;padding:3px 10px" onclick="closeWhatsNew()">닫기</button></div>'
    +'<div style="font-size:13.5px">'+updateNotesHtml(d.items)+'</div>';
  card.hidden=false;
}
async function closeWhatsNew(){
  const card=el('homeNews'); if(card) card.hidden=true;
  try{ await fetch('/api/update/whatsnew/seen',{method:'POST'}); }catch(e){}
}

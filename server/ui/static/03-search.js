const SHOW_DEADLINE=false;
let FM_POLL=null;

let FW={tabs:[],tab:0,biz:0};

function clearFormFilters(btn){
  const q=el('evQ'), org=el('fwOrg');
  const had=(q.value||'').trim() || (org && org.value);
  q.value=''; if(org) org.value='';
  runUnifiedSearch();
  if(!had){
    const st=el('evSt'); st.className='muted';
    st.textContent='지울 필터가 없습니다 · 이미 전체를 보고 있습니다';
  }
}

async function runUnifiedSearch(){
  const q=(el('evQ').value||'').trim();
  const res=el('searchAll'), wb=el('formwbWrap'), st=el('evSt');
  if(!q){
    res.style.display='none'; res.innerHTML='';
    wb.style.display='block';
    return loadFormWorkbench();
  }
  wb.style.display='none';
  res.style.display='block';
  res.innerHTML='<div class="muted">찾는 중…</div>';
  try{
    const d=await (await fetch('/api/search?q='+encodeURIComponent(q))).json();
    const org=(el('fwOrg')||{}).value||'';
    if(org) d.forms=(d.forms||[]).filter(f=>f.kind===org);
    renderSearchAll(res, d);
    st.className='status';
    st.textContent='서식 '+(d.forms||[]).length+'건'
      +((d.events||[]).length?(' · 절차 '+d.events.length+'건'):'');
  }catch(e){ res.innerHTML='<div class="status err">'+esc(e.message)+'</div>'; }
}

async function loadFormWorkbench(){
  const st=el('evSt');
  try{
    const d=await (await fetch('/api/forms/browse')).json();
    const org=(el('fwOrg')||{}).value||'';
    let tabs=d.tabs||[];
    if(org){
      tabs=tabs.map(t=>({...t,
        businesses:t.businesses.map(b=>({...b, forms:b.forms.filter(f=>f.kind===org)}))
                     .filter(b=>b.forms.length)}))
        .map(t=>({...t, count:t.businesses.reduce((n,b)=>n+b.forms.length,0)}))
        .filter(t=>t.count);
    }
    FW.tabs=tabs; FW.tab=0; FW.biz=0;
    renderFormTabs();
    st.className='status';
    st.textContent = tabs.length
      ? (tabs.length+'개 분류 · '+tabs.reduce((n,t)=>n+t.count,0)+'종')
      : (d.note||'분류가 없습니다');
    if(!tabs.length){
      el('fwBiz').className='fw-body muted';
      el('fwBiz').textContent=d.note||'분류가 없습니다.';
      el('fwForms').textContent='';
    }
  }catch(e){ st.className='status err'; st.textContent='조회 실패: '+e.message; }
}

function renderFormTabs(){
  const box=el('fwTabs'); box.innerHTML='';
  FW.tabs.forEach((t,i)=>{
    const b=document.createElement('button');
    b.type='button'; b.className='fw-tab'+(i===FW.tab?' on':'');
    b.textContent=t.name+' '+t.count;
    b.onclick=()=>{ FW.tab=i; FW.biz=0; renderFormTabs(); renderFormBiz(); };
    box.appendChild(b);
  });
  renderFormBiz();
}

function renderFormBiz(){
  const t=FW.tabs[FW.tab]; const box=el('fwBiz');
  box.innerHTML=''; box.className='fw-body';
  if(!t){ box.className='fw-body muted'; box.textContent='분류가 없습니다.'; return; }
  t.businesses.forEach((b,i)=>{
    const row=document.createElement('div');
    row.className='fw-biz'+(i===FW.biz?' on':'');
    const nm=document.createElement('span');
    nm.style.cssText='flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap';
    nm.textContent=b.name; row.appendChild(nm);
    const n=document.createElement('span');
    n.className='muted'; n.style.fontSize='12px'; n.textContent=b.forms.length;
    row.appendChild(n);
    row.onclick=()=>{ FW.biz=i; renderFormBiz(); };
    box.appendChild(row);
  });
  selectFormBiz();
}

function selectFormBiz(){
  const t=FW.tabs[FW.tab]; const b=t&&t.businesses[FW.biz];
  const box=el('fwForms');
  el('fwFormsHead').textContent='서식과 첨부서류'+(b?('  ·  '+b.name):'');
  box.innerHTML=''; box.className='fw-body';
  if(!b){ box.className='fw-body muted'; box.textContent='업무를 고르세요.'; return; }
  b.forms.forEach(f=>{
    const r=formRow(Object.assign({category:(t&&t.name)||''}, f), f.kind);
    r.style.padding='4px 10px';
    box.appendChild(r);
  });
}

function formRow(f, kind){
  const r=document.createElement('div');
  r.className='form-row';
  r.style.cssText='display:flex;gap:8px;align-items:center;padding:4px 2px;font-size:12.5px;white-space:nowrap;border-bottom:1px solid var(--line)';
  const c=document.createElement('span');
  c.className='muted'; c.style.cssText='width:54px;font-variant-numeric:tabular-nums';
  c.textContent=f.code||'-'; r.appendChild(c);
  const nm=document.createElement('span');
  nm.style.cssText='overflow:hidden;text-overflow:ellipsis;max-width:46%';
  nm.textContent=f.name; r.appendChild(nm);
  const au=document.createElement('span');
  au.className='muted';
  au.style.cssText='font-size:12px;border:1px solid var(--line);border-radius:4px;'
    +'padding:0 6px;flex:none';
  au.textContent=f.dest || ((kind||f.kind)==='krx'?'거래소':'금감원');
  r.appendChild(au);
  if(f.business){ const b=document.createElement('span');
    b.className='muted'; b.style.cssText='font-size:12px;flex:1;overflow:hidden;text-overflow:ellipsis';
    b.textContent=f.business; r.appendChild(b); }
  else { const sp=document.createElement('span'); sp.style.flex='1'; r.appendChild(sp); }
  if(f.code){
    if(SHOW_DEADLINE){
    const d=document.createElement('button');
    d.type='button';
    const calc=!!f.event;
    d.style.cssText='font-size:12px;font-weight:700;padding:1px 7px;border-radius:4px;border:1px solid '
      +(calc?'var(--urgent);background:var(--urgent-bg);color:var(--urgent)'
            :'var(--line);background:var(--surface);color:var(--muted)');
    d.textContent=calc?'기한 계산':'기한 찾기';
    d.title=calc?(f.event.name+'기준일 기준으로 날짜를 계산합니다')
                :'규정·기재요령에서 이 서식의 기한 문구를 찾아 보여 줍니다';
    d.onclick=()=>toggleDeadline(r, f);
    r.appendChild(d);
    }
    const sm=document.createElement('button');
    sm.type='button';
    sm.style.cssText='font-size:12px;padding:1px 7px;border-radius:4px;'
      +'border:1px solid var(--line);background:var(--surface)';
    sm.textContent='유사사례';
    sm.title='같은 종류의 최근 공시를 찾아 봅니다';
    sm.onclick=()=>toggleSimilar(r, f);
    r.appendChild(sm);
  }
  if(!f.code){
    const w=document.createElement('span');
    w.className='muted'; w.style.fontSize='11.5px';
    w.title='보유한 서식에서 코드를 찾지 못했습니다'; w.textContent='코드 미상';
    r.appendChild(w);
    return r;
  }
  const pv=document.createElement('button');
  pv.type='button'; pv.style.cssText='font-size:12px;padding:2px 8px';
  pv.textContent='미리보기';
  pv.onclick=()=>{ PICKER_MODE='start'; openFormPreview(f.code, kind||f.kind, f.name, pv); };
  r.appendChild(pv);
  r.appendChild(dlBtn('엑셀', f.code, kind||f.kind, 'excel'));
  r.appendChild(dlBtn((kind||f.kind)==='krx'?'.ksd':'.dsd', f.code, kind||f.kind, 'doc'));
  return r;
}

async function toggleSimilar(row, f){
  let box=row.nextSibling;
  if(box && box.dataset && box.dataset.sim==='1'){ box.remove(); row.classList.remove('open'); return; }
  row.classList.add('open');
  box=document.createElement('div');
  box.dataset.sim='1';
  box.style.cssText='padding:10px 12px;background:var(--bg);border-bottom:1px solid var(--line);white-space:normal';
  row.parentNode.insertBefore(box, row.nextSibling);
  box.appendChild(simFilterUI(f, box));
  const out=document.createElement('div');
  out.dataset.out='1'; out.style.marginTop='8px';
  box.appendChild(out);
  out.className='muted'; out.style.fontSize='12.5px';
  out.textContent='조건을 고른 뒤 찾기를 누르세요.';
}
function simFilterUI(f, box){
  const wrap=document.createElement('div');
  const row1=document.createElement('div');
  row1.className='row'; row1.style.cssText='gap:6px;align-items:center;flex-wrap:wrap';
  const lab=(t)=>{ const s=document.createElement('span');
    s.className='muted'; s.style.cssText='font-size:12px;min-width:34px'; s.textContent=t; return s; };
  const sel=(id,opts)=>{ const s=document.createElement('select'); s.id=id;
    s.style.cssText='font:inherit;font-size:12px;padding:3px 6px;border:1px solid var(--line);border-radius:6px';
    opts.forEach(([v,t])=>{ const o=document.createElement('option'); o.value=v; o.textContent=t; s.appendChild(o); });
    return s; };
  const inp=(id,ph,w)=>{ const i=document.createElement('input'); i.type='text'; i.id=id;
    i.placeholder=ph; i.style.cssText='font-size:12px;padding:3px 6px;width:'+w; return i; };

  const toggle=(labelText, row)=>{
    const l=document.createElement('label');
    l.className='muted';
    l.style.cssText='font-size:12px;display:inline-flex;align-items:center;gap:5px;min-width:56px';
    const c=document.createElement('input');
    c.type='checkbox'; c.style.margin='0'; c.dataset.on=labelText;
    l.appendChild(c); l.appendChild(document.createTextNode(labelText));
    const setOn=()=>{
      const on=c.checked;
      row.style.opacity=on?'1':'0.45';
      row.querySelectorAll('select,input').forEach(e=>{ if(e!==c) e.disabled=!on; });
    };
    c.onchange=setOn;
    row.insertBefore(l, row.firstChild);
    setTimeout(setOn,0);
    return c;
  };

  row1.appendChild(lab('시점'));
  const mode=sel('simMode',[['date','날짜'],['event','이벤트']]);
  row1.appendChild(mode);
  const when=sel('simWhen',[['recent','최근 1년'],['after','이후'],['before','이전'],
                            ['around','전후'],['between','사이']]);
  row1.appendChild(when);
  const ev=sel('simEvent',[['listing','상장일'],['apply','예비심사 청구일'],
                           ['approve','심사 승인일']]);
  const signFix=(e,def)=>{
    const n=parseInt(String(e.value).replace(/[^0-9-]/g,''),10);
    e.value = isNaN(n) ? def : (n>0?('+'+n):String(n));
  };
  const evFrom=inp('simEvFrom','-3','52px');
  const evU1=document.createElement('span');
  evU1.className='muted'; evU1.style.fontSize='12px'; evU1.textContent='개월';
  const evDash=document.createElement('span');
  evDash.className='muted'; evDash.style.fontSize='12px'; evDash.textContent='~';
  const evTo=inp('simEvTo','+6','52px');
  const evU2=document.createElement('span');
  evU2.className='muted'; evU2.style.fontSize='12px'; evU2.textContent='개월';
  evFrom.value='0'; evTo.value='+6';
  evFrom.onblur=()=>signFix(evFrom,'0'); evTo.onblur=()=>signFix(evTo,'+6');
  [ev,evFrom,evU1,evDash,evTo,evU2].forEach(e=>{ e.style.display='none'; row1.appendChild(e); });
  const base=inp('simBase','2026-01-01','104px');
  const tilde=document.createElement('span');
  tilde.className='muted'; tilde.style.fontSize='12px'; tilde.textContent='~';
  const base2=inp('simBase2','2026-06-30','104px');
  const span=inp('simSpan','6','40px');
  const spanU=document.createElement('span');
  spanU.className='muted'; spanU.style.fontSize='12px'; spanU.textContent='개월';
  [base,tilde,base2,span,spanU].forEach(e=>{ e.style.display='none'; row1.appendChild(e); });
  const cnt=sel('simCount',[['20','20건'],['5','5건'],['100','100건']]);
  cnt.style.marginLeft='auto';
  row1.appendChild(cnt);
  const go=document.createElement('button');
  go.type='button'; go.textContent='찾기'; go.className='pri';
  go.style.cssText='padding:3px 14px;font-size:12px';
  go.onclick=function(){ runSimilar(f, box, this); };
  row1.appendChild(go);
  const toRs=document.createElement('button');
  toRs.type='button'; toRs.textContent='리서치로 전환'; toRs.dataset.tors='1';
  toRs.style.cssText='padding:3px 12px;font-size:12px;display:none';
  toRs.onclick=function(){ simToResearch(f, box, this); };
  row1.appendChild(toRs);
  const show=(e,on)=>{ e.style.display=on?'inline-block':'none'; };
  const sync=()=>{
    const byEvent=(mode.value==='event');
    show(when, !byEvent);
    [ev,evFrom,evU1,evDash,evTo,evU2].forEach(e=>show(e, byEvent));
    const v=when.value;
    show(base, !byEvent && v!=='recent');
    show(tilde, !byEvent && v==='between'); show(base2, !byEvent && v==='between');
    show(span, !byEvent && v==='around');  show(spanU, !byEvent && v==='around');
    base.placeholder=(v==='between')?'시작 2026-01-01':'2026-01-01';
  };
  mode.onchange=sync; when.onchange=sync;
  wrap.appendChild(row1);

  const row2=document.createElement('div');
  row2.className='row'; row2.style.cssText='gap:6px;align-items:center;flex-wrap:wrap;margin-top:6px';
  const metric=sel('simMetric',[['','기준 없음'],['assets','자산'],['revenue','매출'],['profit','영업이익']]);
  const cmp=sel('simCmp',[['gte','이상'],['lte','이하'],['between','사이']]);
  const v1=inp('simV1','1000','72px'), v2=inp('simV2','5000','72px');
  const unit=document.createElement('span');
  unit.className='muted'; unit.style.fontSize='12px'; unit.textContent='억원';
  [metric,cmp,v1,v2,unit].forEach(e=>row2.appendChild(e));
  toggle('규모', row2);
  wrap.appendChild(row2);

  const row3=document.createElement('div');
  row3.className='row'; row3.style.cssText='gap:10px;align-items:center;flex-wrap:wrap;margin-top:6px';

  const mkts=[['KOSPI','코스피'],['KOSDAQ','코스닥'],['KONEX','코넥스'],['UNLISTED','비상장']];
  mkts.forEach(([v,t])=>{
    const l=document.createElement('label');
    l.className='muted'; l.style.cssText='font-size:12px;display:inline-flex;align-items:center;gap:4px';
    const c=document.createElement('input'); c.type='checkbox'; c.value=v;
    c.dataset.mkt='1'; c.style.margin='0';
    l.appendChild(c); l.appendChild(document.createTextNode(t)); row3.appendChild(l);
  });
  const mktOn=toggle('시장', row3);
  wrap.appendChild(row3);
  const note=document.createElement('div');
  note.className='muted'; note.style.cssText='font-size:12px;margin-top:4px;display:none';
  note.textContent='규모 필터는 상장사에만 적용할 수 있습니다';
  wrap.appendChild(note);

  metric.onchange=()=>{
    const on=!!metric.value;
    note.style.display=on?'block':'none';
    if(on && !mktOn.checked){ mktOn.checked=true; mktOn.onchange(); }
    row3.querySelectorAll('input[data-mkt]').forEach(c=>{
      if(c.value==='UNLISTED'){ c.checked=false; c.disabled=on; }
      else if(on && !c.checked) c.checked=true;
    });
  };
  cmp.onchange=()=>{ v2.style.display=(cmp.value==='between')?'inline-block':'none'; };
  v2.style.display='none';

  const row4=document.createElement('div');
  row4.className='row'; row4.style.cssText='gap:6px;align-items:center;margin-top:8px;padding-top:8px;border-top:1px solid var(--line)';
  const nl=inp('simNL','말로 조건 넣기(선택) · 예: 작년 하반기 코스닥 중 영업이익 흑자 전환','1px');
  nl.style.flex='1'; nl.style.width='auto';
  nl.onkeydown=(ev)=>{ if(ev.key==='Enter'){ ev.preventDefault(); runSimilar(f, box, go); } };
  row4.appendChild(nl);
  wrap.appendChild(row4);
  return wrap;
}
const SIM_RS_MAX=200;
async function simToResearch(f, box, btn){
  const st=box.querySelector('[data-out]');
  await busy(btn,'모으는 중…',async()=>{
    try{
      const kw=(f.event&&f.event.name)||f.name;
      const body=Object.assign({name:kw, code:f.code||'', detail_ty:f.detail_ty||'',
                                category:f.category||''}, simFilters(box));
      body.count=SIM_RS_MAX;
      const d=await askRun(st, '/api/similar/search',
        {method:'POST', headers:{'Content-Type':'application/json'},
         body:JSON.stringify(body)}, '유사사례 검색');
      const rows=d.items||[];
      if(!rows.length)throw new Error('넘길 사례가 없습니다');

      const q=(v)=>'"'+String(v==null?'':v).replace(/"/g,'""')+'"';
      const csv=['날짜,회사,보고서명,시장,규모,주소']
        .concat(rows.map(x=>[x.date,x.company,x.reportNm,x.market,x.scale,x.url]
                            .map(q).join(','))).join('\n');
      const file=new File(['﻿'+csv], '유사사례_'+(f.code||'목록')+'.csv',
                          {type:'text/csv'});

      showTab('research'); newResearch();
      const cond=d.applied||box.dataset.applied||'';
      const cut=(d.total||rows.length)>rows.length
        ? (' (조건에 걸린 '+(d.total||0)+'건 중 '+rows.length+'건만 넘김)') : '';
      el('rsQ').value='['+(f.name||kw)+'] '+cond+cut
        +' 라는 조건의 공시 결과를 대상으로 다음 리서치를 수행한다. ';
      const dt=new DataTransfer(); dt.items.add(file);
      el('rsFiles').files=dt.files; renderPicks(el('rsFiles'));
      el('rsQ').focus();
      el('rsQ').setSelectionRange(el('rsQ').value.length, el('rsQ').value.length);
    }catch(e){ st.className='status err'; st.textContent=e.message; }
  });
}
function simFilters(box){
  const g=(id)=>{ const e=box.querySelector('#'+id); return e?e.value.trim():''; };
  const mk=[...box.querySelectorAll('input[data-mkt]')].filter(c=>c.checked).map(c=>c.value);
  const on=(t)=>{ const e=[...box.querySelectorAll('input[data-on]')].find(x=>x.dataset.on===t);
                  return !!(e&&e.checked); };
  const byEvent=(g('simMode')==='event');
  return {when:byEvent?'event':g('simWhen'),
          event:byEvent?g('simEvent'):'', evfrom:g('simEvFrom')||'0', evto:g('simEvTo')||'+6',
          base:g('simBase'), base2:g('simBase2'), span:g('simSpan'),
          count:Number(g('simCount'))||20,
          metric:on('규모')?g('simMetric'):'', cmp:g('simCmp'),
          v1:g('simV1'), v2:g('simV2'),
          markets:on('시장')?mk:[], nl:g('simNL')};
}
async function runSimilar(f, box, btn){
  const out=box.querySelector('[data-out]');
  out.className='muted'; out.style.fontSize='12px'; out.textContent='찾는 중…';
  const kw=(f.event&&f.event.name)||f.name;
  const body=Object.assign({name:kw, code:f.code||'', detail_ty:f.detail_ty||'',
                            category:f.category||''}, simFilters(box));
  const run=async()=>{
    out.className='muted'; out.style.fontSize='12.5px';
    out.textContent='찾는 중… ' + simWhat(body);
    try{
      const d=await askRun(out, '/api/similar/search',
        {method:'POST', headers:{'Content-Type':'application/json'},
         body:JSON.stringify(body)}, '유사사례 검색');
      renderSimilar(out, d);
    }catch(e){ out.className='status err'; out.textContent=e.message; }
  };
  return btn ? busy(btn,'찾는 중…',run) : run();
}
function simWhat(b){
  const bits=[];
  if(b.name) bits.push('"'+b.name+'"');
  bits.push((b.count||20)+'건까지');
  if((b.markets||[]).length) bits.push('시장 '+b.markets.join('·'));
  if(b.metric){
    const mk={assets:'자산',revenue:'매출',profit:'영업이익'}[b.metric]||b.metric;
    bits.push('규모 '+mk+' '+(b.v1||'')+(b.v2?('~'+b.v2):'')+'억');
  }
  if(b.when==='event'){
    const ko={listing:'상장일',apply:'예비심사 청구일',approve:'심사 승인일'};
    bits.push((ko[b.event]||b.event)+' '+(b.evfrom||'0')+'~'+(b.evto||'+6')+'개월');
  }else if(!b.when||b.when==='recent'){
    bits.push('최근 1년');
  }else{
    const ko={after:'이후',before:'이전',around:'전후',between:'사이'};
    bits.push((b.base||'')+(b.base2?('~'+b.base2):'')+' '+(ko[b.when]||b.when));
  }
  bits.push('DART+거래소');
  return bits.join(' · ');
}
function renderSimilar(out, d){
  out.className=''; out.style.fontSize='';
  out.innerHTML='';
  const items=d.items||[];
  const box=out.closest('[data-sim="1"]');
  const tb=box&&box.querySelector('[data-tors]');
  if(tb) tb.style.display=items.length?'inline-block':'none';
  if(box) box.dataset.applied=d.applied||'';
  if(d.applied){
    const a=document.createElement('div');
    a.className='muted'; a.style.cssText='font-size:12px;margin-bottom:6px';
    a.textContent='조건: '+d.applied;
    out.appendChild(a);
  }
  if(!items.length){
    const n=document.createElement('div');
    n.className='muted'; n.style.fontSize='12.5px';
    n.textContent=d.note||'조건에 맞는 사례를 찾지 못했습니다.';
    out.appendChild(n); return;
  }
  const cap=d.count||20;
  items.slice(0,cap).forEach(x=>{
    const li=document.createElement('div');
    li.style.cssText='font-size:12.5px;padding:3px 0';
    const a=document.createElement('a');
    a.href=x.url||'#'; a.target='_blank'; a.rel='noopener';
    a.style.cssText='color:var(--primary);text-decoration:underline';
    a.textContent=x.reportNm||x.report_nm||'(제목 없음)';
    li.appendChild(a);
    const m=document.createElement('span');
    m.className='muted'; m.style.fontSize='11.5px';
    m.textContent=' · '+(x.company||'')+' · '+(x.date||'')
      +(x.market?(' · '+x.market):'')+(x.scale?(' · '+x.scale):'');
    li.appendChild(m);
    if(x.src==='KIND'){
      const sb=document.createElement('span');
      sb.textContent='거래소';
      sb.style.cssText='font-size:12px;margin-left:6px;padding:1px 7px;'
        +'border:1px solid var(--line);border-radius:999px;color:var(--muted)';
      li.appendChild(sb);
    }
    const no=String(x.rcpNo||x.rcp_no||x.acptno||'').replace(/\D/g,'');
    if(no){
      const v=document.createElement('button');
      v.type='button'; v.textContent='보기';
      v.title='확인 후 신규 작업 생성 가능';
      v.style.cssText='font-size:12px;padding:1px 8px;margin-left:8px';
      v.onclick=()=>openSimilarCase(no, x);
      li.appendChild(v);
    }
    out.appendChild(li);
  });
  if(items.length>cap){
    const more=document.createElement('div');
    more.className='muted'; more.style.cssText='font-size:12px;margin-top:4px';
    more.textContent='외 '+(items.length-cap)+'건';
    out.appendChild(more);
  }
}

async function openSimilarCase(no, x){
  const back=document.createElement('div');
  back.style.cssText='position:fixed;inset:0;background:rgba(20,28,38,.45);display:flex;'
    +'align-items:center;justify-content:center;padding:20px;z-index:60';
  const box=document.createElement('div');
  box.style.cssText='background:var(--card);border-radius:12px;max-width:760px;width:100%;'
    +'max-height:88vh;overflow:auto';
  const hd=document.createElement('div');
  hd.style.cssText='padding:13px 17px;background:var(--primary);color:#fff;font-weight:700;'
    +'font-size:15px;border-radius:12px 12px 0 0';
  hd.textContent=(x.reportNm||x.report_nm||'사례');
  const bd=document.createElement('div'); bd.style.padding='17px';
  const meta=document.createElement('div');
  meta.className='muted'; meta.style.cssText='font-size:12px;margin-bottom:10px';
  meta.textContent=[x.company,x.date,x.market,x.scale].filter(Boolean).join(' · ');
  bd.appendChild(meta);
  const ifr=document.createElement('iframe');
  ifr.setAttribute('sandbox','allow-scripts allow-same-origin allow-forms allow-popups');
  const kindSrc=(x.src==='KIND')||/kind\.krx\.co\.kr/.test(String(x.url||''));
  ifr.src=kindSrc?String(x.url||''):('https://dart.fss.or.kr/dsaf001/main.do?rcpNo='+no);
  ifr.style.cssText='width:100%;height:52vh;border:1px solid var(--line);border-radius:8px';
  bd.appendChild(ifr);
  const ft=document.createElement('div');
  ft.className='row'; ft.style.cssText='gap:8px;justify-content:flex-end;margin-top:14px';
  const close=()=>back.remove();
  const bc=document.createElement('button'); bc.type='button'; bc.textContent='닫기';
  bc.onclick=close; ft.appendChild(bc);
  const bo=document.createElement('a');
  bo.href=x.url||('https://dart.fss.or.kr/dsaf001/main.do?rcpNo='+no);
  bo.target='_blank'; bo.rel='noopener'; bo.textContent='원문 열기';
  bo.style.cssText='font-size:13.5px;padding:8px 15px;border:1px solid var(--line);'
    +'border-radius:8px;color:var(--text);text-decoration:none';
  ft.appendChild(bo);
  const bs=document.createElement('button');
  bs.type='button'; bs.className='pri'; bs.textContent='이 사례로 작업 시작';
  bs.onclick=async function(){
    await busy(this,'만드는 중…',async()=>{
      const fd=new FormData();
      fd.append('url', kindSrc?String(x.url||no):no);
      const r=await fetch('/api/works/import-url',{method:'POST', body:fd});
      const d=await r.json().catch(()=>({}));
      if(!r.ok)throw new Error(formatErrorMsg(d.detail,'만들지 못했습니다'));
      close(); showTab('works');
      await new Promise(res=>setTimeout(res,200));
      if(d.tid)openWork(d.tid);
    });
  };
  ft.appendChild(bs);
  bd.appendChild(ft);
  box.appendChild(hd); box.appendChild(bd); back.appendChild(box);
  back.onclick=e=>{ if(e.target===back) close(); };
  document.body.appendChild(back);
}

async function toggleDeadline(row, f){
  const next=row.nextElementSibling;
  if(next && next.dataset.dlFor===f.code){ next.remove(); row.classList.remove('open'); return; }
  row.classList.add('open');
  const box=document.createElement('div');
  box.dataset.dlFor=f.code;
  box.style.cssText='padding:8px 12px;background:var(--bg);font-size:12.5px';
  box.textContent='확인 중…';
  row.after(box);
function tidyRuleText(t){
  let s=String(t||'').replace(/\r/g,'');
  s=s.replace(/[ \t]+/g,' ');
  s=s.split('\n').reduce((acc,line)=>{
    const cur=line.trim();
    if(!cur) return acc;
    if(!acc.length) return [cur];
    const prev=acc[acc.length-1];
    const keep=/[.。]$|다$|음$|함$|것$|호$|목$/.test(prev)
      && /^([0-9①-⑳가-힣]\s*[).·]|제?\s*[0-9]+\s*조|[-·▷○□■●])/.test(cur);
    if(keep) acc.push(cur); else acc[acc.length-1]=prev+' '+cur;
    return acc;
  },[]).join('\n');
  return s.trim();
}
const DEADLINE_RE=/(당일|즉시|지체\s*없이|다음\s*날|익일|익영업일|당해\s*연도|[0-9０-９]+\s*(?:영업일|거래일|일|주|개월|월|년)\s*(?:이내|이전|이후|전|후|까지)?|사유발생일|결의일|확정일|제출기한|기한\s*내)/g;
function highlightDeadline(t){
  const tidy=tidyRuleText(t);
  return esc(tidy).replace(/\n/g,'<br>').replace(DEADLINE_RE,
    '<mark style="background:var(--soon-bg);padding:0 2px;border-radius:3px">$1</mark>');
}

  if(!f.event){
    try{
      const d=await (await fetch('/api/forms/'+encodeURIComponent(f.code)+'/deadline')).json();
      box.innerHTML='';
      const h=document.createElement('div');
      h.style.cssText='font-weight:600;margin-bottom:4px';
      h.textContent='규정에서 찾은 기한 관련 문구';
      box.appendChild(h);
      if(!(d.hits||[]).length){
        const n=document.createElement('div');
        n.className='muted'; n.textContent=d.note||'찾지 못했습니다.';
        box.appendChild(n); return;
      }
      d.hits.forEach(x=>{
        const c=document.createElement('div');
        c.style.cssText='margin:4px 0;padding:6px 8px;background:#fff;border:1px solid var(--line);border-radius:6px';
        const sc=document.createElement('div');
        sc.className='muted'; sc.style.fontSize='11.5px'; sc.textContent=x.source;
        const tx=document.createElement('div');
        tx.style.cssText='line-height:1.7';
        tx.innerHTML=highlightDeadline(x.text);
        c.appendChild(sc); c.appendChild(tx); box.appendChild(c);
      });
      const w=document.createElement('div');
      w.className='muted'; w.style.cssText='font-size:12px;margin-top:6px';
      w.textContent='※ 규정 문구를 그대로 인용한 것입니다 · 날짜는 계산하지 않았습니다.';
      box.appendChild(w);
    }catch(e){ box.textContent='찾기 실패: '+e.message; }
    return;
  }
  const base=(el('evBase').value||'').trim()||new Date().toISOString().slice(0,10);
  try{
    const d=await (await fetch('/api/deadlines?event='+encodeURIComponent(f.event.id)
      +'&base='+encodeURIComponent(base))).json();
    box.innerHTML='';
    const h=document.createElement('div');
    h.style.cssText='font-weight:600;margin-bottom:4px';
    h.textContent=f.event.name+' · 기준일 '+(d.baseDate||base)
      +(f.event.baseLabel?(' ('+f.event.baseLabel+')'):'');
    box.appendChild(h);
    (d.disclosures||[]).forEach(x=>{
      const l=document.createElement('div');
      l.style.cssText='padding:2px 0';
      l.textContent='· '+x.name+' → '+(x.deadline||'-')+' ('+(x.deadlineLabel||'')+')';
      box.appendChild(l);
    });
    const keep=(d.disclosures||[]).filter(x=>x.deadline);
    if(keep.length){
      const b=document.createElement('button');
      b.type='button'; b.style.cssText='font-size:12px;padding:2px 8px;margin-top:6px';
      b.textContent='일정에 추가 ('+keep.length+'건)';
      b.onclick=()=>saveDeadlines(keep, d.baseDate||base, b);
      box.appendChild(b);
    }
    const sim=document.createElement('button');
    sim.type='button'; sim.style.cssText='font-size:12px;padding:2px 8px;margin:6px 0 0 6px';
    sim.textContent='유사 사례';
    sim.onclick=()=>showSimilar(box, f);
    box.appendChild(sim);
  }catch(e){ box.textContent='기한 계산 실패: '+e.message; }
}

async function showSimilar(box, f){
  const out=document.createElement('div');
  out.className='muted'; out.style.cssText='margin-top:6px'; out.textContent='조회 중…';
  box.appendChild(out);
  try{
    const d=await (await fetch('/api/similar?name='+encodeURIComponent(f.name))).json();
    out.innerHTML='';
    const rows=(d.results||d.items||[]).slice(0,5);
    if(!rows.length){ out.className='muted'; out.textContent='유사 사례를 찾지 못했습니다.'; return; }
    out.className='';
    rows.forEach(x=>{
      const l=document.createElement('div');
      l.style.cssText='font-size:12px;padding:1px 0';
      l.textContent='· '+(x.corp_name||'')+' '+(x.report_nm||x.name||'')+' '+(x.rcept_dt||'');
      out.appendChild(l);
    });
  }catch(e){ out.className='muted'; out.textContent='유사 사례 조회 실패: '+e.message; }
}

function renderSearchAll(box, d){
  box.innerHTML='';
  const forms=d.forms||[];
  if(!forms.length && !(d.events||[]).length){
    box.innerHTML='<div class="muted">"'+esc(d.query)+'" 로 찾은 것이 없습니다.</div>';
    return;
  }
  forms.forEach(f=>box.appendChild(formRow(
    Object.assign({}, f, {category:String(f.category||'').split('>')[0].trim()}))));
  if(!forms.length){
    box.innerHTML='<div class="muted">해당하는 서식이 없습니다 · 절차만 '
      +(d.events||[]).length+'건 있습니다.</div>';
  }
}


async function toggleFormTree(tr, item, kind, arrow){
  const next=tr.nextElementSibling;
  if(next && next.dataset.treeFor===item.code){
    next.remove(); if(arrow)arrow.classList.remove('open'); return;
  }
  if(arrow)arrow.classList.add('open');
  const row=document.createElement('tr');
  row.dataset.treeFor=item.code;
  const cell=document.createElement('td');
  cell.colSpan=4; cell.style.cssText='padding:4px 8px 12px 34px;background:var(--bg)';
  cell.className='muted'; cell.textContent='불러오는 중…';
  row.appendChild(cell); tr.after(row);
  try{
    const d=await (await fetch('/api/forms/'+encodeURIComponent(item.code)
      +'/tree?kind='+kind)).json();
    cell.textContent=''; cell.className='';
    if(d.note){ const n=document.createElement('div');
      n.className='muted'; n.style.fontSize='12.5px'; n.textContent=d.note; cell.appendChild(n); }
    const sec=(title, nodes)=>{
      if(!nodes.length)return;
      const h=document.createElement('div');
      h.style.cssText='font-weight:600;font-size:12.5px;margin:6px 0 4px';
      h.textContent=title+' ('+nodes.length+')';
      cell.appendChild(h); nodes.forEach(n=>cell.appendChild(n));
    };
    sec('첨부서식', (d.attachments||[]).map(a=>{
      const line=document.createElement('div');
      line.style.cssText='display:flex;align-items:center;gap:8px;padding:3px 0;font-size:12.5px';
      const code=document.createElement('span');
      code.className='muted'; code.style.cssText='width:60px;font-variant-numeric:tabular-nums';
      code.textContent=a.code;
      const nm=document.createElement('span'); nm.style.flex='1';
      nm.textContent=a.name;
      if(!a.known){ nm.className='muted'; nm.title='이름을 아직 모릅니다 · 받으면 확인됩니다'; }
      line.appendChild(code); line.appendChild(nm);
      if(a.type){ const t=document.createElement('span');
        t.className='muted'; t.style.fontSize='11.5px'; t.textContent=a.type; line.appendChild(t); }
      const p2=document.createElement('button');
      p2.type='button'; p2.style.cssText='font-size:12px;padding:2px 8px;margin-left:6px';
      p2.textContent='미리보기';
      p2.onclick=()=>{ PICKER_MODE='start'; openFormPreview(a.code, 'dart', a.name, p2); };
      line.appendChild(p2);
      line.appendChild(dlBtn('입력 엑셀', a.code, 'dart', 'excel'));
      line.appendChild(dlBtn('.dsd', a.code, 'dart', 'doc'));
      return line;
    }));
    sec('단위서식 · 본문에 삽입', (d.units||[]).map(u=>{
      const line=document.createElement('div');
      line.style.cssText='padding:2px 0;font-size:12.5px';
      line.textContent='· '+u.name;
      return line;
    }));
    if(!(d.attachments||[]).length && !(d.units||[]).length && !d.note){
      cell.className='muted'; cell.textContent='첨부·단위서식이 없습니다.';
    }
  }catch(e){ cell.className='muted'; cell.textContent='구성 조회 실패: '+e.message; }
}


async function saveBlob(resp, fallback){
  const blob=await resp.blob();
  const cd=resp.headers.get('Content-Disposition')||'';
  const m=/filename\*=UTF-8''([^;]+)/.exec(cd);
  const a=document.createElement('a');
  a.href=URL.createObjectURL(blob);
  a.download=m?decodeURIComponent(m[1]):fallback;
  a.click(); URL.revokeObjectURL(a.href);
}

function closeFormPreview(){ el('formPreviewModal').style.display='none'; el('fpvBody').innerHTML='';el('fpvToc').replaceChildren(); }

async function openFormPreview(code, kind, name, btn){
  return busy(btn,'여는 중…',async()=>{
    el('fpvTitle').textContent=name||code;
    el('fpvMeta').textContent='('+code+' · '+(kind==='krx'?'거래소':'DART')+')';
    el('fpvToc').replaceChildren();
    el('fpvBody').innerHTML='<div class="muted" style="padding:20px">불러오는 중…</div>';
    el('formPreviewModal').style.display='flex';
    el('fpvExcel').onclick=()=>formGet(code, kind, 'excel', el('fpvExcel'));
    el('fpvDoc').onclick=()=>formGet(code, kind, 'doc', el('fpvDoc'));
    el('fpvStart').onclick=()=>{
      if(PICKER_MODE==='select'){ closeFormPreview(); closeFormPicker(); wkSetForm(code, kind, name); return; }
      startWorkFromForm(code, kind, el('fpvStart'));
    };
    try{
      const r=await fetch('/api/forms/'+encodeURIComponent(code)+'/preview?kind='+kind);
      const d=await r.json();
      if(!r.ok)throw new Error(formatErrorMsg(d.detail, r.status));
      el('fpvBody').innerHTML='<div class="dart-page">'+d.html+'</div>';
      documentContents(el('fpvToc'),el('fpvBody'),d.toc,'kindart.previewToc');
      documentPreviewControls(el('formPreviewControls'),el('fpvBody'),'form-'+kind+'-'+code);
      el('fpvMeta').textContent='('+code+' · '+(kind==='krx'?'거래소':'DART')
        +(d.cell_count?(' · 입력칸 '+d.cell_count+'개'):'')+')';
    }catch(e){
      el('fpvBody').innerHTML='<div class="status err" style="padding:20px">'+esc(e.message)+'</div>';
    }
  });
}

async function startWorkFromForm(code, kind, btn){
  return busy(btn,'작업 만드는 중…',async()=>{
    try{
      const r=await fetch('/api/works',{method:'POST',
        headers:{'Content-Type':'application/json'},
        body:JSON.stringify({code:code, kind:kind})});
      const d=await r.json();
      if(!r.ok)throw new Error(formatErrorMsg(d.detail, r.status));
      closeFormPreview();
      showTab('works');
      await new Promise(res=>setTimeout(res,200));
      openWork(d.tid);
    }catch(e){ alert('작업 시작 실패: '+e.message); }
  });
}

function badgeNode(text){
  const w=document.createElement('span'); w.innerHTML=badgeHtml(text);
  w.style.marginRight='6px'; return w;
}

function dlBtn(label, code, kind, fmt){
  const b=document.createElement('button');
  b.type='button'; b.style.cssText='font-size:12px;padding:3px 10px;margin-left:6px';
  b.textContent=label;
  b.onclick=()=>formGet(code, kind, fmt, b);
  return b;
}

async function formGet(code, kind, fmt, btn){
  return busy(btn,'받는 중…',async()=>{
    try{
      const r=await fetch('/api/forms/'+encodeURIComponent(code)
        +'/download?kind='+kind+'&fmt='+fmt);
      if(!r.ok){ let m='실패'; try{ m=formatErrorMsg((await r.json()).detail, r.status); }catch(e){} throw new Error(m); }
      await saveBlob(r, code+(fmt==='excel'?'_입력.xlsx':(kind==='krx'?'.ksd':'.dsd')));
      if(kind==='dart') runUnifiedSearch();
    }catch(e){ alert('서식 받기 실패: '+e.message); }
  });
}

async function fetchOneForm(code, btn){
  return busy(btn,'받는 중…',async()=>{
    try{
      const r=await fetch('/api/forms/'+encodeURIComponent(code)+'/fetch',
        {method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
      const d=await r.json(); if(!r.ok)throw new Error(formatErrorMsg(d.detail,'실패'));
      runUnifiedSearch();
    }catch(e){ const st=el('fmSt'); st.className='status err'; st.textContent=e.message; }
  });
}

async function fetchAllForms(onlyMissing){
  const st=el('fmSt');
  try{
    const r=await fetch('/api/forms/fetch-all',{method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({only_missing:onlyMissing!==false})});
    const d=await r.json(); if(!r.ok)throw new Error(formatErrorMsg(d.detail,'실패'));
    if(!d.started){ st.className='status'; st.textContent=d.note||'받을 서식이 없습니다.'; return; }
    st.className='status'; st.textContent='DART 편집기 서식 '+d.total+'종 받는 중';
    pollForms();
  }catch(e){ st.className='status err'; st.textContent=e.message; }
}

async function pollForms(){
  if(FM_POLL){ clearTimeout(FM_POLL); FM_POLL=null; }
  try{
    const d=await (await fetch('/api/forms/progress')).json();
    const box=el('fmBulk');
    if(d.running){
      box.textContent='받는 중… '+d.done+'/'+d.total
        +' (성공 '+d.ok+' · 실패 '+d.fail+')'+(d.current?(''+d.current):'');
      FM_POLL=setTimeout(pollForms, 1500);
    }else{
      box.textContent = d.finished_at
        ? ('완료 · 성공 '+d.ok+' · 실패 '+d.fail) : '';
      runUnifiedSearch();
    }
  }catch(e){}
}

async function makeKrxSnippet(btn){
  return busy(btn,'만드는 중…',async()=>{
    const st=el('krxSt');
    try{
      const codes=encodeURIComponent((el('krxCodes').value||'').trim());
      const ver=encodeURIComponent((el('krxVer').value||'').trim());
      const a=encodeURIComponent((el('krxStart').value||'').trim());
      const b=encodeURIComponent((el('krxEnd').value||'').trim());
      const again=(el('krxRefresh')||{}).checked?1:0;
      const r=await fetch('/api/forms/krx/snippet?codes='+codes+'&ver='+ver
        +'&start='+a+'&end='+b+'&refresh='+again);
      const d=await r.json();
      if(!r.ok) throw new Error(formatErrorMsg(d.detail,'상태 '+r.status));
      if(!d.snippet) throw new Error('스크립트를 만들지 못했습니다');
      el('krxSnippet').value=d.snippet;
      st.className='status';
      sayOk(st, '스크립트 준비됨'+(d.mode!=='sweep'?'':(d.all_ranges?' · 전체 범위':' · 지정 범위 '+d.span)));
      const nt=el('krxNote'); if(nt) nt.textContent=d.note||'';
      runUnifiedSearch();
    }catch(e){ st.className='status err'; st.textContent=e.message; }
  });
}
function copyKrxSnippet(btn){
  const t=el('krxSnippet');
  if(!t.value){ const st=el('krxSt'); st.className='status err'; st.textContent='먼저 스크립트를 만드세요.'; return; }
  navigator.clipboard.writeText(t.value);
  const old=btn.textContent; sayOk(btn,'복사됨'); setTimeout(()=>btn.textContent=old,1500);
}
function usd(v){
  const n=Number(v||0);
  if(!n) return '-';
  return n<0.01 ? ('$'+n.toFixed(4)) : ('$'+n.toFixed(2));
}

function usageText(u){
  if(!u || !u.calls) return '';
  const tok=fmtTok((u.input||0)+(u.output||0));
  const cost=u.priced ? (' $'+Number(u.usd||0).toFixed(2)) : '';
  return tok+' 토큰 · '+u.calls+'회'+cost;
}
function usageNode(u){
  const t=usageText(u);
  const e=document.createElement('span');
  e.className='muted'; e.style.cssText='font-size:12px';
  e.textContent=t;
  return e;
}
function fmtTok(n){
  n=Number(n||0);
  if(n>=1000000) return (n/1000000).toFixed(2)+'M';
  if(n>=1000) return (n/1000).toFixed(1)+'k';
  return String(n);
}

let CALLS_CHART=false;
const CALL_NAMES={list:'공시검색', document:'공시서류원본', corpCode:'고유번호',
                  fnlttMultiAcnt:'다중회사 주요계정', script:'스크립트'};
function callsTable(days){
  const keys=[];
  days.forEach(x=>Object.keys(x).forEach(k=>{
    if(k!=='date'&&k!=='total'&&keys.indexOf(k)<0) keys.push(k);
  }));
  const wrap=document.createElement('div');
  wrap.style.cssText='overflow-x:auto';
  const tb=document.createElement('table');
  tb.style.cssText='width:100%;border-collapse:collapse;font-size:12.5px';
  const hr=document.createElement('tr');
  ['날짜','합계'].concat(keys.map(k=>CALL_NAMES[k]||k)).forEach((h,i)=>{
    const th=document.createElement('th');
    th.textContent=h;
    th.style.cssText='padding:4px 8px;border-bottom:1px solid var(--line);'
      +'text-align:'+(i?'right':'left')+';white-space:nowrap';
    hr.appendChild(th);
  });
  tb.appendChild(hr);
  days.forEach(x=>{
    const tr=document.createElement('tr');
    const td0=document.createElement('td');
    td0.textContent=x.date;
    td0.style.cssText='padding:4px 8px;border-top:1px solid var(--line);white-space:nowrap';
    tr.appendChild(td0);
    [x.total].concat(keys.map(k=>x[k]||0)).forEach(v=>{
      const td=document.createElement('td');
      td.textContent=(v||0).toLocaleString();
      td.style.cssText='padding:4px 8px;border-top:1px solid var(--line);'
        +'text-align:right;font-variant-numeric:tabular-nums';
      tr.appendChild(td);
    });
    tb.appendChild(tr);
  });
  wrap.appendChild(tb);
  return wrap;
}
function callsChart(days, limit){
  const rows=days.slice().reverse();
  const max=Math.max(limit||0, ...rows.map(x=>x.total||0), 1);
  const W=Math.max(320, rows.length*34), H=150, PAD=22;
  const ns='http://www.w3.org/2000/svg';
  const svg=document.createElementNS(ns,'svg');
  svg.setAttribute('viewBox','0 0 '+W+' '+(H+PAD));
  svg.setAttribute('width','100%');
  svg.style.cssText='max-width:100%;height:auto;overflow:visible';
  if(limit){
    const y=H-(limit/max)*H;
    const ln=document.createElementNS(ns,'line');
    ln.setAttribute('x1',0); ln.setAttribute('x2',W);
    ln.setAttribute('y1',y); ln.setAttribute('y2',y);
    ln.setAttribute('stroke','var(--urgent)');
    ln.setAttribute('stroke-dasharray','4 3');
    svg.appendChild(ln);
    const lb=document.createElementNS(ns,'text');
    lb.setAttribute('x',2); lb.setAttribute('y',Math.max(9,y-3));
    lb.setAttribute('font-size','9'); lb.setAttribute('fill','var(--urgent)');
    lb.textContent='한도 '+limit.toLocaleString();
    svg.appendChild(lb);
  }
  rows.forEach((x,i)=>{
    const w=Math.max(6, W/rows.length-8);
    const h=Math.max(1,((x.total||0)/max)*H);
    const bx=i*(W/rows.length)+4;
    const r=document.createElementNS(ns,'rect');
    r.setAttribute('x',bx); r.setAttribute('y',H-h);
    r.setAttribute('width',w); r.setAttribute('height',h);
    r.setAttribute('rx',2); r.setAttribute('fill','var(--primary)');
    const ti=document.createElementNS(ns,'title');
    ti.textContent=x.date+' · '+(x.total||0).toLocaleString()+'회';
    r.appendChild(ti);
    svg.appendChild(r);
    const t=document.createElementNS(ns,'text');
    t.setAttribute('x',bx+w/2); t.setAttribute('y',H+13);
    t.setAttribute('font-size','9'); t.setAttribute('text-anchor','middle');
    t.setAttribute('fill','var(--muted)');
    t.textContent=String(x.date||'').slice(5);
    svg.appendChild(t);
  });
  const box=document.createElement('div');
  box.style.cssText='overflow-x:auto;padding-top:4px';
  box.appendChild(svg);
  return box;
}
async function loadCalls(){
  const box=el('homeCalls'); if(!box)return;
  try{
    const d=await (await fetch('/api/usage/calls')).json();
    box.innerHTML=''; box.className='';
    if(!d.total && !(d.history||[]).length){
      box.className='muted';
      box.textContent='아직 DART 를 부르지 않았습니다.'; return;
    }
    const sum=document.createElement('div');
    sum.style.cssText='display:flex;gap:18px;flex-wrap:wrap;font-size:13.5px;margin-bottom:8px';
    const pct=d.pct||0;
    const col=pct>=80?'var(--urgent)':(pct>=50?'var(--soon)':'inherit');
    [['오늘', d.total.toLocaleString()],
     ['한도', d.limit.toLocaleString()+(d.keys>1?(' (키 '+d.keys+'개)'):'')],
     ['쓴 비율', pct+'%']].forEach(([k,v],i)=>{
      const c=document.createElement('div');
      c.innerHTML='<span class="muted" style="font-size:12px">'+k+'</span><br>'
        +'<b style="font-size:16px'+(i===2?(';color:'+col):'')+'">'+v+'</b>';
      sum.appendChild(c);
    });
    box.appendChild(sum);
    const days=(d.history||[]).slice().reverse();
    if(!days.length){ return; }
    const head=document.createElement('div');
    head.className='row';
    head.style.cssText='gap:8px;align-items:center;margin:10px 0 6px';
    const ttl=document.createElement('span');
    ttl.style.cssText='font-size:12.5px;font-weight:600'; ttl.textContent='일별';
    head.appendChild(ttl);
    const sw=document.createElement('button');
    sw.type='button'; sw.style.cssText='margin-left:auto;font-size:12px;padding:2px 10px';
    head.appendChild(sw);
    box.appendChild(head);
    const pane=document.createElement('div');
    box.appendChild(pane);
    const draw=()=>{
      pane.innerHTML='';
      sw.textContent = CALLS_CHART ? '표로 보기' : '차트로 보기';
      if(CALLS_CHART) pane.appendChild(callsChart(days, d.limit||0));
      else pane.appendChild(callsTable(days));
    };
    sw.onclick=()=>{ CALLS_CHART=!CALLS_CHART; draw(); };
    draw();
  }catch(e){ box.className='muted'; box.textContent='호출 사용량을 읽지 못했습니다.'; }
}

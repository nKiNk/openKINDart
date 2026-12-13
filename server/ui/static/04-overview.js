async function loadUsage(){
  const box=el('homeUsage'); if(!box)return;
  try{
    const d=await (await fetch('/api/usage')).json();
    const t=d.total||{};
    box.innerHTML=''; box.className='';
    if(!t.calls){ box.className='muted'; box.textContent='AI 에이전트 사용 내역이 없습니다.'; return; }
    const sum=document.createElement('div');
    sum.style.cssText='display:flex;gap:18px;flex-wrap:wrap;font-size:13.5px;margin-bottom:8px';
    [['총 입력',fmtTok(t.input)],['총 출력',fmtTok(t.output)],
     ['입력 중 캐시 재사용',fmtTok(t.cache_read)],['캐시 기록',fmtTok(t.cache_write)],
     ['합계',fmtTok((t.input||0)+(t.output||0))],['호출',t.calls],
     ['예상 요금', t.priced ? usd(t.usd) : '일부 요금 미확인']].forEach(([k,v])=>{
      const c=document.createElement('div');
      c.innerHTML='<span class="muted" style="font-size:12px">'+k+'</span><br>'
        +'<b style="font-size:16px">'+v+'</b>';
      sum.appendChild(c);
    });
    box.appendChild(sum);
    (d.works||[]).slice(0,6).forEach(w=>{
      const r=document.createElement('div');
      r.style.cssText='display:flex;gap:10px;padding:4px 0;border-top:1px solid var(--line);font-size:12.5px';
      const nm=document.createElement('span'); nm.style.flex='1';
      nm.textContent=(w.title||WK_TITLES[w.tid]||w.tid); r.appendChild(nm);
      const md=document.createElement('span');
      md.className='muted'; md.textContent=(w.models||[]).join(', '); r.appendChild(md);
      const v=document.createElement('span');
      v.style.cssText='font-variant-numeric:tabular-nums';
      v.textContent=fmtTok(w.input)+' + '+fmtTok(w.output)+'  ('+w.calls+'회)'
        +(w.priced?('  '+usd(w.usd)):'  요금 미확인');
      r.appendChild(v);
      box.appendChild(r);
    });
    const n=document.createElement('p');
    n.className='muted'; n.style.cssText='font-size:12px;margin-top:8px';
    n.textContent=d.note||''; box.appendChild(n);
  }catch(e){ box.className='muted'; box.textContent='사용량 조회 실패: '+e.message; }
}

let WK_TITLES={};

async function loadWorkUsage(){
  const slot=el('wkUsage'); if(!slot||!WK.tid)return;
  try{
    const d=await (await fetch('/api/usage?tid='+encodeURIComponent(WK.tid))).json();
    const t=d.total||{};
    slot.textContent = t.calls
      ? ('토큰 '+fmtTok((t.input||0)+(t.output||0))+' · 호출 '+t.calls+'회')
      : '';
  }catch(e){ slot.textContent=''; }
}

async function loadHome(){
  loadUsage();
  loadCalls();
  renderSetup(el('homeSetup'), el('homeSetupCard'), false);
  const box=el('homeWorks');
  try{
    const d=await (await fetch('/api/works')).json();
    (d.works||[]).forEach(w=>{ WK_TITLES[w.tid]=w.title; });
    const live=(d.works||[]).filter(w=>['확인 필요','준비중','작성중','검증중','진행중','보류','실패'].includes(w.status));
    live.sort((a,b)=>(a.status==='확인 필요'?-1:0)-(b.status==='확인 필요'?-1:0));
    box.innerHTML='';
    if(!live.length){
      box.className='muted';
      box.innerHTML='<p>확인·진행할 작업이 없습니다.</p><button type="button" onclick="showTab(&quot;newwork&quot;)">문서 작업</button>';
    }else{
      box.className='';
      live.slice(0,8).forEach(w=>{
        const row=document.createElement('div');
        row.style.cssText='display:flex;align-items:center;gap:8px;padding:7px 2px;border-bottom:1px solid var(--line);cursor:pointer';
        const t=document.createElement('button'); t.type='button'; t.className='text-link'; t.style.cssText='flex:1;font-size:13.5px'; t.textContent=w.title||'(제목 없음)';
        const b=document.createElement('span'); b.innerHTML=badgeHtml(w.status);
        const dt=document.createElement('span'); dt.className='muted'; dt.style.fontSize='12px';
        dt.textContent=(w.created||'').slice(0,10);
        row.appendChild(t); row.appendChild(b); row.appendChild(dt);
        t.onclick=()=>{ showTab('works'); openWork(w.tid); };
        box.appendChild(row);
      });
    }
  }catch(e){ box.className='muted'; box.textContent='작업 조회 실패: '+e.message; }
}

function dueRow(x){
  const row=document.createElement('div');
  row.style.cssText='display:flex;align-items:center;gap:10px;padding:7px 2px;border-bottom:1px solid var(--line)';
  const nm=document.createElement('span');
  nm.style.cssText='flex:1;font-size:13.5px'; nm.textContent=x.name||x.event||'';
  const dt=document.createElement('span');
  dt.style.cssText='font-size:13px;font-variant-numeric:tabular-nums';
  dt.textContent=x.due||x.deadline||'';
  row.appendChild(nm); row.appendChild(dt);
  if(x.note){ const n=document.createElement('span');
    n.className='muted'; n.style.fontSize='12px'; n.textContent=x.note; row.appendChild(n); }
  return row;
}

async function saveDeadlines(list, baseDate, btn){
  return busy(btn,'추가 중…',async()=>{
    let ok=0, fail=0;
    for(const x of list){
      try{
        const r=await fetch('/api/calendar',{method:'POST',
          headers:{'Content-Type':'application/json'},
          body:JSON.stringify({date:x.deadline, title:x.name,
            note:'기준일 '+baseDate+(x.deadlineLabel?(' · '+x.deadlineLabel):''),
            source:'계산한 기한', authority:x.authority||''})});
        r.ok ? ok++ : fail++;
      }catch(e){ fail++; }
    }
    alert('일정에 '+ok+'건 추가'+(fail?(' · '+fail+'건 실패'):'')+'기한·일정 화면에서 확인하세요.');
  });
}

let CAL_Y=0, CAL_M=0;

function calToday(){ const t=new Date(); CAL_Y=t.getFullYear(); CAL_M=t.getMonth()+1; loadCalendar(); }
function calShift(n){
  if(!CAL_Y) { calToday(); return; }
  CAL_M+=n; if(CAL_M<1){CAL_M=12;CAL_Y--;} if(CAL_M>12){CAL_M=1;CAL_Y++;}
  loadCalendar();
}

async function loadCalendar(){
  if(!CAL_Y){ const t=new Date(); CAL_Y=t.getFullYear(); CAL_M=t.getMonth()+1; }
  const st=el('calSt'), box=el('calList');
  el('calTitle').textContent=CAL_Y+'년 '+CAL_M+'월';
  try{
    const d=await (await fetch('/api/calendar?year='+CAL_Y)).json();
    const items=d.items||[];
    renderCalGrid(el('calGrid'), items, CAL_Y, CAL_M);
    box.innerHTML=''; box.className='';
    if(!items.length){ box.className='muted'; box.textContent='선택한 연도에 등록된 일정이 없습니다.'; }
    items.forEach(x=>box.appendChild(calRow(x)));
    const c=d.counts||{};
    st.className='status';
    st.textContent='정기공시 '+(c['정기공시']||0)+'건 · 저장 '+(c['저장']||0)+'건';
  }catch(e){ st.className='status err'; st.textContent='조회 실패: '+e.message; }
}

function renderCalGrid(box, items, year, month){
  box.innerHTML='';
  const byDay={};
  items.forEach(x=>{
    const s=String(x.date||'');
    if(s.slice(0,4)!==String(year) || Number(s.slice(5,7))!==month) return;
    (byDay[Number(s.slice(8,10))]=byDay[Number(s.slice(8,10))]||[]).push(x);
  });
  const first=new Date(year, month-1, 1).getDay();
  const days=new Date(year, month, 0).getDate();
  const t=document.createElement('div');
  t.style.cssText='display:grid;grid-template-columns:repeat(7,1fr);gap:1px;background:var(--line);border:1px solid var(--line);border-radius:8px;overflow:hidden';
  ['일','월','화','수','목','금','토'].forEach(w=>{
    const h=document.createElement('div');
    h.style.cssText='background:var(--bg);padding:6px 8px;font-size:12px;font-weight:600;text-align:center';
    h.textContent=w; t.appendChild(h);
  });
  const today=new Date(); const todayStr=today.toISOString().slice(0,10);
  for(let i=0;i<first;i++){ const c=document.createElement('div');
    c.style.cssText='background:var(--card);min-height:78px'; t.appendChild(c); }
  for(let d=1;d<=days;d++){
    const c=document.createElement('div');
    const iso=year+'-'+String(month).padStart(2,'0')+'-'+String(d).padStart(2,'0');
    c.style.cssText='background:var(--card);min-height:78px;padding:4px 5px;font-size:12px'
      + (iso===todayStr?';outline:2px solid var(--primary);outline-offset:-2px':'');
    const n=document.createElement('div');
    n.style.cssText='font-weight:600;margin-bottom:2px';
    n.textContent=d; c.appendChild(n);
    (byDay[d]||[]).slice(0,3).forEach(x=>{
      const b=document.createElement('div');
      const fixed=x.source==='정기공시';
      b.style.cssText='border-radius:4px;padding:1px 4px;margin-bottom:2px;'
        +'white-space:nowrap;overflow:hidden;text-overflow:ellipsis;'
        +(fixed?'background:var(--urgent-bg);color:var(--urgent)':'background:var(--ok-bg);color:var(--ok)');
      b.textContent=x.title||''; b.title=(x.title||'')+(x.note?(''+x.note):'');
      c.appendChild(b);
    });
    if((byDay[d]||[]).length>3){
      const more=document.createElement('div');
      more.className='muted'; more.textContent='+'+((byDay[d].length)-3);
      c.appendChild(more);
    }
    t.appendChild(c);
  }
  box.appendChild(t);
}

function calRow(x){
  const row=document.createElement('div');
  row.style.cssText='display:flex;align-items:center;gap:10px;padding:7px 4px;border-bottom:1px solid var(--line);font-size:13px';
  const d=document.createElement('span');
  d.style.cssText='width:96px;font-variant-numeric:tabular-nums;font-weight:600';
  d.textContent=x.date||''; row.appendChild(d);
  const nm=document.createElement('span'); nm.style.flex='1'; nm.textContent=x.title||'';
  row.appendChild(nm);
  if(x.note){ const n=document.createElement('span');
    n.className='muted'; n.style.fontSize='12px'; n.textContent=x.note; row.appendChild(n); }
  const src=document.createElement('span');
  src.innerHTML=badgeHtml(x.source||''); row.appendChild(src);
  if(!x.fixed){
    const del=document.createElement('button');
    del.type='button'; del.style.cssText='font-size:12px;padding:2px 8px';
    del.textContent='삭제'; del.onclick=()=>removeCalItem(x.id, del);
    row.appendChild(del);
  }
  return row;
}

async function addCalItem(btn){
  return busy(btn,'추가 중…',async()=>{
    const st=el('calAddSt');
    const body={date:(el('calNewDate').value||'').trim(),
                title:(el('calNewTitle').value||'').trim(),
                note:(el('calNewNote').value||'').trim()};
    try{
      const r=await fetch('/api/calendar',{method:'POST',
        headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
      const j=await r.json(); if(!r.ok)throw new Error(formatErrorMsg(j.detail,r.status));
      el('calNewTitle').value=''; el('calNewNote').value='';
      st.className='status'; sayOk(st,'추가됨');
      const y=Number(String(body.date).slice(0,4));
      if(y){ CAL_Y=y; CAL_M=Number(String(body.date).slice(5,7)); }
      loadCalendar();
    }catch(e){ st.className='status err'; st.textContent=e.message; }
  });
}

async function removeCalItem(id, btn){
  return busy(btn,'삭제 중…',async()=>{
    try{
      const r=await fetch('/api/calendar/'+encodeURIComponent(id),{method:'DELETE'});
      if(!r.ok){ const j=await r.json(); throw new Error(formatErrorMsg(j.detail,r.status)); }
      loadCalendar();
    }catch(e){ alert('삭제 실패: '+e.message); }
  });
}

async function loadTodo(tid){
  const box=el('wkTodo'); if(!box)return;
  try{
    const d=await (await fetch('/api/works/'+encodeURIComponent(tid)+'/todo')).json();
    if(WK.tid===tid) renderTodo(box, d, tid);
  }catch(e){ if(WK.tid===tid) box.innerHTML=''; }
}

function renderTodo(box, d, tid){
  box.innerHTML='';
  const n=d.next||{};
  const tone={urgent:['var(--urgent-bg)','var(--urgent)'],
              soon:['var(--soon-bg)','var(--soon)'],
              ok:['var(--ok-bg)','var(--ok)'],
              info:['var(--tint)','var(--primary)']}[n.tone||'info'];
  const bar=document.createElement('div');
  bar.style.cssText='display:flex;gap:10px;align-items:center;flex-wrap:wrap;'
    +'padding:9px 13px;border-radius:8px;background:'+tone[0]+';color:'+tone[1];
  const lb=document.createElement('span');
  lb.style.cssText='font-size:12px;font-weight:700'; lb.textContent='다음 작업';
  bar.appendChild(lb);
  const tx=document.createElement('span');
  tx.style.cssText='flex:1;font-size:13.5px'; tx.textContent=n.text||'';
  bar.appendChild(tx);
  if(n.action==='upload'){
    const b=document.createElement('button');
    b.type='button'; b.style.cssText='font-size:12px;padding:3px 10px';
    b.textContent='자료 올리기';
    b.onclick=()=>{ const i=el('instFiles'); if(i)i.click(); };
    bar.appendChild(b);
  }
  if(n.action==='reconcile'){
    const b=document.createElement('button');
    b.type='button'; b.style.cssText='font-size:12px;padding:3px 10px';
    b.textContent='재대사 보기';
    b.onclick=()=>{ const r=el('recon'); if(r){r.style.display='block';
      r.scrollIntoView({behavior:'smooth',block:'center'});} };
    bar.appendChild(b);
  }
  box.appendChild(bar);

  const miss=d.missing||[];
  if(!miss.length)return;
  const card=document.createElement('div');
  card.style.cssText='margin-top:8px;border:1px solid var(--line);border-radius:8px;'
    +'padding:10px 12px;background:var(--surface)';
  const h=document.createElement('div');
  h.style.cssText='font-size:12.5px;font-weight:600;margin-bottom:6px';
  h.textContent='미처리 항목';
  card.appendChild(h);
  miss.forEach(g=>{
    const r=document.createElement('div');
    r.style.cssText='display:flex;gap:8px;align-items:center;padding:3px 0;font-size:12.5px';
    const b=document.createElement('span');
    b.innerHTML=badgeHtml(g.status_ko||''); r.appendChild(b);
    const w=document.createElement('span');
    w.style.cssText='flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap';
    w.textContent=g.where||''; r.appendChild(w);
    const c=document.createElement('span');
    c.className='muted'; c.style.fontSize='12px'; c.textContent=g.count+'칸';
    r.appendChild(c);
    if((g.cells||[]).length){
      const go=document.createElement('button');
      go.type='button'; go.style.cssText='font-size:12px;padding:2px 8px';
      go.textContent='이동';
      go.onclick=()=>{
        const id=g.cells[0].cell_id;
        const td=document.querySelector('[data-cell-id="'+id+'"]');
        if(td){ td.scrollIntoView({behavior:'smooth',block:'center'});
          td.style.outline='2px solid var(--primary)';
          setTimeout(()=>td.style.outline='',2000); }
      };
      r.appendChild(go);
    }
    card.appendChild(r);
  });
  box.appendChild(card);
  loadChecklist(box, tid);
}

async function loadChecklist(box, tid){
  try{
    const d=await (await fetch('/api/works/'+encodeURIComponent(tid)+'/checklist')).json();
    const c=document.createElement('div');
    c.style.cssText='margin-top:8px;border:1px solid var(--line);border-radius:8px;'
      +'padding:10px 12px;background:var(--surface);font-size:12.5px';
    const h=document.createElement('div');
    h.style.cssText='font-weight:600;margin-bottom:6px';
    h.textContent='준비물 명세'
      +((d.items||[]).length?('  ·  도착 '+d.arrived+' / '+d.items.length):'');
    c.appendChild(h);
    if(!(d.items||[]).length){
      const n=document.createElement('div');
      n.className='muted'; n.textContent=d.note||''; c.appendChild(n);
    }else{
      d.items.slice(0,12).forEach(it=>{
        const r=document.createElement('div');
        r.style.cssText='display:flex;gap:8px;padding:2px 0';
        const m=document.createElement('span');
        m.style.color=it.arrived?'var(--ok)':'var(--muted)';
        m.innerHTML=icon(it.arrived?'check':'circle'); r.appendChild(m);
        const nm=document.createElement('span');
        nm.style.flex='1'; nm.textContent=it.name;
        if(!it.arrived) nm.className='muted';
        r.appendChild(nm); c.appendChild(r);
      });
      const n=document.createElement('div');
      n.className='muted'; n.style.cssText='font-size:12px;margin-top:6px';
      n.textContent=d.note||''; c.appendChild(n);
    }
    box.appendChild(c);
  }catch(e){}
}

async function loadManifest(){
  if(!WK.tid)return;
  const tid=WK.tid, bar=el('fillbar'), box=el('manifest');
  try{
    const d=await (await fetch('/api/works/'+WK.tid+'/manifest')).json();
    if(tid!==WK.tid)return;
    renderFill(bar, d.summary||{}, d.note||'');
    renderManifest(box, d.items||[], d.note||'');
  }catch(e){
    if(tid!==WK.tid)return;
    if(box){ box.innerHTML=''; const p=document.createElement('div');
      p.className='muted'; p.textContent='출처 조회 실패: '+e.message; box.appendChild(p); }
  }
}

function renderFill(bar, sm, note){
  if(!bar)return;
  bar.innerHTML='';
  if(!sm.total){
    if(note){ bar.style.display='block';
      const n=document.createElement('div');
      n.className='muted'; n.style.fontSize='12.5px'; n.textContent=note;
      bar.appendChild(n); }
    else bar.style.display='none';
    return;
  }
  bar.style.display='block';
  const wrap=document.createElement('div');
  wrap.style.cssText='border:1px solid var(--line);border-radius:8px;padding:10px 12px;background:var(--card)';
  const head=document.createElement('div');
  head.style.cssText='display:flex;align-items:center;gap:10px;margin-bottom:6px';
  const t=document.createElement('span');
  t.style.cssText='font-weight:700;font-size:13px;color:var(--primary)';
  t.textContent='입력 현황';
  const num=document.createElement('span');
  num.className='muted'; num.style.fontSize='12.5px';
  num.textContent=sm.filled+'/'+sm.total+' 채움 ('+sm.percent+'%)';
  head.appendChild(t); head.appendChild(num);
  const track=document.createElement('div');
  track.style.cssText='height:6px;background:var(--tint);border-radius:4px;overflow:hidden;margin-bottom:8px';
  const fill=document.createElement('i');
  fill.style.cssText='display:block;height:100%;width:'+sm.percent+'%;background:var(--primary)';
  track.appendChild(fill);
  const chips=document.createElement('div');
  chips.style.cssText='display:flex;gap:6px;flex-wrap:wrap';
  (sm.chips||[])
   .forEach(({label,count,tone})=>{
     const n=count;
     const lab=label;
     if(!n)return;
     const c=document.createElement('span');
     const col=BADGE[tone];
     c.style.cssText='font-size:12px;color:'+col+';border:1px solid '+col+';border-radius:4px;padding:1px 6px';
     c.textContent=lab+' '+n;
     chips.appendChild(c);
   });
  wrap.appendChild(head); wrap.appendChild(track); wrap.appendChild(chips);
  if(sm.missing_top && sm.missing_top.length){
    const m=document.createElement('div');
    m.className='muted'; m.style.cssText='font-size:12px;margin-top:7px';
    m.textContent='미입력 항목: '+sm.missing_top.join(', ')
      +(sm.missing_more?(' 외 '+sm.missing_more+'건'):'');
    wrap.appendChild(m);
  }
  bar.appendChild(wrap);
}

function renderManifest(box, items, note){
  if(!box)return;
  box.innerHTML='';
  const h=document.createElement('div');
  h.style.cssText='font-weight:700;font-size:12.5px;color:var(--primary);margin-bottom:8px';
  h.textContent='출처 '+(items.length?('· '+items.length+'건'):'');
  box.appendChild(h);
  if(!items.length){
    const p=document.createElement('div');
    p.className='muted'; p.style.fontSize='12px';
    p.textContent=note||'연결된 항목이 없습니다.';
    box.appendChild(p); return;
  }
  items.forEach(it=>{
    const row=document.createElement('div');
    row.style.cssText='border-bottom:1px solid var(--line);padding:7px 2px';
    const l1=document.createElement('div');
    l1.style.cssText='display:flex;align-items:center;gap:6px';
    const nm=document.createElement('b');
    nm.style.cssText='font-size:12.5px;flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap';
    nm.textContent=it.label+(it.period?(' ('+it.period+')'):'');
    const col=BADGE[it.tone||'calm'];
    const bg=document.createElement('span');
    bg.style.cssText='font-size:12px;color:'+col+';border:1px solid '+col+';border-radius:4px;padding:0 5px;white-space:nowrap';
    bg.textContent=it.status_ko;
    l1.appendChild(nm); l1.appendChild(bg);
    row.appendChild(l1);
    const l2=document.createElement('div');
    l2.className='muted'; l2.style.cssText='font-size:12px;margin-top:2px';
    const bv=(it.backdata_value===null||it.backdata_value===undefined)?'':String(it.backdata_value);
    l2.textContent='문서 '+(it.doc_value||'(빈칸)')+(bv?(' · 정본 '+bv):'');
    row.appendChild(l2);
    if(it.cell_id){
      const go=document.createElement('button');
      go.type='button';
      go.style.cssText='font-size:12px;padding:1px 7px;margin-top:4px';
      go.textContent='셀 보기';
      go.onclick=()=>cellGo(it.cell_id);
      row.appendChild(go);
    }
    box.appendChild(row);
  });
}

function cellGo(cellId){
  const dw=el('docwrap');
  if(dw && dw.style.display==='none'){ dw.style.display='block'; }
  const node=document.querySelector('[data-cell-id="'+CSS.escape(cellId)+'"]');
  const st=el('wkDSt');
  if(!node){
    if(st){ st.className='status err';
      st.textContent='문서에서 셀을 찾지 못했습니다 · 문서를 연 뒤 다시 선택하세요.'; }
    return;
  }
  node.scrollIntoView({behavior:'smooth',block:'center'});
  const prev=node.style.background;
  node.style.transition='background .3s';
  node.style.background='var(--soon-bg)';
  setTimeout(()=>{ node.style.background=prev; }, 1700);
}

function bindInstDrop(){
  const zone=el('wkInstInput'); const inp=el('instFiles');
  if(!zone||!inp||zone.dataset.dropBound)return;
  zone.dataset.dropBound='1';
  inp.onchange=()=>uploadSources('instSrcLabel');
  const dir=el('instDir');
  if(dir) dir.onchange=()=>uploadSources('instDirLabel');
  zone.addEventListener('dragover', e=>{e.preventDefault(); zone.style.borderColor='var(--primary)';});
  zone.addEventListener('dragleave', ()=>{zone.style.borderColor='';});
  zone.addEventListener('drop', e=>{
    e.preventDefault(); zone.style.borderColor='';
    if(!e.dataTransfer.files.length)return;
    const dt=new DataTransfer();
    for(const f of e.dataTransfer.files) dt.items.add(f);
    inp.files=dt.files;
    uploadSources('instSrcLabel');
  });
  bindPaste(zone, files=>{
    const dt=new DataTransfer();
    for(const f of files) dt.items.add(f);
    inp.files=dt.files;
    const names=files.map(f=>'['+f.name+']').join(' ');
    zone.setRangeText(names+' ', zone.selectionStart, zone.selectionEnd, 'end');
    zone.dispatchEvent(new Event('input',{bubbles:true}));
    uploadSources('instSrcLabel');
  });
}

async function uploadSources(labelId){
  const tid=WK.tid;
  const inp=el(labelId==='instSrcLabel'?'instFiles'
              :(labelId==='instDirLabel'?'instDir':'srcFiles'));
  if(!inp || !inp.files.length)return;
  return busy(labelId||'srcBtnLabel','올리는 중…',async()=>{
    const st=el('wkDSt');
    st.className='status'; st.textContent='자료 올리는 중…';
    try{
      const fd=new FormData();
      const sent=Array.from(inp.files);
      for(const f of sent) fd.append('files', f, f.webkitRelativePath || f.name);
      const r=await fetch('/api/works/'+tid+'/sources',{method:'POST',body:fd});
      const d=await r.json(); if(!r.ok)throw new Error(d.detail||r.status);
      const saved=DOCUMENT_VIEWS.get(tid);
      if(saved?.[inp.id]) saved[inp.id]=saved[inp.id].filter(f=>!sent.includes(f));
      if(WK.tid!==tid||el('wkDetailCard').inert) return;
      const current=el(inp.id);
      if(current && Array.from(current.files).every(f=>sent.includes(f))) current.value='';
      sayOk(st,'자료 '+d.count+'건 추가했습니다 · AI 에이전트 참고 자료');
      openWork(tid);
    }catch(e){ if(WK.tid===tid){ st.className='status err'; st.textContent=e.message; } }
  });
}

async function runReconcile(){
  const box=el('recon'),st=el('wkDSt'),tid=WK.tid;
  st.textContent='백데이터 연결 확인 중…';
  try{
    const r=await fetch('/api/works/'+tid+'/reconcile'),d=await r.json();if(!r.ok)throw new Error(d.detail);
    if(WK.tid!==tid)return;box.replaceChildren();box.style.display='block';
    loadBackdataLinks(tid,box);
    const rows=d.results||[],failed=rows.filter(x=>x.status==='locator_fail'),gap=rows.filter(x=>x.status==='drift');
    const head=document.createElement('h4');head.textContent=!rows.length?'연결된 항목이 없습니다':failed.length?'확인 필요 '+failed.length+'건 · 불일치 '+gap.length+'건':gap.length?'불일치 '+gap.length+'건':'확인한 '+rows.length+'개 항목이 모두 일치합니다';box.appendChild(head);
    const checks=[];
    for(const x of rows){
      const item=document.createElement('details');item.open=x.status!=='match';
      const title=document.createElement('summary');title.textContent=(x.status==='match'?'일치':x.status==='drift'?'불일치':'확인 필요')+' · '+(x.label||x.field||x.manifest_id);item.appendChild(title);
      const info=document.createElement('p');info.textContent=x.status==='locator_fail'?x.reason:'문서 '+String(x.doc_value)+' ↔ 백데이터 '+String(x.backdata_value);item.appendChild(info);
      const origin=document.createElement('p');origin.className='muted';origin.textContent='백데이터: '+x.dataset+' · '+x.record_key+' · '+x.field+' · 출처: '+(Object.values(x.source||{}).filter(Boolean).join(' / ')||'출처 위치 미등록');item.appendChild(origin);
      if(x.status==='drift'){const label=document.createElement('label'),check=document.createElement('input');check.type='checkbox';check.disabled=!!x.apply_error;label.append(check,document.createTextNode('이 항목 반영'));item.appendChild(label);checks.push({check,item:x});}
      if(x.cell_id){const view=document.createElement('button');view.textContent='문서 위치 보기';view.onclick=()=>focusWorkCell(x.cell_id);item.appendChild(view);}
      const ask=document.createElement('button');ask.textContent=x.status==='locator_fail'?'AI에 연결 확인 요청':'AI에 값 설명 요청';ask.onclick=()=>prepareWorkQuestion('다음 백데이터 연결을 '+(x.status==='locator_fail'?'확인하고 필요한 조치를 설명':'원본부터 문서까지 설명')+'해 주세요.\n'+JSON.stringify(x));item.appendChild(ask);box.appendChild(item);
    }
    if(gap.length){const actions=document.createElement('div');actions.className='row';for(const [direction,label] of [['doc','백데이터 값으로 문서 수정'],['backdata','문서 값으로 백데이터 수정']]){const button=document.createElement('button');button.textContent=label;button.disabled=true;checks.forEach(({check})=>check.addEventListener('change',()=>button.disabled=!checks.some(x=>x.check.checked)));button.onclick=()=>applyRecon(checks.filter(x=>x.check.checked).map(x=>x.item),direction,button);actions.appendChild(button);}box.appendChild(actions);}
    st.textContent='';
  }catch(e){st.textContent='연결 확인 실패: '+e.message;}
}
function prepareWorkQuestion(text){const input=el('wkInstInput');if(input){input.value=(input.value.trim()?input.value.trim()+'\n\n':'')+text;input.dispatchEvent(new Event('input',{bubbles:true}));input.scrollIntoView({block:'center'});input.focus();}}
async function focusWorkCell(id){const tid=WK.tid;await renderDoc();if(WK.tid!==tid)return;const node=[...el('docview').querySelectorAll('[data-cell-id]')].find(x=>x.dataset.cellId===id);if(node){node.scrollIntoView({block:'center'});node.classList.add('work-cell-focus');setTimeout(()=>node.classList.remove('work-cell-focus'),3000);}else el('wkDSt').textContent='현재 문서에서 해당 위치를 찾지 못했습니다.';}
async function applyRecon(items,direction,btn){
  if(!confirm('선택한 '+items.length+'건을 반영합니다.\n'+items.map(x=>(x.label||x.field)+': '+String(direction==='doc'?x.doc_value:x.backdata_value)+' → '+String(direction==='doc'?x.to_doc:x.to_backdata)).join('\n')))return;
  return busy(btn,'적용 중… ('+items.length+'건)',async()=>{
  try{
    const r=await fetch('/api/works/'+WK.tid+'/reconcile-apply',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({items:items.map(x=>({manifest_id:x.manifest_id,direction:direction,review_token:x.review_token}))})});
    const d=await r.json();if(!r.ok)throw new Error(d.detail||r.status);
    sayOk(el('wkDSt'),'문서 '+d.doc_applied+'건 · 정본 '+d.backdata_applied+'건 적용');
    await runReconcile();await renderDoc();
    el('wkDSt').textContent='문서 '+d.doc_applied+'건 · 백데이터 '+d.backdata_applied+'건 반영'+(d.errors?.length?' · 확인 필요: '+d.errors.join(' / '):'');
  }catch(e){el('wkDSt').className='status err';el('wkDSt').textContent=e.message;}
  });
}

async function loadBackdataLinks(tid,box){
  const details=document.createElement('details'),title=document.createElement('summary');title.textContent='엑셀 백데이터 연결';details.appendChild(title);box.appendChild(details);
  try{
    const r=await fetch('/api/works/'+tid+'/backdata-links'),d=await r.json();if(WK.tid!==tid||!details.isConnected)return;if(!r.ok)throw new Error(d.detail||r.status);
    const info=document.createElement('p');info.textContent=d.file?(d.file+' · 소스 시트 '+d.sheets.length+'개 · 백데이터 '+d.total+'행'):'엑셀 서식 없음';details.appendChild(info);
    const sheets=document.createElement('p');sheets.className='muted';sheets.textContent=d.sheets.join(' · ');details.appendChild(sheets);
    for(const row of d.rows){const entry=document.createElement('div');entry.className='work-provenance';entry.textContent=[row.field,row.record_key,row['값'],row['소스문서'],row.status].filter(Boolean).join(' · ');details.appendChild(entry);}
    if(d.total>d.rows.length){const note=document.createElement('p');note.textContent='앞 '+d.rows.length+'행 표시 · 전체 연결은 엑셀 서식에서 확인';details.appendChild(note);}
    if(d.file){const open=document.createElement('button');open.textContent='엑셀 서식 미리보기';open.onclick=()=>openFileModal(tid,d.file,d.file,'.xlsx',0);details.appendChild(open);}
  }catch(e){const error=document.createElement('p');error.textContent='엑셀 연결 확인 실패: '+e.message;details.appendChild(error);}
}


let SETUP_TIMER=null;
async function renderSetup(box, card, always){
  if(!box) return;
  let s, su;
  try{
    [s, su]=await Promise.all([fetch('/api/settings').then(r=>r.json()), fetch('/api/settings/setup').then(r=>r.json())]);
  }catch(e){ return; }
  const c=connState(s);
  const toConn=()=>{ showTab('settings'); showSetTab('conn'); };
  const data=su.running ? {text:'받는 중',kind:'',note:(su.steps||[]).slice(-1)[0]||''}
    : su.needed ? {text:'받기 필요',kind:'wn'} : {text:'준비됨',kind:'ok'};
  const rows=[
    {name:'AI 연결', st:c.ai, go:toConn},
    {name:'DART 키', st:c.dart, go:toConn},
    {name:'기준 자료', st:data, go:()=>{ showTab('settings'); showSetTab('basic'); }},
  ];
  const blocked=rows.some(r=>r.st.kind==='wn');
  if(card) card.hidden=!always && !blocked;
  box.replaceChildren(...rows.map((r,i)=>{
    const row=document.createElement('div'); row.className='sr';
    const n=document.createElement('span'); n.className='sn'+(r.st.kind==='ok'?' ok':''); n.textContent=String(i+1);
    const t=document.createElement('span'); t.className='st-t'; t.textContent=r.name;
    if(r.st.note){ const sm=document.createElement('small'); sm.textContent=r.st.note; t.appendChild(sm); }
    const b=document.createElement('span'); b.className='cbd'+(r.st.kind==='ok'||r.st.kind==='wn'?(' '+r.st.kind):''); b.textContent=r.st.text;
    row.append(n,t,b);
    if(r.st.kind==='wn'){
      const go=document.createElement('button'); go.type='button'; go.textContent='설정하기'; go.onclick=r.go; row.appendChild(go);
    }
    return row;
  }));
  clearTimeout(SETUP_TIMER);
  if(su.running && box.isConnected && box.closest('.panel.on')) SETUP_TIMER=setTimeout(()=>renderSetup(box,card,always),4000);
}

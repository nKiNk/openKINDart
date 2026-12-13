let WORK_LIST_SEQ=0;
async function loadWorks(){
  const seq=++WORK_LIST_SEQ;
  try{
    const d=await (await fetch('/api/works?archived='+el('wkArchived').checked)).json();
    if(seq!==WORK_LIST_SEQ) return;
    (d.works||[]).forEach(w=>{ WK_TITLES[w.tid]=w.title; });
    const q=el('wkSearch').value.trim().toLocaleLowerCase();
    const status=el('wkFilter').value;
    const kind=el('wkKind').value;
    const autos=(!el('wkArchived').checked && (!kind || kind==='automation'))?await automationRows():[];
    const asks=(!el('wkArchived').checked && (!kind || kind==='ask'))?await askRows():[];
    if(seq!==WORK_LIST_SEQ) return;
    d.works=d.works.filter(w=>(!q || (w.title||'').toLocaleLowerCase().includes(q)) && (!status || w.status===status) && (!kind || (w.kind||'document')===kind));
    const rows=d.works.map(w=>({title:w.title,kind:w.kind==='research'?'리서치':'문서',status:w.status,when:w.updated||w.created||'',
      open:'openWork(this.dataset.tid)',key:w.tid,
      manage:'<button type="button" data-tid="'+esc(w.tid)+'" onclick="archiveWork(this)">'+(el('wkArchived').checked?'복원':'보관')+'</button>'}))
      .concat(autos.concat(asks).filter(a=>(!q || a.title.toLocaleLowerCase().includes(q)) && (!status || a.status===status)));
    rows.sort((a,b)=>(b.when||'').localeCompare(a.when||''));
    if(!rows.length){
      el('wkList').innerHTML='<span class="muted">표시할 작업이 없습니다. 검색 조건을 바꾸거나 새 작업을 시작하세요.</span>';
      return;
    }
    el('wkList').innerHTML='<table id="wsTaskTable"><thead><tr><th>작업</th><th>유형</th><th>상태</th><th>최근 변경</th><th>관리</th></tr></thead><tbody>'
      +rows.map(w=>'<tr><td><button type="button" class="text-link task-title" data-tid="'+esc(w.key)+'" onclick="'+w.open+'">'+esc(w.title)+'</button></td>'
        +'<td><span class="task-kind">'+esc(w.kind)+'</span></td>'
        +'<td>'+badgeHtml(w.status)+'</td><td class="task-time">'+esc((w.when||'').replace('T',' ').slice(0,16))+'</td>'
        +'<td>'+w.manage+'</td></tr>').join('')+'</tbody></table>';
  }catch(e){
    el('wkList').textContent='목록 조회 실패: '+e.message;
  }
}

const ASK_KIND={'코드 고치기':'코드 수정','자동 작업 입력 설명 분석':'설정 분석','자동 작업 시험 실행':'시험 실행','자동 작업으로 만들기':'자동 작업 만들기','코드 업로드 등록':'코드 등록'};
async function askRows(){
  try{
    const a=await (await fetch('/api/ask/log?limit=100')).json();
    return (a.items||[]).filter(x=>ASK_KIND[x.label]).map(x=>{
      const status={'완료':'완료','실패':'실패','중단':'보류','진행중':'진행중'}[x.status]||x.status;
      return {title:(x.target||'')+' · '+x.label,kind:ASK_KIND[x.label],status,when:x.ts||'',key:x.target||'',
        open:'openAutomationHistory(this.dataset.tid)',
        manage:'<a href="/api/ask/'+encodeURIComponent(x.id)+'/log" target="_blank" rel="noopener">원문 로그</a>'};
    });
  }catch(_){ return []; }
}
async function automationRows(){
  try{
    const a=await (await fetch('/api/automations')).json();
    return (a.items||[]).map(x=>{
      const last=x.last;
      const status=!last?'대기':x.running?'진행중':last.ok?'완료':(last.cancelled||(last.reason||[])[0]==='사용자 중단')?'보류':'실패';
      return {title:x.name,kind:'자동 작업',status,when:last?last.ts:'',key:x.name,
        open:'openAutomationHistory(this.dataset.tid)',
        manage:'<button type="button" data-tid="'+esc(x.name)+'" onclick="openAutomationHistory(this.dataset.tid)">실행 기록 '+(x.runs||0)+'회</button>'};
    });
  }catch(_){ return []; }
}
async function archiveWork(btn){
  try{
    await setWorkArchived(btn.dataset.tid, !el('wkArchived').checked, btn);
    if(WK.tid===btn.dataset.tid) closeWork();
    loadWorks();
  }catch(e){ el('wkListStatus').textContent=e.message; }
}
async function setWorkArchived(tid, archived, btn){
  return busy(btn, archived?'보관 중…':'복원 중…', async()=>{
    const r=await fetch('/api/works/'+encodeURIComponent(tid)+'/archive', {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({archived})});
    const d=await r.json();
    if(!r.ok) throw new Error(d.detail||'보관 상태 변경 실패');
  });
}
function newWork(){
  closeWork(false);
  showDocumentWorkspace();
  markNav('newwork'); try{ navigateUrl('?p=newwork&create=1'); }catch(e){}
  if(el('wkListCard')) el('wkListCard').style.display='none';
  el('wkCreateCard').style.display='block';
  el('wkTitle').focus();
}
const WK={tid:null};
async function uploadDoc(btn){
  return busy(btn,'등록 중…',async()=>{
    const f=el('docFile').files[0];const st=el('wkDSt');
    if(!WK.tid||!f){st.className='status err';st.textContent='문서를 선택하세요.';return;}
    st.className='status';st.textContent='등록 중…';
    const fd=new FormData();fd.append('file',f);
    try{
      const r=await fetch('/api/works/'+WK.tid+'/document',{method:'POST',body:fd});
      const d=await r.json();if(!r.ok)throw new Error(d.detail||r.status);
      sayOk(st,''+d.document+' 등록됨');openWork(WK.tid);
    }catch(e){st.className='status err';st.textContent=e.message;}
  });
}
function downloadPairedExcel(){
  if(!WK.tid)return;
  const tid=WK.tid;
  window.open('/api/works/'+tid+'/paired-excel');
  setTimeout(()=>{ if(WK.tid===tid) openWork(tid); }, 1200);
}
async function uploadPairedExcel(btn){
  return busy(btn,'문서 반영 중…',async()=>{
    const inp=el('pairedExcelInput');
    const f=inp?inp.files[0]:null;
    if(!WK.tid||!f)return;
    const st=el('wkDSt');
    st.className='status';
    st.textContent='엑셀 서식 내용을 문서에 반영 중…';
    const fd=new FormData();
    fd.append('file',f);
    try{
      const r=await fetch('/api/works/'+WK.tid+'/upload-excel',{method:'POST',body:fd});
      const d=await r.json();
      if(!r.ok)throw new Error(d.detail||r.status);
      sayOk(st,'엑셀 서식 반영 완료: '+d.document);
      if(inp)inp.value='';
      openWork(WK.tid);
    }catch(e){
      st.className='status err';
      st.textContent='반영 실패: '+e.message;
    }
  });
}
async function showAgentLogs(tid){
  if(!tid) return;
  const d=await (await fetch('/api/works/'+encodeURIComponent(tid)+'/agent-logs')).json().catch(()=>({logs:[]}));
  const logs=d.logs||[];
  el('fmTitle').textContent='실행 로그';
  el('fmMeta').textContent=logs.length? logs.length+'건' : '';
  const box=el('fmBody');
  if(!logs.length){ box.innerHTML='<p class="muted" style="padding:14px">실행 로그가 없습니다.</p>'; }
  else{
    const all=logs.map(l=>l.file).join('|'), bytes=logs.reduce((s,l)=>s+(l.size||0),0);
    box.innerHTML=(logs.length>1?'<div style="display:flex;justify-content:flex-end;padding:7px 10px;border-bottom:1px solid var(--line)">'
      +'<button type="button" data-files="'+esc(all)+'" data-bytes="'+bytes+'" style="font-size:12px;padding:2px 10px" onclick="sendWorkLogs(this)">모두 보내기</button></div>':'')
      +logs.map(l=>'<div style="display:flex;gap:10px;align-items:center;padding:7px 10px;border-bottom:1px solid var(--line);font-size:13px">'
      +'<span style="flex:1">'+esc(l.ts)+'</span><span class="muted">'+(l.size/1024).toFixed(1)+'KB</span>'
      +'<button type="button" data-tid="'+esc(tid)+'" data-log="'+esc(l.file)+'" style="font-size:12px;padding:2px 10px" onclick="openAgentLog(this)">보기</button>'
      +'<button type="button" data-files="'+esc(l.file)+'" data-bytes="'+(l.size||0)+'" style="font-size:12px;padding:2px 10px" onclick="sendWorkLogs(this)">보내기</button></div>').join('');
  }
  el('fmCopyBtn').style.display='none'; el('fmDlBtn').style.display='none';
  el('fileModal').style.display='block';
}
async function openAgentLog(btn){
  const f=btn.getAttribute('data-log');
  const tid=btn.getAttribute('data-tid');
  const d=await (await fetch('/api/works/'+encodeURIComponent(tid)+'/agent-logs?file='+encodeURIComponent(f))).json().catch(()=>null);
  if(!d||!d.ok) return;
  el('fmTitle').textContent=f;
  el('fmMeta').textContent=(d.size/1024).toFixed(1)+'KB'+(d.truncated?' · 끝부분만 표시':'');
  el('fmBody').innerHTML='<pre style="white-space:pre-wrap;font-size:12px;line-height:1.5;padding:12px;margin:0;user-select:text;-webkit-user-select:text">'+esc(d.text)+'</pre>';
}

async function loadUnits(){
  const box=el('units'); if(!box||!WK.tid) return;
  const tid=WK.tid;
  let d; try{ d=await (await fetch('/api/works/'+tid+'/units')).json(); }catch(e){ if(tid===WK.tid) box.style.display='none'; return; }
  if(tid!==WK.tid)return;
  const pts=d.kind==='ksd'?(d.points||[]).filter(p=>(p.candidates||[]).length):[];
  if(!pts.length){ box.style.display='none'; return; }
  let h='<div style="font-weight:700;font-size:13px;color:var(--primary);margin-bottom:6px">단위서식 · 본문에 삽입</div>'
    +'<div style="max-height:260px;overflow:auto">';
  pts.forEach(p=>{
    (p.candidates||[]).forEach(c=>{
      const done=(p.inserted||[]).some(x=>x.file===c.file);
      const key=p.idx+'|'+c.file;
      h+='<div class="unitrow" data-sec="'+esc(p.section)+'" style="position:relative;display:flex;gap:7px;align-items:center;padding:5px 4px;border-bottom:1px solid var(--line);font-size:12.5px;cursor:pointer" '
        +'onclick="unitGoto(this)">'
        +'<input type="checkbox" data-unit="'+esc(key)+'" '+(done?'checked disabled':'')
        +' onclick="event.stopPropagation();unitCount()" style="accent-color:var(--primary)">'
        +'<span style="flex:1;'+(done?'color:var(--muted)':'')+'">'+esc(c.name)+'</span>'
        +(done?'<span style="font-size:12px;border-radius:99px;padding:1px 7px;background:var(--ok-bg);color:var(--ok)">삽입됨</span>':'')
        +(p.note?'<div class="unittip">'+esc(p.note.slice(0,220))+(p.note.length>220?'…':'')+'</div>':'')
        +'</div>';
    });
  });
  h+='</div><div class="row" style="gap:8px;align-items:center;margin-top:8px">'
    +'<button type="button" class="pri" style="font-size:12px;padding:4px 12px" onclick="insertUnits(this)">선택 항목 삽입</button>'
    +'<span class="muted" id="unitCnt" style="font-size:12px"></span></div>'
    +'<div class="status" id="unitSt" style="font-size:12px;margin-top:5px"></div>';
  box.innerHTML=h; box.style.display='block'; unitCount();
}
function unitCount(){
  const n=[...document.querySelectorAll('[data-unit]')].filter(c=>c.checked&&!c.disabled).length;
  const s=el('unitCnt'); if(s) s.textContent=n?n+'건 선택':'';
}
function unitGoto(row){
  const section=(row&&row.getAttribute)?row.getAttribute('data-sec'):'';
  if(!section) return;
  const view=el('docview'); if(!view) return;
  const want=section.replace(/\s+/g,'');
  const hit=[...view.querySelectorAll('h1,h2,h3,h4,p,td,div')].find(
    n=>n.children.length===0&&n.textContent.replace(/\s+/g,'')===want);
  if(!hit) return;
  hit.scrollIntoView({block:'center',behavior:'smooth'});
  hit.style.transition='background .3s'; hit.style.background='var(--dart-bg)';
  setTimeout(()=>{ hit.style.background=''; }, 1600);
}
async function insertUnits(btn){
  const picked=[...document.querySelectorAll('[data-unit]')].filter(c=>c.checked&&!c.disabled)
    .map(c=>{ const [idx,file]=c.getAttribute('data-unit').split('|'); return {idx:+idx, file}; });
  const st=el('unitSt');
  if(!picked.length){ st.className='status'; st.textContent='선택된 항목이 없습니다'; return; }
  if(!confirm(UNIT_EXCEL_WARN)) return;
  st.className='status'; st.textContent='삽입 중…';
  await busy(btn, '삽입 중…', async()=>{
    try{
      const r=await fetch('/api/works/'+WK.tid+'/units/insert',{method:'POST',
        headers:{'Content-Type':'application/json'}, body:JSON.stringify({items:picked})});
      const d=await r.json(); if(!r.ok) throw new Error(d.detail||r.status);
      st.className='status ok'; st.textContent='삽입했습니다. 엑셀 서식을 다시 만들었습니다. 새로 받으세요.';
      renderDoc(); loadUnits();
    }catch(e){ st.className='status err'; st.textContent=e.message; }
  });
}

const UNIT_EXCEL_WARN='삽입하면 엑셀 서식을 다시 만듭니다. 엑셀에서 작업 중인 내용은 사라지니 미리 받아 두세요.';
function unitButton(n,fn){
  n.tabIndex=0; n.setAttribute('role','button');
  n.onclick=ev=>{ev.stopPropagation();fn();};
  n.onkeydown=ev=>{ if(ev.key==='Enter'||ev.key===' '){ev.preventDefault();ev.stopPropagation();fn();} };
}
async function bindUnitSlots(view,tid){
  const slots=[...view.querySelectorAll('.dsd-slot')], dels=[...view.querySelectorAll('.dsd-unit-del')];
  el('docPreviewControls').querySelector('.unit-bar')?.remove();
  if(!slots.length&&!dels.length) return;
  let shown=true; try{shown=localStorage.getItem('kindart.unitSlots')!=='0';}catch(_){}
  view.classList.toggle('slots-off',!shown);
  dels.forEach(n=>unitButton(n,()=>unitDelete(n,tid)));
  let d; try{ d=await (await fetch('/api/works/'+tid+'/units')).json(); }catch(e){ return; }
  if(WK.tid!==tid) return;
  const byIdx=new Map((d.points||[]).map(p=>[p.idx,p]));
  const open=[];
  slots.forEach(n=>{
    const pt=byIdx.get(+n.dataset.slot), cands=(pt&&pt.candidates)||[];
    if(!cands.length||(+n.dataset.count>0&&n.dataset.multi!=='1')){ n.classList.add('off'); return; }
    n.classList.add('on'); open.push(n);
    unitButton(n,()=>{ if(cands.length===1) unitInsert(tid,pt.idx,cands[0].file,n);
      else unitMenu(n,cands,c=>unitInsert(tid,pt.idx,c.file,n)); });
  });
  unitBar(view,open,shown);
}
function unitBar(view,open,shown){
  const host=el('docPreviewControls'); if(!host) return;
  const bar=document.createElement('div'); bar.className='ph-bar unit-bar';
  bar.innerHTML='<span>단위서식 '+open.length+'곳</span>'
    +(open.length?'<button type="button" class="ghost" data-act="next">다음 삽입 위치</button>':'')
    +'<button type="button" class="ghost" data-act="show" aria-pressed="'+shown+'">삽입 위치 표시</button>';
  let at=0;
  const show=bar.querySelector('[data-act=show]'), next=bar.querySelector('[data-act=next]');
  const setShown=on=>{ view.classList.toggle('slots-off',!on); show.setAttribute('aria-pressed',on);
    try{localStorage.setItem('kindart.unitSlots',on?'1':'0');}catch(_){} };
  show.onclick=()=>setShown(show.getAttribute('aria-pressed')!=='true');
  if(next) next.onclick=()=>{
    setShown(true);
    open.forEach(x=>x.classList.remove('here'));
    const t=open[at%open.length]; at++; t.classList.add('here');
    t.scrollIntoView({block:'center',behavior:'smooth'});
  };
  host.appendChild(bar);
}
function unitMenu(node,cands,pick){
  document.getElementById('unitMenu')?.remove();
  const m=document.createElement('div'); m.id='unitMenu'; m.className='unit-menu';
  cands.forEach(c=>{ const b=document.createElement('button'); b.type='button'; b.textContent=c.name;
    b.onclick=ev=>{ ev.stopPropagation(); m.remove(); pick(c); }; m.appendChild(b); });
  node.after(m);
  m.querySelector('button').focus();
  setTimeout(()=>document.addEventListener('click',function off(){ m.remove(); document.removeEventListener('click',off); }),0);
}
function unitFlash(idx){
  const v=el('docview'), dels=v.querySelectorAll('.dsd-unit-del[data-slot="'+idx+'"]'), d=dels[dels.length-1];
  if(!d) return;
  const nodes=[];
  for(let n=d;n&&!(n.classList.contains('dsd-unit-end')&&n.dataset.slot===d.dataset.slot&&n.dataset.k===d.dataset.k);n=n.nextElementSibling) nodes.push(n);
  nodes.forEach(n=>n.classList.add('dsd-unit-new'));
  d.scrollIntoView({block:'nearest',behavior:'smooth'});
  setTimeout(()=>nodes.forEach(n=>n.classList.remove('dsd-unit-new')),1800);
}
async function unitChange(tid,node,label,path,body,done,after){
  if(node.dataset.busy) return;
  node.dataset.busy='1';
  const st=el('wkDSt');
  await busy(node,label,async()=>{
    try{
      const r=await fetch('/api/works/'+tid+'/units/'+path,{method:'POST',
        headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
      const d=await r.json(); if(!r.ok) throw new Error(d.detail||r.status);
      if(WK.tid!==tid) return;
      await renderDoc();
      st.className='status ok'; st.textContent=done;
      if(after) after();
    }catch(e){ st.className='status err'; st.textContent=e.message; }
  });
  delete node.dataset.busy;
}
function unitInsert(tid,idx,file,node){
  unitChange(tid,node,'삽입 중…','insert',{items:[{idx,file}]},'삽입하고 엑셀 서식을 갱신했습니다.',()=>unitFlash(idx));
}
function unitDelete(node,tid){
  if(!confirm('단위서식을 삭제하시겠습니까?')) return;
  unitChange(tid,node,'삭제 중…','remove',{idx:+node.dataset.slot,k:+node.dataset.k},'삭제하고 엑셀 서식을 갱신했습니다.');
}

function documentContents(toc, view, entries, key){
  const layout=toc.parentElement,bar=layout.querySelector('.doc-toc-split');
  toc.replaceChildren();
  for(const entry of entries||[]){
    const button=document.createElement('button');button.type='button';
    button.textContent=entry.text||'';button.style.paddingLeft=(6+(entry.level||0)*10)+'px';
    button.onclick=()=>view.querySelector('#'+CSS.escape(String(entry.id)))?.scrollIntoView({block:'start',behavior:'smooth'});
    toc.appendChild(button);
  }
  if(!bar.dataset.bound){
    bindColumnSplit({grid:layout,bar,key,prop:'--doc-toc',side:()=>toc,min:88,
      max:()=>Math.max(88,Math.min(360,layout.getBoundingClientRect().width*.4))});
    bar.dataset.bound='1';
  }
}

if(typeof document!=='undefined'&&document.addEventListener)document.addEventListener('pointerdown',e=>{
  document.querySelectorAll('.doc-zoom-menu:not([hidden])').forEach(m=>{
    if(!m.parentNode.contains(e.target)){m.hidden=true;m.parentNode.querySelector('.doc-zoom-pct')?.setAttribute('aria-expanded','false');}
  });
},true);
function selectPreviewScale(select,value){
  if(value!=='fit'&&(!/^\d+$/.test(String(value))||Number(value)<25))value='100';
  if(![...select.options].some(o=>o.value===String(value))){
    const option=document.createElement('option');option.value=String(value);option.textContent=value+'%';select.appendChild(option);
  }
  select.value=String(value);
}
function stepPreviewScale(select,scale,direction){
  const units=scale*4;
  const percent=Math.max(25,(direction<0?Math.ceil(units-1e-7)-1:Math.floor(units+1e-7)+1)*25);
  if(direction<0&&percent>=scale*100)return false;
  selectPreviewScale(select,percent);return true;
}
const DOC_SCALE_BASE=.87;
function documentPreviewControls(host, view, key, fullscreenRoot){
  if(!host||!view)return;
  host.replaceChildren();host.className='doc-preview-toolbar';
  const select=document.createElement('select');
  ['fit',25,50,75,100,125,150,175,200].forEach(value=>{
    const option=document.createElement('option');option.value=String(value);option.textContent=value==='fit'?'너비 맞춤':value+'%';select.appendChild(option);
  });
  let saved=null;try{saved=localStorage.getItem(winKey('kindart.preview.'+key));}catch(_){}
  let auto=!saved,autoOption=null;
  selectPreviewScale(select,saved||'100');
  const apply=()=>{
    const page=view.querySelector('.dart-page');if(!page)return;
    const scroller=view;if(!scroller.clientWidth)return;
    const previous=Number(page.dataset.scale||1);
    const top=scroller.scrollTop/previous,left=scroller.scrollLeft/previous;
    page.style.zoom='1';page.style.width='var(--dart-page-w)';
    const rect=page.getBoundingClientRect();
    let natural=rect.width;
    for(const table of page.querySelectorAll('.dsd-table')){
      if(table.closest('.dsd-note:not([open])'))continue;
      natural=Math.max(natural,table.getBoundingClientRect().right-rect.left+58);
    }
    if(!natural||!scroller.clientWidth)return;
    page.style.width=natural+'px';
    const padding=parseFloat(getComputedStyle(scroller).paddingLeft)+parseFloat(getComputedStyle(scroller).paddingRight);
    if(auto){
      const room=scroller.clientWidth-padding-1;
      const percent=String(rect.width*DOC_SCALE_BASE>room?Math.max(50,Math.floor(room/(rect.width*DOC_SCALE_BASE)*100)):100);
      if(autoOption&&autoOption.value!==percent&&autoOption.remove)autoOption.remove();
      const known=[...select.options].some(o=>o.value===percent);
      selectPreviewScale(select,percent);
      autoOption=known?autoOption:[...select.options].find(o=>o.value===percent);
    }
    const scale=select.value==='fit'?Math.max(.1,Math.floor((scroller.clientWidth-padding-1)/natural*1000)/1000):Math.round(Number(select.value)*DOC_SCALE_BASE*100)/10000;
    page.style.zoom=String(scale);page.dataset.scale=String(scale);
    const shown=Math.round(scale/DOC_SCALE_BASE*100);
    range.value=String(zoomPos(shown));pct.textContent=shown+'%';if(typeof icon==='function')pct.insertAdjacentHTML?.('beforeend',icon('down','doc-zoom-caret'));
    for(const it of menu.children)it.setAttribute('aria-checked',String(it.dataset.v===select.value));
    scroller.scrollTop=top*scale;scroller.scrollLeft=left*scale;
    if(!auto)try{localStorage.setItem(winKey('kindart.preview.'+key),select.value);}catch(_){}
  };
  const button=(text,fn)=>{const b=document.createElement('button');b.type='button';b.textContent=text;b.onclick=fn;host.appendChild(b);return b;};
  const zoomPos=v=>Math.max(0,Math.min(100,Math.round(50+50*Math.log2(Math.max(1,v)/100))));
  const zoomPct=p=>{const v=Math.round(100*Math.pow(2,(p-50)/50)/5)*5;return Math.abs(v-100)<=4?100:v;};
  const shownPct=()=>Math.round(Number(view.querySelector('.dart-page')?.dataset.scale||DOC_SCALE_BASE)/DOC_SCALE_BASE*100);
  const choose=v=>{selectPreviewScale(select,String(v));auto=false;apply();};
  const make=(tag,cls)=>{const x=document.createElement(tag);if(cls)x.className=cls;return x;};
  const wrap=make('span','doc-zoom');
  const minus=make('button','doc-zoom-step');minus.type='button';minus.innerHTML=typeof icon==='function'?icon('minus'):'-';minus.title='축소';minus.setAttribute('aria-label','축소');
  const track=make('span','doc-zoom-track');
  const range=make('input');range.type='range';range.min='0';range.max='100';range.step='1';range.setAttribute('aria-label','문서 보기 배율');track.appendChild(range);
  const plus=make('button','doc-zoom-step');plus.type='button';plus.innerHTML=typeof icon==='function'?icon('plus'):'+';plus.title='확대';plus.setAttribute('aria-label','확대');
  const pct=make('button','doc-zoom-pct');pct.type='button';pct.setAttribute('aria-haspopup','menu');pct.setAttribute('aria-expanded','false');
  const menu=make('div','doc-zoom-menu');menu.setAttribute('role','menu');menu.hidden=true;
  const close=()=>{menu.hidden=true;pct.setAttribute('aria-expanded','false');};
  ['fit',75,100,125,150].forEach(v=>{
    const it=make('button');it.type='button';it.setAttribute('role','menuitemradio');it.dataset.v=String(v);
    it.textContent=v==='fit'?'너비 맞춤':v+'%';it.onclick=()=>{close();choose(v);};menu.appendChild(it);
  });
  pct.onclick=()=>{menu.hidden=!menu.hidden;pct.setAttribute('aria-expanded',String(!menu.hidden));};
  wrap.onkeydown=e=>{if(e.key==='Escape'&&!menu.hidden){close();pct.focus();}};
  range.oninput=()=>choose(zoomPct(Number(range.value)));
  range.ondblclick=()=>choose(100);
  minus.onclick=()=>{const v=Math.ceil(shownPct()/10)*10-10;if(v>=50)choose(v);};
  plus.onclick=()=>{const p=shownPct();if(p<200)choose(Math.min(200,Math.floor(p/10)*10+10));};
  [minus,track,plus,pct,menu].forEach(x=>wrap.appendChild(x));host.appendChild(wrap);
  if(fullscreenRoot){
    const b=button('큰 화면',async()=>{
      try{if(document.fullscreenElement===fullscreenRoot)await document.exitFullscreen();else await fullscreenRoot.requestFullscreen();}
      catch(_){b.title='이 브라우저에서는 큰 화면 보기를 지원하지 않습니다.';}
    });
    fullscreenRoot.onfullscreenchange=()=>{b.textContent=document.fullscreenElement===fullscreenRoot?'원래 화면':'큰 화면';};
  }
  const status=document.createElement('span');status.className='doc-preview-status';status.setAttribute('role','status');host.appendChild(status);
  if(typeof docFindMount==='function')docFindMount(host,view);
  if(view.previewResize)view.previewResize.disconnect();view.previewResize=new ResizeObserver(apply);view.previewResize.observe(view);
  if(view.previewToggle)view.removeEventListener('toggle',view.previewToggle,true);
  view.previewToggle=apply;view.addEventListener('toggle',apply,true);
  apply();
}

function placeholderBar(view,ph,diffTid,host){
  const n=ph&&ph.n||0;
  if(!n&&!diffTid)return;
  const bar=document.createElement('div');bar.className='ph-bar';
  bar.innerHTML=(n?'<span>빈 칸 '+n+'건</span>'
    +(ph.num?'<span class="ph-num">숫자 칸 '+ph.num+'</span>':'')
    +(ph.text?'<span class="ph-text">문구 칸 '+ph.text+'</span>':'')
    +'<button type="button" class="ghost" data-act="next">다음 빈 칸</button>':'')
    +(diffTid?'<button type="button" class="ghost" data-act="diff" aria-pressed="false">작업 전과 비교</button><span class="diff-sum"></span><button type="button" class="ghost" data-act="base">기준파일변경</button>':'');
  let at=0;
  const nextBtn=bar.querySelector('[data-act=next]');
  if(nextBtn)nextBtn.onclick=()=>{
    const all=view.querySelectorAll('.dsd-ph');if(!all.length)return;
    all.forEach(x=>x.classList.remove('dsd-ph-here'));
    const t=all[at%all.length];at++;t.classList.add('dsd-ph-here');
    t.scrollIntoView({block:'center',behavior:'smooth'});
  };
  if(host){host.appendChild(bar);}else{const page=view.querySelector('.dart-page');(page||view).prepend(bar);}
  if(diffTid)documentDiffToggle(view,bar,diffTid);
}

const DIFF_KIND_LABEL={changed:'변경',blank:'비움',filled:'채움',added:'추가'};
function documentDiffToggle(view,bar,tid){
  const btn=bar.querySelector('[data-act=diff]'),sum=bar.querySelector('.diff-sum');
  let on=false;try{on=localStorage.getItem('kindart.docDiff')==='1';}catch(_){}
  const clear=()=>{view.querySelectorAll('.dsd-diff').forEach(x=>{x.classList.remove('dsd-diff','dsd-diff-changed','dsd-diff-blank','dsd-diff-filled','dsd-diff-added');if(x.dataset.diffTitle!==undefined){x.title=x.dataset.diffTitle;delete x.dataset.diffTitle;}});sum.textContent='';};
  const paint=(d)=>{
    const mark=(elm,info)=>{if(!elm)return;elm.classList.add('dsd-diff','dsd-diff-'+info.kind);elm.dataset.diffTitle=elm.title||'';elm.title=DIFF_KIND_LABEL[info.kind]+(info.before?', 기존: '+info.before:'');};
    Object.entries(d.cells||{}).forEach(([id,info])=>mark(view.querySelector('[data-cell-id="'+id+'"]'),info));
    Object.entries(d.paras||{}).forEach(([id,info])=>mark(view.querySelector('[data-para-id="'+id+'"]'),info));
    const s=d.summary||{};
    const parts=['changed','blank','filled','added'].filter(k=>s[k]).map(k=>'<span class="diff-'+k+'">'+DIFF_KIND_LABEL[k]+' '+s[k]+'</span>');
    if(s.removed){const t=(d.removed_paras||[]).concat((d.removed_tables||[]).map(x=>'표: '+x.head)).join('\n');parts.push('<span class="diff-removed" title="'+t.replace(/"/g,'&quot;')+'">삭제 '+s.removed+'</span>');}
    sum.innerHTML=parts.join('');
    btn.title='기준 파일: '+(d.before||'');
  };
  const run=async()=>{
    clear();btn.setAttribute('aria-pressed',on?'true':'false');btn.classList.toggle('on',on);
    if(!on)return;
    try{
      const r=await fetch('/api/works/'+encodeURIComponent(tid)+'/diff');const d=await r.json();
      if(!r.ok)throw new Error(d.detail||r.status);
      paint(d);
    }catch(e){sum.textContent='비교 실패. '+e.message+'. 다시 시도하세요.';}
  };
  btn.onclick=()=>{on=!on;try{localStorage.setItem('kindart.docDiff',on?'1':'0');}catch(_){}run();};
  const baseBtn=bar.querySelector('[data-act=base]');
  const KIND_LABEL={before:'실행 전',source:'원본',snapshot:'편집 스냅샷'};
  const when=s=>s?s.slice(5,7)+'.'+s.slice(8,10)+' '+s.slice(11,16):'';
  baseBtn.onclick=async()=>{
    if(bar.querySelector('select.diff-base'))return;
    let d;
    try{const r=await fetch('/api/works/'+encodeURIComponent(tid)+'/diff/bases');d=await r.json();if(!r.ok)throw new Error(d.detail||r.status);}
    catch(e){sum.textContent='기준 파일 목록을 받지 못했습니다. 다시 시도하세요.';return;}
    const sel=document.createElement('select');sel.className='diff-base';sel.setAttribute('aria-label','비교 기준 파일');
    const opt=(v,t)=>{const o=document.createElement('option');o.value=v;o.textContent=t;sel.appendChild(o);return o;};
    opt('','기본: 실행 전 사본');
    (d.bases||[]).forEach(b=>opt(b.rel,KIND_LABEL[b.kind]+' · '+(b.kind==='source'?b.name:when(b.when))));
    sel.value=d.chosen||'';
    if(!d.chosen){const cur=(d.bases||[]).find(b=>b.rel===d.current&&b.kind!=='before');if(cur)sel.value=cur.rel;}
    const close=()=>{sel.remove();baseBtn.hidden=false;};
    sel.onchange=async()=>{
      try{const r=await fetch('/api/works/'+encodeURIComponent(tid)+'/diff/base',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({rel:sel.value})});
        const x=await r.json();if(!r.ok)throw new Error(x.detail||r.status);}
      catch(e){sum.textContent='기준 파일을 바꾸지 못했습니다. 다시 시도하세요.';close();return;}
      close();if(!on){on=true;try{localStorage.setItem('kindart.docDiff','1');}catch(_){}}run();
    };
    sel.onblur=()=>setTimeout(close,150);
    baseBtn.hidden=true;baseBtn.after(sel);sel.focus();
  };
  run();
}

async function renderDoc(){
  const st=el('wkDSt');const wrap=el('docwrap');
  if(!WK.tid)return;const tid=WK.tid;
  st.className='status';st.textContent='문서 렌더 중…';
  try{
    const r=await fetch('/api/works/'+WK.tid+'/render');
    const d=await r.json();if(!r.ok)throw new Error(d.detail||r.status);
    if(WK.tid!==tid)return;
    const saved=DOCUMENT_VIEWS.get(tid);
    const keepTop=el('docview').dataset.task===tid?el('docview').scrollTop:(saved?.docScroll||0), keepToc=el('docview').dataset.task===tid?el('doctoc').scrollTop:(saved?.tocScroll||0);
    el('docview').dataset.task=tid;
    el('docview').innerHTML='<div class="dart-page">'+d.html+'</div>';
    wrap.style.display='flex';el('cells').style.display='none';
    documentPreviewControls(el('docPreviewControls'),el('docview'),WK.tid,wrap);
    placeholderBar(el('docview'),d.placeholders,d.has_before?tid:null,el('docPreviewControls'));
    el('docview').scrollTop=keepTop;
    const toc=el('doctoc');toc.innerHTML='';
    documentContents(toc,el('docview'),d.toc,'kindart.documentToc');
    toc.scrollTop=keepToc;
    el('docview').querySelectorAll('[data-cell-id]').forEach(td=>{
      td.style.cursor='pointer';td.title='클릭하여 편집';
      td.onclick=(ev)=>{ev.stopPropagation();editCellInline(td);};
    });
    try{const bindings=await (await fetch('/api/works/'+tid+'/bindings')).json();if(WK.tid!==tid)return;WK.bound=new Set(bindings.cells||[]);}
    catch(e){if(WK.tid!==tid)return;WK.bound=new Set();}
    const uiFont="font-family:var(--ui-font);";
    el('docview').querySelectorAll('table').forEach(tb=>{
      const first=tb.querySelector('[data-cell-id]');
      if(!first) return;
      const m=String(first.getAttribute('data-cell-id')).match(/^t(\d+)-/);
      if(!m) return;
      const pfx='t'+m[1]+'-';
      const bound=[...WK.bound].some(c=>c.startsWith(pfx));
      if(tb.parentNode&&tb.parentNode.dataset&&tb.parentNode.dataset.kdWrap) return;
      const wrap=document.createElement('div');
      wrap.dataset.kdWrap='1';
      wrap.style.cssText='position:relative';
      tb.parentNode.insertBefore(wrap, tb); wrap.appendChild(tb);
      const bar=document.createElement('span');
      bar.style.cssText='position:absolute;top:-11px;right:0;z-index:5;display:none;gap:4px';
      const mkBtn=(label,fn)=>{ const b=document.createElement('button');
        b.type='button'; b.textContent=label; b.dataset.table=m[1];
        b.style.cssText=uiFont+'font-size:12px;padding:2px 9px;border:1px solid var(--line);border-radius:6px;background:#fff;margin-left:4px';
        b.onclick=function(ev){ev.stopPropagation(); fn(this);};
        bar.appendChild(b); return b; };
      if(bound){
        const tag=document.createElement('span');
        tag.textContent='공용데이터 등록됨';
        tag.style.cssText=uiFont+'font-size:12px;color:var(--ok);padding:2px 4px';
        bar.appendChild(tag);
        mkBtn('다시 등록', registerTable);
        mkBtn('공용데이터에서 제외', unregisterTable);
      }else{
        mkBtn('표를 공용데이터로 등록', registerTable);
      }
      wrap.appendChild(bar);
      wrap.onmouseenter=()=>{bar.style.display='inline-flex';};
      wrap.onmouseleave=()=>{bar.style.display='none';};
    });
    WK.docSha=d.base_sha||'';
    WK.docName=(d.document||'').replace(/\.[^.]+$/,'');
    el('docview').querySelectorAll('[data-para-id]').forEach(pe=>{
      pe.style.cursor='pointer';pe.title='클릭하여 편집';
      pe.onclick=(ev)=>{ev.stopPropagation();editParaInline(pe);};
    });
    bindUnitSlots(el('docview'),tid);
    const docStatus=el('docPreviewControls').querySelector('.doc-preview-status');if(docStatus)docStatus.textContent=d.doc_name+' · 셀 '+d.cell_count+'개';
    if(st.textContent==='문서 렌더 중…'){st.className='status';st.textContent='';}
    loadWorkUsage();
  }catch(e){if(WK.tid!==tid)return;st.className='status err';st.textContent=e.message;}
}
let WK_EDIT_CLOSE=null;
function closeOpenEditor(){
  if(WK_EDIT_CLOSE){ try{WK_EDIT_CLOSE();}catch(e){} WK_EDIT_CLOSE=null; }
}
async function editParaInline(pe){
  if(pe.querySelector('textarea'))return;
  closeOpenEditor();
  const pid=pe.getAttribute('data-para-id');
  const orig=pe.innerHTML;
  const cur=(pe.textContent||'').replace(/\s+/g,' ').trim();
  const ta=document.createElement('textarea');
  ta.value=cur; ta.rows=Math.min(8, Math.max(2, Math.ceil(cur.length/60)));
  ta.style.cssText='width:100%;font:inherit;font-size:13px;line-height:1.5;padding:4px 6px;border:1px solid var(--primary);border-radius:4px;resize:vertical';
  pe.innerHTML=''; pe.appendChild(ta); ta.focus();
  const cancel=()=>{pe.innerHTML=orig; WK_EDIT_CLOSE=null;};
  WK_EDIT_CLOSE=cancel;
  ta.onkeydown=async(ev)=>{
    if(ev.key==='Escape'){ev.preventDefault();cancel();}
    if(ev.key==='Enter'&&!ev.shiftKey){
      ev.preventDefault();
      const val=ta.value.trim();
      if(val===cur){cancel();return;}
      const st=el('wkDSt');st.className='status';st.textContent='저장 중…';
      await busy(ta,'',async()=>{
        try{
          const r=await fetch('/api/works/'+WK.tid+'/edit-para',{method:'POST',
            headers:{'Content-Type':'application/json'},
            body:JSON.stringify({para_id:pid,new_text:val,
                                 base_sha:WK.docSha||'',base_text:cur})});
          const d=await r.json();if(!r.ok)throw new Error(d.detail||r.status);
          WK.docSha=d.base_sha||'';
          sayOk(st,'문단 저장됨');
          renderDoc();openWork(WK.tid);
        }catch(e){st.className='status err';st.textContent=e.message;cancel();}
      });
    }};
  ta.onblur=()=>setTimeout(()=>{ if(!pe.contains(document.activeElement)) cancel(); },200);
}
function tableGrid(tb){
  const rows=[]; const pend=[];
  [...tb.rows].forEach(tr=>{
    const row=[]; let col=0;
    const taken=(c)=>pend.some(p=>p.col===c&&p.left>0);
    const fresh=[];
    for(const cell of tr.cells){
      while(taken(col)) col++;
      const cs=cell.colSpan||1, rs=cell.rowSpan||1;
      row.push({el:cell, col, cs});
      if(rs>1) for(let k=0;k<cs;k++) fresh.push({col:col+k, left:rs-1});
      col+=cs;
    }
    rows.push(row);
    for(const p of pend) p.left--;
    pend.push(...fresh);
    for(let i=pend.length-1;i>=0;i--) if(pend[i].left<=0) pend.splice(i,1);
  });
  return rows;
}
function tableAutoPlan(tb, tIdx){
  const grid=tableGrid(tb);
  const isHeadRow=(row)=>row.length&&row.every(c=>c.el.tagName==='TH');
  let headEnd=0;
  while(headEnd<grid.length && isHeadRow(grid[headEnd])) headEnd++;
  const fields={}, used={};
  for(let r=0;r<headEnd;r++) for(const c of grid[r]){
    const t=(c.el.textContent||'').replace(/\s+/g,'_').replace(/^_+|_+$/g,'').slice(0,30);
    if(!t||/^\d/.test(t)) continue;
    for(let k=0;k<c.cs;k++) fields[c.col+k]=t;
  }
  const doc=(WK.docName||'doc');
  const items=[];
  for(let r=headEnd;r<grid.length;r++){
    for(const c of grid[r]){
      if(c.el.tagName!=='TD'||!c.el.hasAttribute('data-cell-id')) continue;
      const val=(c.el.textContent||'').trim();
      if(!val) continue;
      let f=fields[c.col]||('c'+c.col);
      if(used[f]!==undefined&&used[f]!==c.col) f=f+'_c'+c.col;
      used[f]=c.col;
      items.push({record_key:doc+':t'+tIdx+'-r'+r, field:f, value:val,
                  cell:c.el.getAttribute('data-cell-id')});
    }
  }
  return items;
}
async function unregisterTable(btn){
  await busy(btn,'제외 중…',async()=>{
    const st=el('wkDSt');st.className='status';st.textContent='공용데이터에서 제외 중…';
    try{
      const r=await fetch('/api/works/'+WK.tid+'/backdata/unregister-batch',{method:'POST',
        headers:{'Content-Type':'application/json'},
        body:JSON.stringify({prefix:'t'+btn.dataset.table+'-'})});
      const d=await r.json();if(!r.ok)throw new Error(d.detail||r.status);
      sayOk(st,'표 t'+btn.dataset.table+' · '+d.removed+'건 제외');
      openWork(WK.tid);
    }catch(e){st.className='status err';st.textContent=e.message;}
  });
}
async function registerTable(btn){
  await busy(btn,'등록 중…',async()=>{
    const st=el('wkDSt');st.className='status';st.textContent='표 등록 중…';
    try{
      const tb=btn.closest('div').querySelector('table');
      const items=tableAutoPlan(tb, Number(btn.dataset.table));
      if(!items.length) throw new Error('등록할 값이 없습니다');
      const r=await fetch('/api/works/'+WK.tid+'/backdata/register-batch',{method:'POST',
        headers:{'Content-Type':'application/json'},
        body:JSON.stringify({items, label:'표 등록'})});
      const d=await r.json();if(!r.ok)throw new Error(d.detail||r.status);
      sayOk(st,'표 t'+btn.dataset.table+' · '+d.count+'건 등록'
        +(d.skipped?(' · '+d.skipped+'건 제외'):''));
      openWork(WK.tid);
    }catch(e){st.className='status err';st.textContent=e.message;}
  });
}
function bdAutoKeys(td, cellId){
  const doc=(WK.docName||'doc');
  const rowPart=String(cellId||'').replace(/-c\d+$/,'');
  let field='';
  try{
    const tr=td.closest('tr'), tbl=td.closest('table');
    const col=[...tr.children].indexOf(td);
    const head=tbl.querySelector('tr');
    if(head && head!==tr && head.children[col]){
      const t=(head.children[col].textContent||'').replace(/\s+/g,' ').trim();
      if(t && !/^\d/.test(t)) field=t.slice(0,30).replace(/ /g,'_');
    }
  }catch(e){}
  if(!field) field='c'+(String(cellId).match(/-c(\d+)$/)||[,'0'])[1];
  return {ds:'doc_items', key:doc+':'+rowPart, field};
}
async function editCellInline(td){
  if(document.querySelector('.kd-pop'))closeOpenEditor();
  const cellId=td.getAttribute('data-cell-id');
  const cur=(td.textContent||'').trim();

  let ctx={bound:false,base_sha:''};
  try{
    ctx=await (await fetch('/api/works/'+WK.tid+'/cell-context?cell_id='+encodeURIComponent(cellId))).json();
  }catch(e){}

  const box=document.createElement('div');
  box.className='kd-pop';
  box.tabIndex=-1;
  box.style.cssText='position:fixed;z-index:60;min-width:250px;max-width:360px;'
    +'background:#fff;border:1px solid var(--primary);border-radius:8px;'
    +'box-shadow:0 6px 18px rgba(0,0,0,.14);padding:10px 12px;'
    +"font-family:var(--ui-font);";
  const position=()=>{
    const rect=td.getBoundingClientRect();
    box.style.left=Math.max(8,Math.min(rect.left,document.documentElement.clientWidth-box.offsetWidth-8))+'px';
    box.style.top=Math.max(8,Math.min(rect.bottom+6,window.innerHeight-box.offsetHeight-8))+'px';
  };
  const inp=document.createElement('input');
  inp.type='text';inp.value=cur;
  inp.style.cssText='width:100%;font:inherit;font-size:13px;padding:5px 8px;border:1px solid var(--line);border-radius:6px';
  box.appendChild(inp);
  if(ctx.provenance){
    const source=ctx.provenance.source||{},trace=document.createElement('div');trace.className='work-provenance';
    trace.textContent='백데이터 '+(ctx.provenance.backdata_value??'')+' · '+(ctx.dataset||'')+' / '+(ctx.field||'')+'\n출처: '+(Object.values(source).filter(Boolean).join(' / ')||'출처 위치 미등록');
    const ask=document.createElement('button');ask.textContent='AI에 값 설명 요청';ask.onclick=()=>{closeOpenEditor();prepareWorkQuestion('문서 셀 '+cellId+'의 값과 백데이터 연결, 원본 출처를 설명해 주세요.\n'+JSON.stringify(ctx.provenance));};
    box.append(trace,ask);
  }


  const opt=document.createElement('label');
  opt.style.cssText='display:block;font-size:12px;color:var(--muted);margin-top:6px';
  const chk=document.createElement('input');
  chk.type='checkbox'; chk.style.cssText='margin-right:4px;vertical-align:middle';
  const reg=document.createElement('input');
  reg.type='checkbox'; reg.style.cssText='margin-right:4px;vertical-align:middle';
  const regBox=document.createElement('div');
  regBox.style.cssText='display:none;margin-top:3px';
  const tblPrefix=String(cellId).split('-r')[0]+'-';
  const tblBound=!ctx.bound && WK.bound && [...WK.bound].some(c=>c.startsWith(tblPrefix));
  if(ctx.bound){
    opt.appendChild(chk);
    opt.appendChild(document.createTextNode('공용데이터('+(ctx.dataset||'')+')도 함께 수정'));
  }else if(tblBound){
    opt.textContent='이 문서만 수정 · 표가 공용데이터로 등록됨';
  }else{
    opt.appendChild(reg);
    opt.appendChild(document.createTextNode('공용데이터로 등록'));
    const auto=bdAutoKeys(td, cellId);
    regBox.className='muted';
    regBox.style.cssText='display:none;margin-top:3px;font-size:12px;white-space:normal';
    regBox.textContent=auto.ds+' · '+auto.key+' · '+auto.field;
    regBox.dataset.ds=auto.ds; regBox.dataset.key=auto.key; regBox.dataset.field=auto.field;
    reg.onchange=()=>{ regBox.style.display=reg.checked?'block':'none'; };
  }
  box.appendChild(opt);
  box.appendChild(regBox);
  if(ctx.base_sha){
    const meta=document.createElement('div');
    meta.style.cssText='font-size:12px;color:var(--muted);margin-top:4px';
    meta.textContent='기준 문서 '+ctx.base_sha;
    box.appendChild(meta);
  }

  const hl=td.style.outline;
  td.style.outline='2px solid var(--primary)';
  document.body.appendChild(box);
  position();
  const reposition=event=>{if(!box.contains(event.target))position();};
  document.addEventListener('scroll',reposition,true);window.addEventListener('resize',position);
  inp.focus();inp.select();
  const cancel=()=>{document.removeEventListener('scroll',reposition,true);window.removeEventListener('resize',position);box.remove(); td.style.outline=hl; WK_EDIT_CLOSE=null;};
  WK_EDIT_CLOSE=cancel;
  box.addEventListener('focusout',()=>setTimeout(()=>{
    if(!box.contains(document.activeElement)) cancel();
  },200));
  inp.onkeydown=async(ev)=>{
    if(ev.key==='Escape'){ev.preventDefault();cancel();}
    if(ev.key==='Enter'){
      ev.preventDefault();
      const val=inp.value;
      if(val===cur && !reg.checked && !(ctx.bound&&chk.checked)){cancel();return;}
      const st=el('wkDSt');st.className='status';st.textContent='저장 중…';
      await busy(inp,'',async()=>{
        try{
          let d={};
          if(val!==cur || (ctx.bound&&chk.checked)){
            const r=await fetch('/api/works/'+WK.tid+'/edit',{method:'POST',headers:{'Content-Type':'application/json'},
              body:JSON.stringify({cell_id:cellId,new_value:val,
                                   base_sha:ctx.base_sha||'',
                                   also_backdata:!!(ctx.bound&&chk.checked)})});
            d=await r.json();if(!r.ok)throw new Error(d.detail||r.status);
          }
          let regNote='';
          if(reg.checked){
            const rr=await fetch('/api/works/'+WK.tid+'/backdata/register',{method:'POST',
              headers:{'Content-Type':'application/json'},
              body:JSON.stringify({dataset:regBox.dataset.ds, record_key:regBox.dataset.key,
                                   field:regBox.dataset.field, value:val,
                                   cell:cellId, source_doc:'셀 편집'})});
            const rd=await rr.json().catch(()=>({}));
            if(!rr.ok) throw new Error('저장됨 · 등록 실패: '+(rd.detail||rr.status));
            regNote=' · 공용데이터 등록됨('+regBox.dataset.ds+'.'+regBox.dataset.field+')';
          }
          cancel();
          sayOk(st,''+cellId+' 저장됨(검증 통과)'+(d.backdata_note||'')+regNote);
          renderDoc();openWork(WK.tid);
        }catch(e){st.className='status err';st.textContent=e.message;cancel();}
      });
    }};
}
async function loadCells(){
  const box=el('cells');const st=el('wkDSt');
  if(!WK.tid)return;
  st.className='status';st.textContent='셀 불러오는 중…';
  try{
    const r=await fetch('/api/works/'+WK.tid+'/cells');
    const d=await r.json();if(!r.ok)throw new Error(d.detail||r.status);
    box.innerHTML='';
    d.cells.filter(c=>c.value.trim()).slice(0,200).forEach(c=>{
      const row=document.createElement('div');
      row.className='hit';row.style.display='flex';row.style.gap='8px';row.style.alignItems='center';
      const id=document.createElement('span');id.className='muted';id.style.minWidth='90px';id.textContent=c.cell_id;
      const inp=document.createElement('input');inp.type='text';inp.value=c.value;inp.style.flex='1';
      inp.style.font='inherit';inp.style.fontSize='13.5px';inp.style.padding='5px 8px';
      inp.style.border='1px solid var(--line)';inp.style.borderRadius='6px';
      const btn=document.createElement('button');btn.textContent='저장';btn.style.fontSize='12.5px';
      btn.onclick=()=>saveCell(c.cell_id,inp.value,btn);
      row.append(id,inp,btn);box.appendChild(row);
    });
    box.style.display='block';el('docwrap').style.display='none';sayOk(st,'값 있는 셀 '+d.cells.filter(c=>c.value.trim()).length+'개');
  }catch(e){st.className='status err';st.textContent=e.message;}
}
async function saveCell(cellId,val,btn){
  return busy(btn,'저장 중…',async()=>{
    const st=el('wkDSt');
    try{
      const r=await fetch('/api/works/'+WK.tid+'/edit',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({cell_id:cellId,new_value:val})});
      const d=await r.json();if(!r.ok)throw new Error(d.detail||r.status);
      st.className='status';sayOk(st,''+cellId+' 저장됨 (검증 통과)');openWork(WK.tid);loadManifest();
    }catch(e){st.className='status err';st.textContent=e.message;}
  });
}



let LOG_ITEMS=[], LOG_KIND='all', LOG_PICK=new Set(), LOG_LOADED=false;

function logSize(n){ return n>=1048576?(n/1048576).toFixed(1)+'MB':(n/1024).toFixed(1)+'KB'; }
function logDate(t){
  const d=new Date(t*1000), p=x=>String(x).padStart(2,'0');
  return (d.getMonth()+1)+'/'+d.getDate()+' '+p(d.getHours())+':'+p(d.getMinutes());
}
function logShown(){ return LOG_ITEMS.filter(r=>LOG_KIND==='all'||r.kind===LOG_KIND); }

async function loadLogList(force){
  if(LOG_LOADED && !force) return;
  const box=el('lgList'); if(!box) return;
  const d=await (await fetch('/api/contrib/logs')).json().catch(()=>null);
  if(!d||!d.ok){ box.textContent='로그 목록을 읽지 못했습니다.'; return; }
  LOG_ITEMS=d.items||[]; LOG_LOADED=true;
  const ids=new Set(LOG_ITEMS.map(r=>r.id));
  LOG_PICK.forEach(id=>{ if(!ids.has(id)) LOG_PICK.delete(id); });
  const kinds=[['all','전체',LOG_ITEMS.length]].concat(
    Object.entries(d.kinds||{}).map(([k,v])=>[k,v,(d.counts||{})[k]||0]));
  el('lgKinds').innerHTML=kinds.map(([k,label,n])=>
    '<button type="button" class="lg-kind" aria-pressed="'+(k===LOG_KIND)+'" onclick="pickLogKind(\''+k+'\')">'
    +esc(label)+' <span>'+n+'</span></button>').join('');
  renderLogList();
}
function pickLogKind(k){ LOG_KIND=k; loadLogList(true); }

function logRowState(r){
  const run=r.running?'<span class="lg-run">실행 중</span>':'';
  if(r.sent && !r.changed) return run+'<span class="lg-sent">보냄</span>';
  return run;
}
function renderLogList(){
  const rows=logShown(), box=el('lgList');
  if(!rows.length){ box.innerHTML='<p class="muted" style="margin:8px 0">로그가 없습니다.</p>'; updateLogPick(); return; }
  box.innerHTML=rows.map(r=>'<div class="lg-row">'
    +'<input type="checkbox" data-id="'+esc(r.id)+'" '+(LOG_PICK.has(r.id)?'checked':'')+' onchange="toggleLogPick(this)" aria-label="'+esc(r.file)+'">'
    +'<span class="lg-tag">'+esc(r.kind_label)+'</span>'
    +'<span class="lg-title" title="'+esc(r.file)+'">'+esc(r.title||r.file)+'</span>'
    +'<span class="muted">'+logDate(r.mtime)+'</span>'
    +'<span class="muted lg-size">'+logSize(r.size)+'</span>'
    +logRowState(r)
    +'<button type="button" data-id="'+esc(r.id)+'" onclick="sendOneLog(this)">'+(r.sent&&!r.changed?'다시 보내기':'보내기')+'</button>'
    +'</div>').join('');
  updateLogPick();
}
function toggleLogPick(cb){
  const id=cb.getAttribute('data-id');
  if(cb.checked) LOG_PICK.add(id); else LOG_PICK.delete(id);
  updateLogPick();
}
function toggleAllLogs(cb){
  logShown().forEach(r=>{ if(cb.checked) LOG_PICK.add(r.id); else LOG_PICK.delete(r.id); });
  renderLogList();
}
function updateLogPick(){
  const shown=logShown(), n=shown.filter(r=>LOG_PICK.has(r.id)).length;
  const all=el('lgAll'); if(all){ all.checked=shown.length>0&&n===shown.length; all.indeterminate=n>0&&n<shown.length; }
  const b=el('lgSendBtn'); if(b){ b.disabled=!n; b.textContent=n?'선택한 로그 보내기 '+n:'선택한 로그 보내기'; }
}

let LGS=null;
const LGS_SHOT_MAX=12, LGS_B64_MAX=1700000;

function logSendOptions(){
  const on=id=>{const c=document.querySelector('#lgsCats input[data-cat="'+id+'"]');return c?c.checked:true;};
  return {company:on('company'), address:on('address'), words:(el('lgsWords')||{value:''}).value};
}
function openLogSend(items, st, after){
  if(!items.length) return;
  LGS={items, st:st||null, after:after||null, report:{}, cats:[], scanned:false, shots:[], seq:0};
  el('lgsCount').textContent=items.length+'건 · '+logSize(items.reduce((s,r)=>s+(r.size||0),0));
  el('lgsLogs').innerHTML=items.map((r,i)=>'<div class="lgs-log"><span class="lg-title" title="'+esc(r.id)+'">'+esc(r.title||r.id)+'</span>'
    +'<span class="muted lg-size">'+logSize(r.size||0)+'</span>'
    +'<button type="button" data-i="'+i+'" onclick="previewLogSend(this)">가린 내용 보기</button></div>').join('');
  el('lgsNote').value=''; el('lgsWords').value=''; el('lgsCats').innerHTML=''; el('lgsSt').textContent=''; el('lgsSt').className='status';
  renderLogShots();
  el('lgSendModal').style.display='flex';
  scanLogSend();
}
function closeLogSend(){
  if(LGS) LGS.shots.forEach(x=>URL.revokeObjectURL(x.url));
  LGS=null; el('lgSendModal').style.display='none';
}
async function scanLogSend(){
  if(!LGS) return;
  const my=++LGS.seq, opt=logSendOptions(), st=el('lgsScanSt'), go=el('lgsGo');
  go.disabled=true; LGS.scanned=false;
  const sum={};
  for(let i=0;i<LGS.items.length;i++){
    st.className='status'; st.textContent='점검 중 '+(i+1)+'/'+LGS.items.length;
    let d=null;
    try{
      const r=await fetch('/api/contrib/logs/scan',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({id:LGS.items[i].id, options:opt})});
      d=await r.json();
      if(!r.ok||!d.ok) throw new Error(formatErrorMsg(d.detail,'점검하지 못했습니다'));
    }catch(e){
      if(!LGS||my!==LGS.seq) return;
      st.className='status err'; st.textContent=e.message; return;
    }
    if(!LGS||my!==LGS.seq) return;
    LGS.cats=d.cats||LGS.cats;
    Object.entries(d.report||{}).forEach(([k,v])=>{
      const t=sum[k]||(sum[k]={count:0,samples:[]});
      t.count+=v.count||0;
      (v.samples||[]).forEach(x=>{ if(t.samples.length<5&&!t.samples.includes(x)) t.samples.push(x); });
    });
  }
  LGS.report=sum; LGS.scanned=true;
  st.textContent=''; go.disabled=false;
  renderLogCats(opt);
}
function renderLogCats(opt){
  const box=el('lgsCats');
  box.innerHTML=(LGS.cats||[]).filter(c=>c.id!=='word'||(LGS.report.word||{}).count).map(c=>{
    const v=LGS.report[c.id]||{count:0,samples:[]};
    const on=c.always||c.id==='word'||opt[c.id]!==false;
    const pick=(c.always||c.id==='word')
      ?'<input type="checkbox" checked disabled aria-label="'+esc(c.label)+' 가림">'
      :'<input type="checkbox" data-cat="'+c.id+'" '+(on?'checked':'')+' onchange="scanLogSend()" aria-label="'+esc(c.label)+' 가림">';
    return '<label class="lgs-cat'+(on?'':' off')+'">'+pick+'<span class="nm">'+esc(c.label)+'</span>'
      +'<span class="ct">'+(on?v.count.toLocaleString()+'곳':'그대로')+'</span>'
      +'<span class="sm">'+esc((v.samples||[]).join(' · '))+'</span></label>';
  }).join('');
}
async function previewLogSend(btn){
  const r0=LGS&&LGS.items[Number(btn.getAttribute('data-i'))]; if(!r0) return;
  return busy(btn,'여는 중…',async()=>{
    const r=await fetch('/api/contrib/logs/preview',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({id:r0.id, options:logSendOptions()})});
    if(!r.ok){ const st=el('lgsSt'); st.className='status err'; st.textContent='열지 못했습니다'; return; }
    const url=URL.createObjectURL(new Blob([await r.text()],{type:'text/plain;charset=utf-8'}));
    window.open(url,'_blank'); setTimeout(()=>URL.revokeObjectURL(url),60000);
  });
}
function readAsB64(blob){
  return new Promise((ok,no)=>{const fr=new FileReader();fr.onload=()=>ok(String(fr.result).split(',')[1]||'');fr.onerror=no;fr.readAsDataURL(blob);});
}
async function shrinkShot(file){
  if(/^image\/(png|jpeg|webp|gif)$/.test(file.type)){
    const raw=await readAsB64(file);
    if(raw.length<=LGS_B64_MAX) return {mime:file.type,b64:raw};
  }
  const bmp=await createImageBitmap(file);
  let side=2400, q=0.86;
  for(let i=0;i<8;i++){
    const k=Math.min(1,side/Math.max(bmp.width,bmp.height));
    const cv=document.createElement('canvas'); cv.width=Math.round(bmp.width*k); cv.height=Math.round(bmp.height*k);
    const cx=cv.getContext('2d'); cx.fillStyle='#fff'; cx.fillRect(0,0,cv.width,cv.height); cx.drawImage(bmp,0,0,cv.width,cv.height);
    const b64=cv.toDataURL('image/jpeg',q).split(',')[1]||'';
    if(b64.length<=LGS_B64_MAX) return {mime:'image/jpeg',b64};
    side=Math.round(side*0.8); q=Math.max(0.6,q-0.06);
  }
  throw new Error('그림이 너무 큽니다');
}
async function addLogShots(files){
  if(!LGS) return;
  const st=el('lgsSt');
  for(const f of [...files].filter(f=>/^image\//.test(f.type))){
    if(LGS.shots.length>=LGS_SHOT_MAX){ st.className='status err'; st.textContent='그림은 '+LGS_SHOT_MAX+'장까지'; break; }
    try{ const s=await shrinkShot(f); if(!LGS) return; LGS.shots.push({...s,url:URL.createObjectURL(f)}); }
    catch(e){ st.className='status err'; st.textContent=e.message||'그림을 읽지 못했습니다'; }
  }
  renderLogShots();
}
function renderLogShots(){
  const box=el('lgsShots'); box.innerHTML='';
  (LGS?LGS.shots:[]).forEach((s,i)=>{
    const d=document.createElement('div'); d.className='lgs-shot';
    const im=document.createElement('img'); im.src=s.url; im.alt='화면 그림 '+(i+1);
    const x=document.createElement('button'); x.type='button'; x.innerHTML=icon('close'); x.title='빼기'; x.setAttribute('aria-label','화면 그림 '+(i+1)+' 빼기');
    x.onclick=()=>{ URL.revokeObjectURL(s.url); LGS.shots.splice(i,1); renderLogShots(); };
    d.append(im,x); box.appendChild(d);
  });
}
document.addEventListener('paste',e=>{
  if(!LGS||el('lgSendModal').style.display==='none') return;
  const files=[...(e.clipboardData?.files||[])].filter(f=>/^image\//.test(f.type));
  if(!files.length) return;
  e.preventDefault(); addLogShots(files);
});
(()=>{
  const body=document.querySelector('#lgSendModal .lgs'); if(!body) return;
  body.addEventListener('dragover',e=>{ if(LGS){ e.preventDefault(); body.classList.add('over'); } });
  body.addEventListener('dragleave',()=>body.classList.remove('over'));
  body.addEventListener('drop',e=>{ if(!LGS) return; e.preventDefault(); body.classList.remove('over'); addLogShots(e.dataTransfer.files); });
})();

async function postLog(id, options, fb){
  const r=await fetch('/api/contrib/logs/send',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({id, options, fb})});
  const d=await r.json().catch(()=>({}));
  if(!r.ok||!d.ok){
    let m=formatErrorMsg(d.detail,'보내지 못했습니다');
    if(/모르는 fn/.test(m)) m='서버가 아직 로그를 받지 않습니다';
    throw new Error(m);
  }
  return d;
}
async function sendLogs(ids, st, options, fb){
  let ok=0, fail=0, last='';
  for(let i=0;i<ids.length;i++){
    if(st){ st.className='status'; st.textContent='보내는 중 '+(i+1)+'/'+ids.length; }
    try{ await postLog(ids[i], options, fb); ok++; LOG_PICK.delete(ids[i]); }
    catch(e){ fail++; last=e.message; if(/아직 로그를 받지/.test(last)) break; }
  }
  return {ok, fail, last};
}
function logBundle(){
  const d=new Date(), p=x=>String(x).padStart(2,'0');
  return 'fb_'+d.getFullYear()+p(d.getMonth()+1)+p(d.getDate())+p(d.getHours())+p(d.getMinutes())+p(d.getSeconds())
    +'_'+Math.random().toString(36).slice(2,8);
}
async function doLogSend(btn){
  if(!LGS||!LGS.scanned) return;
  const job=LGS, options=logSendOptions(), note=el('lgsNote').value.trim(), fb=logBundle();
  return busy(btn,'보내는 중…',async()=>{
    const st=el('lgsSt');
    const res=await sendLogs(job.items.map(r=>r.id), st, options, fb);
    let extra='';
    if(res.ok && (note||job.shots.length)){
      st.className='status'; st.textContent='의견 보내는 중';
      try{
        const r=await fetch('/api/contrib/logs/feedback',{method:'POST',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({fb, note, logs:job.items.map(r=>r.id), images:job.shots.map(s=>({mime:s.mime,b64:s.b64}))})});
        const d=await r.json().catch(()=>({}));
        if(!r.ok||!d.ok){
          let m=formatErrorMsg(d.detail,'보내지 못했습니다');
          if(/모르는 fn/.test(m)) m='서버가 아직 의견을 받지 않습니다';
          throw new Error(m);
        }
        extra=' · 의견'+(d.images?' · 그림 '+d.images+'장':'');
      }catch(e){ res.note=e.message; }
    }
    const bad=res.fail||res.note;
    const msg=(res.ok?res.ok+'건 보냄'+extra:'')+(res.fail?(res.ok?' · ':'')+res.fail+'건 실패 · '+res.last:'')
      +(res.note?' · 의견 실패 · '+res.note:'');
    if(bad){ st.className='status err'; st.textContent=msg; }
    else{
      if(job.st) sayOk(job.st, msg);
      closeLogSend();
    }
    if(job.after) await job.after();
  });
}
function sendOneLog(btn){
  const id=btn.getAttribute('data-id');
  const r=LOG_ITEMS.find(x=>x.id===id);
  if(r) openLogSend([r], el('lgSt'), ()=>loadLogList(true));
}
function sendSelectedLogs(){
  const items=LOG_ITEMS.filter(r=>LOG_PICK.has(r.id));
  openLogSend(items, el('lgSt'), async()=>{ await loadLogList(true); updateLogPick(); });
}
function sendWorkLogs(btn){
  const files=(btn.getAttribute('data-files')||'').split('|').filter(Boolean);
  if(!files.length) return;
  const bytes=Number(btn.getAttribute('data-bytes')||0);
  openLogSend(files.map(f=>({id:'logs/'+f, title:f, size:bytes/files.length})), el('fmMeta'), ()=>{ LOG_LOADED=false; });
}

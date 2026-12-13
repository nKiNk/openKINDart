const WINDOWS={on:false,split:false,stamp:{},timer:0,running:false};
if(SPLIT_WIN)document.body.classList.add('split-win');
function windowView(){
  const p=document.querySelector('.panel.on')?.dataset.panel;
  if(p==='works'&&WK.tid&&el('wkDetailCard')?.style.display!=='none')return{view:'works',tid:WK.tid,title:el('wkTitleH')?.textContent||''};
  if(p==='research'&&RS_TID&&el('rsDetailCard')?.style.display!=='none')return{view:'research',tid:RS_TID,title:el('rsTitle')?.textContent||''};
  return{view:'',tid:'',title:''};
}
async function windowPost(path,body){
  const r=await fetch('/api/window/'+path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({win:WIN,...body})});
  const d=await r.json().catch(()=>({}));
  if(!r.ok){const e=Error(d.detail||String(r.status));e.status=r.status;throw e;}
  return d;
}
function drawWindowButtons(){
  for(const box of document.querySelectorAll('.work-window-actions'))box.hidden=!WINDOWS.on||SPLIT_WIN;
  for(const b of document.querySelectorAll('[data-window-split]')){
    b.querySelector('span').textContent=WINDOWS.split?'분할 해제':'분할';
    b.setAttribute('aria-pressed',String(WINDOWS.split));
  }
  const had=document.body.classList.contains('has-split'),now=WINDOWS.split&&!SPLIT_WIN;
  document.body.classList.toggle('has-split',now);
  if(had!==now)window.dispatchEvent(new Event('resize'));
}
function windowError(message){
  const st=windowView().view==='research'?el('rsFollowSt'):el('wkDSt');
  if(st){st.className='status err';st.textContent=message;}
}
function editingDocument(){
  const a=document.activeElement;
  return !!document.querySelector('.kd-pop')||!!(a&&el('docview')?.contains(a)&&['INPUT','TEXTAREA','SELECT'].includes(a.tagName));
}
async function followWindow(f){
  if(document.querySelector('.panel.on')?.dataset.panel!==f.view)showTab(f.view);
  if(f.view==='works')await openWork(f.tid);else await openResearch(f.tid);
}
async function syncWindows(){
  if(WINDOWS.running)return;WINDOWS.running=true;
  try{
    const v=windowView(),d=await windowPost('sync',v);
    WINDOWS.on=true;
    if(SPLIT_WIN){if(d.follow&&(d.follow.tid!==v.tid||d.follow.view!==v.view))await followWindow(d.follow);}
    else WINDOWS.split=!!d.split;
    drawWindowButtons();
    if(v.view==='works'&&d.stamp){
      const old=WINDOWS.stamp[v.tid];
      if(old&&old!==d.stamp&&d.all>1&&!document.body.classList.contains('has-split')){
        if(editingDocument())return;
        await renderDoc();
      }
      WINDOWS.stamp[v.tid]=d.stamp;
    }
  }catch(e){
    if(e.status===409||e.status===404){WINDOWS.on=false;clearInterval(WINDOWS.timer);drawWindowButtons();}
  }finally{WINDOWS.running=false;}
}
async function toggleSplit(btn){
  const v=windowView();if(!v.tid)return;
  btn.disabled=true;
  try{
    if(WINDOWS.split){await windowPost('unsplit',{});WINDOWS.split=false;}
    else{await windowPost('split',v);WINDOWS.split=true;}
    drawWindowButtons();
  }catch(e){windowError(e.message);}
  finally{btn.disabled=false;}
}
async function openWorkWindow(btn){
  btn.disabled=true;
  try{await windowPost('new',{});}catch(e){windowError(e.message);}
  finally{btn.disabled=false;}
}
WINDOWS.timer=setInterval(syncWindows,1000);syncWindows();

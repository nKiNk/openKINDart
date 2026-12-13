const DOCUMENT_VIEWS=new Map(), MATERIAL_TASKS=new Map();
let DOCUMENT_LIST_SEQ=0;
function saveDocumentView(){
  if(!WK.tid||!el('wkInstInput'))return;
  const state={};
  for(const id of ['wkInstInput','wkRole','wkEng','wkMdl'])state[id]=el(id)?.value;
  state.models=Array.from(el('wkMdl')?.options||[]).map(o=>({text:o.text,value:o.value}));
  for(const id of ['instFiles','instDir'])state[id]=Array.from(el(id)?.files||[]);
  state.docScroll=el('docview').scrollTop;state.tocScroll=el('doctoc').scrollTop;
  state.sideScroll=document.querySelector('.wkside').scrollTop;
  DOCUMENT_VIEWS.set(WK.tid,state);
}
function restoreDocumentView(tid){
  const s=DOCUMENT_VIEWS.get(tid);if(!s)return;
  if(s.models?.length)el('wkMdl').replaceChildren(...s.models.map(o=>new Option(o.text,o.value)));
  for(const id of ['wkInstInput','wkRole','wkEng','wkMdl'])if(el(id)&&s[id]!=null){
    if(id==='wkMdl'&&s[id]&&![...el(id).options].some(o=>o.value===s[id]))el(id).add(new Option(s[id],s[id]));
    el(id).value=s[id];
  }
  for(const id of ['instFiles','instDir'])if(s[id]?.length){const dt=new DataTransfer();s[id].forEach(f=>dt.items.add(f));el(id).files=dt.files;}
  document.querySelector('.wkside').scrollTop=s.sideScroll||0;
}
function showDocumentWorkspace(){
  el('documentWelcome').hidden=true;
  el('documentWorkspace').hidden=false;el('wkListCard').style.display='none';
  document.querySelector('main').classList.add('wide');
  if(WK.tid){try{localStorage.setItem(winKey('kindart.documentLast'),WK.tid);}catch(_){} }
}
function openDocumentHome(){
  showDocumentWorkspace();markNav('newwork');loadDocumentList();
  if(WK.tid){el('wkDetailCard').style.display='block';el('wkCreateCard').style.display='none';return;}
  const last=ROUTE_REPLAY?null:localStorage.getItem(winKey('kindart.documentLast'));
  if(last)openWork(last);else{el('documentWelcome').hidden=false;el('wkDetailCard').style.display='none';el('wkCreateCard').style.display='none';}
}
async function loadDocumentList(){
  const seq=++DOCUMENT_LIST_SEQ,box=el('documentList');
  try{
    const r=await fetch('/api/works?archived='+el('documentArchived').checked);const d=await r.json();if(!r.ok)throw Error(d.detail||r.status);if(seq!==DOCUMENT_LIST_SEQ)return;
    const q=el('documentSearch').value.trim().toLocaleLowerCase(),status=el('documentStatus').value;
    const items=(d.works||[]).filter(w=>!['research','automation','ask'].includes(w.kind)&&(!q||(w.title||'').toLocaleLowerCase().includes(q))&&(!status||w.status===status)).sort((a,b)=>(b.updated||b.created||'').localeCompare(a.updated||a.created||''));
    box.replaceChildren();for(const w of items){
      const row=document.createElement('div');row.className='document-task';row.classList.toggle('selected',w.tid===WK.tid);
      const link=document.createElement('a');link.href='?p=works&tid='+encodeURIComponent(w.tid);link.textContent=w.title;link.setAttribute('aria-current',String(w.tid===WK.tid));link.onclick=e=>{e.preventDefault();openWork(w.tid)};
      const meta=document.createElement('div');meta.className='muted';meta.textContent=(w.status||'')+' · '+(w.updated||w.created||'').replace('T',' ').slice(5,16);
      const archive=document.createElement('button');archive.type='button';archive.textContent=el('documentArchived').checked?'복원':'보관';archive.onclick=async()=>{try{await setWorkArchived(w.tid,!el('documentArchived').checked,archive);await loadDocumentList();}catch(e){el('documentListStatus').textContent=e.message}};
      row.append(link,meta,archive);box.append(row);
    }
    if(!items.length){const note=document.createElement('p');note.className='muted';note.textContent='표시할 작업이 없습니다. 검색 조건을 바꾸거나 새 문서 작업을 시작하세요.';box.append(note);}
    el('documentListStatus').textContent='';
  }catch(e){if(seq===DOCUMENT_LIST_SEQ)el('documentListStatus').textContent='목록 조회 실패: '+e.message;}
}
function selectMaterialsTask(prefix,tid){
  const slot=el(prefix+'MaterialPreview');if(slot.dataset.task===tid)return;
  const old=slot.dataset.task;if(old){slot.firstElementChild?.previewResize?.disconnect();MATERIAL_TASKS.set(prefix+':'+old,slot.firstElementChild);}
  slot.replaceChildren();slot.dataset.task=tid;const saved=MATERIAL_TASKS.get(prefix+':'+tid);
  if(saved){slot.append(saved);saved.previewResume?.();}else{const empty=document.createElement('p');empty.className='muted';empty.textContent='자료 목록에서 보기를 선택하세요.';slot.append(empty);}
}
function workspaceFileContext(tid,rel,name,ext,size,fileUrl){
  const active=document.querySelector('.panel.on')?.dataset.panel;
  const prefix=active==='works'&&WK.tid===tid?'wk':active==='research'&&RS_TID===tid?'rs':null;
  if(!prefix||fileUrl)return null;
  const slot=el(prefix+'MaterialPreview');if(!slot)return null;
  selectMaterialsTask(prefix,tid);const host=document.createElement('section');host.className='material-view';
  const bar=document.createElement('div');bar.className='material-toolbar';const controls={};
  for(const id of ['fmTitle','fmMeta','fmCopyBtn','fmWordBtn','fmPrintBtn','fmDlBtn']){
    const n=document.createElement(id.endsWith('Btn')?'button':id==='fmTitle'?'strong':'span');
    if(id.endsWith('Btn')){n.type='button';n.textContent={fmCopyBtn:'복사',fmWordBtn:'워드',fmPrintBtn:'인쇄',fmDlBtn:'파일 받기'}[id];}else if(id==='fmMeta')n.className='muted';
    controls[id]=n;bar.append(n);
  }
  const zoom=document.createElement('div');zoom.className='material-toolbar';
  const body=document.createElement('div');body.className='fmodal-body material-content';controls.fmBody=body;
  const scroll=document.createElement('div');scroll.className='material-scroll';scroll.tabIndex=0;scroll.setAttribute('aria-label','자료 미리보기');scroll.append(body);
  host.append(bar,zoom,scroll);slot.firstElementChild?.previewResize?.disconnect();slot.replaceChildren(host);el(prefix+'Materials').open=true;
  return {host,controls,zoom,scroll,key:tid+':'+rel};
}
function finishMaterialPreview(ctx,ext){
  if(ext?.toLowerCase()==='.pdf')return;
  const content=ctx.controls.fmBody;
  const select=document.createElement('select');select.setAttribute('aria-label','자료 보기 배율');
  for(const value of ['fit',25,50,75,100,125,150,175,200])select.add(new Option(value==='fit'?'너비 맞춤':value+'%',value));
  selectPreviewScale(select,localStorage.getItem('kindart.materialZoom.'+ctx.key)||'100');
  const apply=()=>{
    const target=content.querySelector('.sheet-content')||content;
    if(!ctx.scroll.clientWidth)return;
    const oldZoom=Number(target.style.zoom||1),oldTop=ctx.scroll.scrollTop,oldLeft=ctx.scroll.scrollLeft;
    target.style.zoom='1';target.style.width='';
    const natural=Math.max(target.scrollWidth,target.getBoundingClientRect().width);
    const available=ctx.scroll.clientWidth-24;
    const ratio=select.value==='fit'?Math.min(1,available/Math.max(1,natural)):Number(select.value)/100;
    target.style.width=natural+'px';target.style.zoom=String(ratio);
    ctx.scroll.scrollTop=oldTop*ratio/oldZoom;ctx.scroll.scrollLeft=oldLeft*ratio/oldZoom;
    try{localStorage.setItem('kindart.materialZoom.'+ctx.key,select.value);}catch(_){}
  };
  const step=direction=>{const target=content.querySelector('.sheet-content')||content;if(stepPreviewScale(select,Number(target.style.zoom||1),direction))apply()};
  for(const [text,d] of [['축소',-1],['확대',1]]){const b=document.createElement('button');b.type='button';b.textContent=text;b.onclick=()=>step(d);ctx.zoom.append(b);if(d===-1)ctx.zoom.append(select)}
  select.onchange=apply;content.addEventListener('click',e=>{if(e.target.closest('.sheet-tabs'))apply()});
  if(typeof docFindMount==='function')docFindMount(ctx.zoom,ctx.scroll);
  const observer=new ResizeObserver(()=>{if(!ctx.host.isConnected){observer.disconnect();return}apply()});ctx.host.previewResize=observer;ctx.host.previewResume=()=>{observer.observe(ctx.scroll);apply()};ctx.host.previewResume();
}
function mountMaterials(prefix,grid,files){
  const dock=document.createElement('details');dock.id=prefix+'Materials';dock.className='workspace-materials';dock.open=true;
  const title=document.createElement('summary');title.textContent='자료와 산출물';
  const body=document.createElement('div');body.className='workspace-material-grid';
  files.classList.add('workspace-material-list');
  const separator=document.createElement('div');separator.className='material-column-line';separator.setAttribute('role','separator');separator.setAttribute('aria-label','자료 목록과 미리보기 폭 조절');separator.setAttribute('aria-orientation','vertical');
  const preview=document.createElement('div');preview.id=prefix+'MaterialPreview';preview.className='workspace-material-preview';
  body.append(files,separator,preview);dock.append(title,body);grid.append(dock);
  const closedKey='kindart.materialsClosed.'+prefix;
  try{if(localStorage.getItem(winKey(closedKey))==='1')dock.open=false;}catch(_){}
  const badge=document.createElement('span');badge.className='material-new';badge.hidden=true;title.append(badge);
  dock.addEventListener('toggle',()=>{try{localStorage.setItem(winKey(closedKey),dock.open?'0':'1');}catch(_){}if(dock.open)noteMaterials(prefix);});
  bindMaterialHeight(dock,body,grid,prefix);
  bindColumnSplit({grid:body,bar:separator,key:'kindart.materialSide.'+prefix,prop:'--material-side',right:()=>getComputedStyle(files).gridColumnStart==='3',side:()=>files,min:90,max:()=>body.clientWidth*.65});
}
const MATERIAL_SEEN={};
function noteMaterials(prefix,tid,files){
  const dock=el(prefix+'Materials');if(!dock)return;
  let s=MATERIAL_SEEN[prefix];
  if(files){const names=files.map(f=>f.rel_path);if(!s||s.tid!==tid){s=MATERIAL_SEEN[prefix]={tid,seen:new Set(names)};}s.latest=names;}
  if(!s)return;
  if(dock.open)s.seen=new Set(s.latest||[]);
  const n=(s.latest||[]).filter(x=>!s.seen.has(x)).length;
  const badge=dock.querySelector('.material-new');if(!badge)return;
  badge.hidden=!n;badge.textContent=n?String(n):'';
  if(n)badge.setAttribute('aria-label','신규 '+n+'건');else badge.removeAttribute('aria-label');
}
function roomFor(target,column,available){
  const t=typeof target==='function'?target():target,c=typeof column==='function'?column():column;
  if(!t||!c||!c.clientHeight)return window.innerHeight*.8;
  const kids=[...c.children].filter(k=>k.getClientRects().length);
  const cs=getComputedStyle(c);
  const content=kids.length?kids[kids.length-1].getBoundingClientRect().bottom+(parseFloat(getComputedStyle(kids[kids.length-1]).marginBottom)||0)-kids[0].getBoundingClientRect().top:0;
  const others=content+(parseFloat(cs.paddingTop)||0)+(parseFloat(cs.paddingBottom)||0)-t.getBoundingClientRect().height;
  const room=available()-others-4;
  return room>0?room:window.innerHeight*.8;
}
function bindRowSplit({bar,target,key,min=100,max,prop,below}){
  const node=()=>typeof target==='function'?target():target;
  if(!bar||!node())return;
  const maxH=()=>Math.max(min,(typeof max==='function'?max():max)||window.innerHeight*.8);
  const flip=()=>below&&below()?-1:1;
  const apply=h=>{const target=node();if(!target)return;const height=Math.round(Math.max(min,Math.min(maxH(),h)));if(prop)target.style.setProperty(prop,height+'px');else target.style.height=height+'px';target.classList.add('sized');bar.setAttribute('aria-valuenow',height);bar.setAttribute('aria-valuemin',String(min));bar.setAttribute('aria-valuemax',String(Math.round(maxH())));};
  const save=()=>{try{localStorage.setItem(winKey(key),String(Math.round(node().getBoundingClientRect().height)));}catch(_){}};
  try{const saved=Number(localStorage.getItem(winKey(key)));if(saved>=min)apply(saved);}catch(_){}
  const clamp=()=>{const t=node();if(!t||!t.isConnected){window.removeEventListener('resize',clamp);return;}if(!bar.getClientRects().length)return;const h=t.getBoundingClientRect().height;if(h>maxH()+1)apply(h);};
  window.addEventListener('resize',clamp);
  if(typeof ResizeObserver==='function')new ResizeObserver(clamp).observe(bar);
  bar.tabIndex=0;let startY,startHeight;
  const move=e=>apply(startHeight+(e.clientY-startY)*flip());
  const up=()=>{window.removeEventListener('pointermove',move);window.removeEventListener('pointerup',up);window.removeEventListener('pointercancel',up);document.body.classList.remove('resizing-rows');save();};
  bar.addEventListener('pointerdown',e=>{if(e.button!==0||!node())return;e.preventDefault();startY=e.clientY;startHeight=node().getBoundingClientRect().height;document.body.classList.add('resizing-rows');window.addEventListener('pointermove',move);window.addEventListener('pointerup',up);window.addEventListener('pointercancel',up);});
  bar.addEventListener('keydown',e=>{if(!['ArrowUp','ArrowDown'].includes(e.key)||!node())return;e.preventDefault();apply(node().getBoundingClientRect().height+(e.key==='ArrowDown'?20:-20)*flip());save();});
  bar.addEventListener('dblclick',()=>{const target=node();if(!target)return;if(prop)target.style.removeProperty(prop);else target.style.height='';target.classList.remove('sized');try{localStorage.removeItem(winKey(key));}catch(_){}});
}
function rememberInputHeight(input,key,min=150){
  if(!input)return;
  try{const saved=Number(localStorage.getItem(winKey(key)));if(saved>=min)input.style.height=saved+'px';}catch(_){}
  let last=Math.round(input.getBoundingClientRect().height);
  const observer=new ResizeObserver(()=>{if(!input.isConnected){observer.disconnect();return}const h=Math.round(input.getBoundingClientRect().height);if(!h||h===last)return;last=h;try{localStorage.setItem(winKey(key),String(h));}catch(_){}});
  observer.observe(input);
}
function fitHeight(node,minimum){
  const px=v=>parseFloat(v)||0;
  let below=px(getComputedStyle(node).marginBottom);
  for(let n=node.parentElement;n&&n!==document.documentElement;n=n.parentElement){const cs=getComputedStyle(n);below+=px(cs.paddingBottom)+px(cs.borderBottomWidth)+px(cs.marginBottom);}
  const top=node.getBoundingClientRect().top+window.scrollY;
  return Math.max(minimum,Math.floor(document.documentElement.clientHeight-top-below));
}
function bindMaterialHeight(dock,body,grid,prefix){
  const bar=document.createElement('div');bar.className='material-height-line';bar.tabIndex=0;
  bar.setAttribute('role','separator');bar.setAttribute('aria-label','자료와 산출물 높이 조절');bar.setAttribute('aria-orientation','horizontal');
  bar.title='위아래로 끌거나 방향키로 높이 조절, 두 번 누르면 기본 높이';dock.prepend(bar);
  const key='kindart.materialHeight.'+prefix;
  const maximum=()=>Math.max(100,Math.min(window.innerHeight*.7,grid.clientHeight-180));
  const apply=h=>{const height=Math.round(Math.max(100,Math.min(maximum(),h)));body.style.height=height+'px';bar.setAttribute('aria-valuenow',height);bar.setAttribute('aria-valuemin','100');bar.setAttribute('aria-valuemax',Math.round(maximum()));};
  const save=()=>{try{localStorage.setItem(winKey(key),String(body.getBoundingClientRect().height));}catch(_){}};
  try{const saved=Number(localStorage.getItem(winKey(key)));if(saved>=100)body.style.height=saved+'px';}catch(_){}
  let startY,startHeight;
  const move=e=>apply(startHeight+startY-e.clientY);
  const up=()=>{window.removeEventListener('pointermove',move);window.removeEventListener('pointerup',up);window.removeEventListener('pointercancel',up);grid.classList.remove('resizing-materials');save();};
  bar.addEventListener('pointerdown',e=>{if(e.button!==0)return;e.preventDefault();startY=e.clientY;startHeight=body.getBoundingClientRect().height;grid.classList.add('resizing-materials');window.addEventListener('pointermove',move);window.addEventListener('pointerup',up);window.addEventListener('pointercancel',up);});
  bar.addEventListener('keydown',e=>{if(!['ArrowUp','ArrowDown'].includes(e.key))return;e.preventDefault();apply(body.getBoundingClientRect().height+(e.key==='ArrowUp'?20:-20));save();});
  bar.addEventListener('dblclick',()=>{body.style.height='';try{localStorage.removeItem(winKey(key));}catch(_){}});
}
(function initDocumentWorkspace(){
  const menu=el('workToolsDialog');
  menu.addEventListener('click',e=>{if(e.target.closest('.action-group button[type=button]'))menu.close();});
  menu.addEventListener('change',e=>{if(e.target.type==='file')menu.close();});
  const wrapper=el('documentWorkspace');
  const side=document.createElement('aside');side.className='document-sidebar';side.innerHTML='<button type="button" class="pri" onclick="newWork()">＋ 새 문서 작업</button><label>작업 검색<input id="documentSearch" type="search" oninput="loadDocumentList()"></label><label>상태<select id="documentStatus" onchange="loadDocumentList()"><option value="">전체</option>'+['준비중','작성중','검증중','진행중','확인 필요','완료','보류','실패'].map(x=>'<option>'+x+'</option>').join('')+'</select></label><label><input id="documentArchived" type="checkbox" onchange="loadDocumentList()">보관함</label><p id="documentListStatus" role="status"></p><div id="documentList"></div>';
  const split=document.createElement('div');split.className='colsplit';split.id='documentListSplit';split.setAttribute('role','separator');split.setAttribute('aria-label','문서 작업 목록 폭 조절');split.setAttribute('aria-orientation','vertical');
  const main=document.createElement('div');main.className='document-work-main';
  const welcome=el('documentWelcome');
  el('wkDetailCard').before(wrapper);main.append(welcome,el('wkCreateCard'),el('wkDetailCard'));wrapper.append(side,split,main);
  for(const empty of document.querySelectorAll('.panel[data-panel=works]>.topgrid'))if(!empty.children.length)empty.remove();
  bindColumnSplit({grid:wrapper,bar:split,key:'kindart.documentList',prop:'--document-list',side:'.document-sidebar',min:170,max:420});
  bindListCollapse({grid:wrapper,bar:split,key:'kindart.documentListCollapsed',label:'작업 목록'});
  const fileList=document.createElement('div');fileList.innerHTML='<div id="wkFiles"></div><div id="wkCommon"></div>';
  const workGrid=document.querySelector('.wkgrid');
  mountMaterials('wk',workGrid,fileList);
  const sizeWork=()=>{
    if(!workGrid.getClientRects().length)return;
    workGrid.style.setProperty('--work-height',fitHeight(workGrid,420)+'px');
  };
  const workSize=new ResizeObserver(sizeWork);workSize.observe(el('wkDetailCard'));
  for(const child of el('wkDetailCard').children)if(child!==workGrid)workSize.observe(child);
  window.addEventListener('resize',sizeWork);
  sizeWork();
  const rsCols=document.querySelector('.research-columns');
  const rsFiles=el('rsFilesOut');rsFiles.closest('details').remove();mountMaterials('rs',rsCols,rsFiles);
  const sizeResearch=()=>{
    if(!rsCols.getClientRects().length)return;
    rsCols.style.setProperty('--research-height',fitHeight(rsCols,480)+'px');
  };
  const researchSize=new ResizeObserver(sizeResearch);
  for(const node of [el('rsDetailCard'),...el('rsDetailCard').children,el('rsWelcome'),el('rsComposeCard')])if(node&&node!==rsCols)researchSize.observe(node);
  window.addEventListener('resize',sizeResearch);
  sizeResearch();
})();

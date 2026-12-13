const FIND={bar:null,input:null,count:null,ranges:[],at:-1,query:''};
function findInAppWindow(){return !!window.pywebview;}
function findBar(){
  if(FIND.bar)return FIND.bar;
  const bar=document.createElement('div');bar.className='find-bar';bar.hidden=true;bar.setAttribute('role','search');
  const input=document.createElement('input');input.type='search';input.placeholder='찾기';input.setAttribute('aria-label','찾기');
  const count=document.createElement('span');count.className='find-count';count.setAttribute('aria-live','polite');
  const button=(text,label,fn)=>{const b=document.createElement('button');b.type='button';b.textContent=text;b.setAttribute('aria-label',label);b.title=label;b.onclick=fn;return b;};
  bar.append(input,count,button('↑','이전',()=>findStep(-1)),button('↓','다음',()=>findStep(1)),button('×','닫기',findClose));
  input.addEventListener('input',()=>findRun(input.value));
  input.addEventListener('keydown',e=>{
    if(e.key==='Enter'){e.preventDefault();findStep(e.shiftKey?-1:1);}
    else if(e.key==='Escape'){e.preventDefault();findClose();}
  });
  document.body.append(bar);
  FIND.bar=bar;FIND.input=input;FIND.count=count;
  return bar;
}
function findTextNodes(){
  const out=[];
  const walker=document.createTreeWalker(document.body,4,{acceptNode(node){
    if(!node.nodeValue.trim())return 2;
    const p=node.parentElement;
    if(!p||p.closest('script,style,textarea,select,.find-bar,.doc-find-panel,[hidden]'))return 2;
    if(!p.getClientRects().length)return 2;
    return 1;
  }});
  for(let n=walker.nextNode();n;n=walker.nextNode())out.push(n);
  return out;
}
function findRun(query){
  FIND.query=query;FIND.ranges=[];FIND.at=-1;
  const q=query.trim().toLocaleLowerCase();
  if(q){
    for(const node of findTextNodes()){
      const text=node.nodeValue.toLocaleLowerCase();let i=text.indexOf(q);
      while(i>=0){const r=document.createRange();r.setStart(node,i);r.setEnd(node,i+q.length);FIND.ranges.push(r);i=text.indexOf(q,i+q.length);}
    }
  }
  FIND.at=FIND.ranges.findIndex(r=>r.getBoundingClientRect().bottom>=0);
  if(FIND.at<0&&FIND.ranges.length)FIND.at=0;
  findPaint();
}
function findStep(d){
  if(!FIND.ranges.length||FIND.ranges.some(r=>!r.startContainer.isConnected)){const at=FIND.at;findRun(FIND.input.value);if(FIND.ranges.length&&at>=0)FIND.at=Math.min(at,FIND.ranges.length-1);}
  if(!FIND.ranges.length){findPaint();return;}
  FIND.at=(FIND.at+d+FIND.ranges.length)%FIND.ranges.length;
  findPaint();
}
function findPaint(){
  const n=FIND.ranges.length,cur=FIND.ranges[FIND.at];
  FIND.count.textContent=FIND.query.trim()?(n?(FIND.at+1)+'/'+n:'0/0'):'';
  FIND.bar.classList.toggle('none',!!FIND.query.trim()&&!n);
  if(window.CSS&&CSS.highlights&&typeof Highlight==='function'){
    CSS.highlights.set('kindart-find',new Highlight(...FIND.ranges));
    if(cur)CSS.highlights.set('kindart-find-now',new Highlight(cur));else CSS.highlights.delete('kindart-find-now');
  }else if(cur){const s=getSelection();s.removeAllRanges();s.addRange(cur);}
  if(cur){
    const host=cur.startContainer.parentElement;
    for(let d=host&&host.closest('details:not([open])');d;d=d.parentElement&&d.parentElement.closest('details:not([open])'))d.open=true;
    const box=cur.getBoundingClientRect();
    if(box.top<60||box.bottom>window.innerHeight-20)host.scrollIntoView({block:'center'});
  }
}
function findOpen(){
  const bar=findBar();bar.hidden=false;
  const picked=String(getSelection()||'').trim();
  if(picked&&picked.length<80&&!picked.includes('\n')){FIND.input.value=picked;findRun(picked);}
  FIND.input.focus();FIND.input.select();
}
function findClose(){
  if(!FIND.bar)return;
  FIND.bar.hidden=true;FIND.ranges=[];FIND.at=-1;
  if(window.CSS&&CSS.highlights){CSS.highlights.delete('kindart-find');CSS.highlights.delete('kindart-find-now');}
}
document.addEventListener('keydown',e=>{
  const mod=e.ctrlKey||e.metaKey,key=(e.key||'').toLowerCase();
  const findKey=mod&&e.ctrlKey!==e.metaKey&&!e.altKey&&key==='f';
  const doc=findKey&&typeof docFindTarget==='function'?docFindTarget():null;
  if(doc){e.preventDefault();docFindOpen(doc);return;}
  if(!findInAppWindow())return;
  if(findKey){e.preventDefault();findOpen();return;}
  if(!FIND.bar||FIND.bar.hidden)return;
  if(key==='f3'||(mod&&key==='g')){e.preventDefault();findStep(e.shiftKey?-1:1);}
  else if(key==='escape'&&document.activeElement!==FIND.input){findClose();}
},true);

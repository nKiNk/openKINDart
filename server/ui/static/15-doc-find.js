const DOCFIND={owner:new WeakMap(),last:null,active:null,
  skip:'script,style,textarea,select,button,input,.doc-find,.doc-find-panel,.ph-bar,.unit-bar,.dsd-unit-del,[hidden]',
  block:'p,td,th,li,h1,h2,h3,h4,h5,h6,summary,caption,pre,div,section,nav,article'};
function docFindOptions(){
  let o={};try{o=JSON.parse(localStorage.getItem('kindart.docFind.opts')||'{}')||{};}catch(_){}
  return {space:o.space!==false,cased:!!o.cased,word:!!o.word};
}
function docFindMount(host,view){
  if(!host||!view)return;
  let ctx=host.docFind;
  if(!ctx||ctx.view!==view){
    if(ctx&&ctx.panel)ctx.panel.remove();
    ctx={host,view,query:'',hits:[],at:-1,opts:docFindOptions(),stale:false};
    host.docFind=ctx;
    const box=document.createElement('span');box.className='doc-find';box.setAttribute('role','search');
    const input=document.createElement('input');input.type='search';input.placeholder='찾기';input.setAttribute('aria-label','문서에서 찾기');
    const count=document.createElement('span');count.className='find-count';count.setAttribute('aria-live','polite');
    const button=(text,label,fn)=>{const b=document.createElement('button');b.type='button';b.textContent=text;b.title=label;b.setAttribute('aria-label',label);b.onclick=fn;return b;};
    box.append(input,count,button('↑','이전',()=>docFindStep(ctx,-1)),button('↓','다음',()=>docFindStep(ctx,1)),button('×','닫기',()=>docFindClear(ctx)));
    let timer=0;
    input.addEventListener('input',()=>{clearTimeout(timer);timer=setTimeout(()=>docFindRun(ctx,input.value),120);});
    input.addEventListener('keydown',e=>{
      if(e.key==='Enter'){e.preventDefault();clearTimeout(timer);if(input.value!==ctx.query)docFindRun(ctx,input.value);else docFindStep(ctx,e.shiftKey?-1:1);}
      else if(e.key==='Escape'){e.preventDefault();e.stopPropagation();docFindClear(ctx);}
    });
    const panel=document.createElement('div');panel.className='doc-find-panel';panel.hidden=true;
    const opts=document.createElement('div');opts.className='doc-find-opts';
    const total=document.createElement('span');total.className='doc-find-total';
    opts.append(total);
    for(const [key,text] of [['space','공백문자 무시'],['cased','대소문자 구분'],['word','모든 단어일치']]){
      const label=document.createElement('label');const c=document.createElement('input');c.type='checkbox';c.checked=ctx.opts[key];
      c.onchange=()=>{ctx.opts[key]=c.checked;try{localStorage.setItem('kindart.docFind.opts',JSON.stringify(ctx.opts));}catch(_){}docFindRun(ctx,ctx.query);};
      label.append(c,' '+text);opts.append(label);
    }
    const list=document.createElement('div');list.className='doc-find-list';list.setAttribute('role','listbox');list.setAttribute('aria-label','찾은 줄');
    panel.append(opts,list);
    Object.assign(ctx,{box,input,count,panel,total,list});
    new MutationObserver(()=>{if(!ctx.query||ctx.painting)return;clearTimeout(ctx.redo);ctx.redo=setTimeout(()=>{if(ctx.view.isConnected)docFindRun(ctx,ctx.query,true);},250);})
      .observe(view,{childList:true,subtree:true,characterData:true});
  }
  const status=host.querySelector(':scope>.doc-preview-status');
  if(status)host.insertBefore(ctx.box,status);else host.appendChild(ctx.box);
  if(ctx.panel.parentNode!==host.parentNode||ctx.panel.previousSibling!==host)host.after(ctx.panel);
  for(const n of [host,view,ctx.panel])DOCFIND.owner.set(n,ctx);
  if(ctx.query)docFindRun(ctx,ctx.query,true);
}
function docFindGroups(view){
  const groups=[],seen=new Map();let cur=null,where='';
  const visible=p=>{
    if(seen.has(p))return seen.get(p);
    const ok=!p.closest(DOCFIND.skip)&&(!!p.closest('details:not([open])')||p.getClientRects().length>0);
    seen.set(p,ok);return ok;
  };
  const walker=document.createTreeWalker(view,4,{acceptNode(n){const p=n.parentElement;return p&&visible(p)?1:2;}});
  for(let n=walker.nextNode();n;n=walker.nextNode()){
    const p=n.parentElement,title=p.closest('.dsd-title');
    if(title)where=title.textContent.replace(/\s+/g,' ').trim();
    const block=p.closest(DOCFIND.block)||view;
    if(!cur||cur.block!==block){cur={block,where,nodes:[],offs:[],raw:''};groups.push(cur);}
    const t=n.nodeValue;
    for(let k=0;k<t.length;k++){cur.nodes.push(n);cur.offs.push(k);}
    cur.raw+=t;
  }
  return groups;
}
function docFindNorm(text,opts){
  const chars=[],idx=[];
  for(let i=0;i<text.length;i++){
    let c=text[i];
    if(opts.space&&/\s/.test(c))continue;
    if(/\s/.test(c))c=' ';
    else if(!opts.cased){const l=c.toLowerCase();if(l.length===1)c=l;}
    chars.push(c);idx.push(i);
  }
  return {text:chars.join(''),idx};
}
function docFindRun(ctx,query,keep){
  const prev=ctx.at;
  ctx.query=query;ctx.hits=[];ctx.at=-1;
  const q=docFindNorm(query.trim(),ctx.opts).text;
  if(q){
    const wordChar=c=>!!c&&/[\p{L}\p{N}]/u.test(c);
    for(const g of docFindGroups(ctx.view)){
      const norm=docFindNorm(g.raw,ctx.opts);
      for(let i=norm.text.indexOf(q);i>=0;i=norm.text.indexOf(q,i+q.length)){
        const a=norm.idx[i],b=norm.idx[i+q.length-1];
        if(ctx.opts.word&&(wordChar(g.raw[a-1])||wordChar(g.raw[b+1])))continue;
        const r=document.createRange();r.setStart(g.nodes[a],g.offs[a]);r.setEnd(g.nodes[b],g.offs[b]+1);
        ctx.hits.push({range:r,where:g.where,raw:g.raw,a,b});
      }
    }
  }
  if(ctx.hits.length)ctx.at=keep&&prev>=0?Math.min(prev,ctx.hits.length-1):Math.max(0,ctx.hits.findIndex(h=>h.range.getBoundingClientRect().bottom>=ctx.view.getBoundingClientRect().top));
  docFindList(ctx);docFindPaint(ctx,!keep);
}
function docFindList(ctx){
  const has=!!ctx.query.trim();
  ctx.panel.hidden=!has;
  ctx.total.textContent='찾은 문자열 수 : '+ctx.hits.length;
  const rows=[];
  ctx.hits.slice(0,500).forEach((h,i)=>{
    const row=document.createElement('div');row.className='doc-find-row';row.setAttribute('role','option');
    const where=document.createElement('span');where.className='where';where.textContent=h.where;
    const line=document.createElement('span');line.className='line';
    const from=Math.max(0,h.a-24),before=h.raw.slice(from,h.a),after=h.raw.slice(h.b+1,h.b+61);
    const mark=document.createElement('mark');mark.textContent=h.raw.slice(h.a,h.b+1).replace(/\s+/g,' ');
    line.append((from>0?'…':'')+before.replace(/\s+/g,' ').trimStart(),mark,after.replace(/\s+/g,' '));
    if(h.where)row.append(where);row.append(line);
    row.onclick=()=>{ctx.at=i;docFindPaint(ctx,true);};
    rows.push(row);
  });
  ctx.list.replaceChildren(...rows);
}
function docFindStep(ctx,d){
  if(ctx.hits.some(h=>!h.range.startContainer.isConnected))docFindRun(ctx,ctx.input.value,true);
  else if(ctx.input.value!==ctx.query)docFindRun(ctx,ctx.input.value);
  if(!ctx.hits.length)return;
  ctx.at=(ctx.at+d+ctx.hits.length)%ctx.hits.length;
  docFindPaint(ctx,true);
}
function docFindPaint(ctx,move){
  const n=ctx.hits.length,hit=ctx.hits[ctx.at],has=!!ctx.query.trim();
  ctx.count.textContent=has?(n?(ctx.at+1)+'/'+n:'0/0'):'';
  ctx.box.classList.toggle('none',has&&!n);
  ctx.list.querySelectorAll('.doc-find-row.on').forEach(r=>{r.classList.remove('on');r.removeAttribute('aria-selected');});
  const row=ctx.list.children[ctx.at];
  if(row){row.classList.add('on');row.setAttribute('aria-selected','true');
    const top=row.offsetTop-ctx.list.offsetTop;
    if(top<ctx.list.scrollTop||top+row.offsetHeight>ctx.list.scrollTop+ctx.list.clientHeight)ctx.list.scrollTop=top-ctx.list.clientHeight/2;}
  DOCFIND.active=ctx;
  if(window.CSS&&CSS.highlights&&typeof Highlight==='function'){
    CSS.highlights.set('kindart-docfind',new Highlight(...ctx.hits.map(h=>h.range)));
    if(hit)CSS.highlights.set('kindart-docfind-now',new Highlight(hit.range));else CSS.highlights.delete('kindart-docfind-now');
  }
  if(!hit||!move)return;
  ctx.painting=true;
  const host=hit.range.startContainer.parentElement;
  for(let d=host&&host.closest('details:not([open])');d;d=d.parentElement&&d.parentElement.closest('details:not([open])'))d.open=true;
  setTimeout(()=>{ctx.painting=false;},0);
  if(!(window.CSS&&CSS.highlights)){const s=getSelection();s.removeAllRanges();s.addRange(hit.range);}
  const v=ctx.view,box=hit.range.getBoundingClientRect(),frame=v.getBoundingClientRect();
  if(v.scrollHeight>v.clientHeight||v.scrollWidth>v.clientWidth){
    if(box.top<frame.top+8||box.bottom>frame.bottom-8)v.scrollTop+=box.top-frame.top-v.clientHeight/2;
    if(box.left<frame.left||box.right>frame.right)v.scrollLeft+=box.left-frame.left-v.clientWidth/3;
  }else if(host)host.scrollIntoView({block:'center'});
}
function docFindClear(ctx){
  ctx.input.value='';ctx.query='';ctx.hits=[];ctx.at=-1;
  docFindList(ctx);docFindPaint(ctx,false);
  if(window.CSS&&CSS.highlights){CSS.highlights.delete('kindart-docfind');CSS.highlights.delete('kindart-docfind-now');}
}
function docFindOpen(ctx){
  const picked=String(getSelection()||'').trim();
  if(picked&&picked.length<80&&!picked.includes('\n')){ctx.input.value=picked;docFindRun(ctx,picked);}
  ctx.input.focus();ctx.input.select();
}
function docFindTarget(){
  const c=DOCFIND.last;
  return c&&c.view.isConnected&&c.view.getClientRects().length?c:null;
}
document.addEventListener('pointerdown',e=>{
  let n=e.target instanceof Element?e.target:null,c=null;
  for(;n&&!c;n=n.parentElement)c=DOCFIND.owner.get(n)||null;
  DOCFIND.last=c;
},true);

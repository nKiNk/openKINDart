async function sendResearch(btn){
  askNotifyPermission();
  return guard('research', ()=>busy(btn,'접수 중…',async()=>{
    const q=el('rsQ').value.trim();const st=el('rsSt');
    if(!q){st.className='status err';st.textContent='질문을 입력하세요.';return;}
    st.className='status';st.textContent='접수 중…';
    const fd=new FormData();fd.append('question',q);
    const pk=pickEngine('rs'); fd.append('engine',pk.engine); fd.append('model',pk.model);
    for(const f of el('rsFiles').files)fd.append('files',f);
    try{
      const r=await fetch('/api/research',{method:'POST',body:fd});
      const d=await r.json();if(!r.ok)throw new Error(d.detail||r.status);
      el('rsQ').value='';clearFiles(el('rsFiles'));
      sayOk(st,'접수 완료 · 리서치를 진행 중입니다 (아래 목록에서 실시간 업데이트).');
      await openResearch(d.tid); loadResearch();
    }catch(e){st.className='status err';st.textContent=e.message;}
  }));
}
function formatBytes(bytes){
  if(!bytes||bytes===0)return '0 B';
  const k=1024, sizes=['B','KB','MB','GB'];
  const i=Math.floor(Math.log(bytes)/Math.log(k));
  return parseFloat((bytes/Math.pow(k,i)).toFixed(1))+' '+sizes[i];
}

const MD_INLINE_TAGS=/&lt;(\/?)(b|i|u|em|strong|code|br|sub|sup)\s*\/?&gt;/gi;

const LAW_LONG_NAMES=['자본시장과 금융투자업에 관한 법률','주식회사 등의 외부감사에 관한 법률','독점규제 및 공정거래에 관한 법률',
  '금융회사의 지배구조에 관한 법률','상속세 및 증여세법','채무자 회생 및 파산에 관한 법률','주식ㆍ사채 등의 전자등록에 관한 법률',
  '주식·사채 등의 전자등록에 관한 법률','국제조세조정에 관한 법률','근로자퇴직급여 보장법','개인정보 보호법',
  '금융소비자 보호에 관한 법률','하도급거래 공정화에 관한 법률','특정경제범죄 가중처벌 등에 관한 법률',
  '벤처기업육성에 관한 특별법','기업 활력 제고를 위한 특별법','정보통신망 이용촉진 및 정보보호 등에 관한 법률',
  '대규모유통업에서의 거래 공정화에 관한 법률','약관의 규제에 관한 법률','전자금융거래법','유가증권시장 공시규정']
  .filter(n=>!/규정$/.test(n)).sort((a,b)=>b.length-a.length)
  .map(n=>({name:n,re:new RegExp('(?:^|[^가-힣A-Za-z0-9])('+[...n.replace(/\s+/g,'')].map(c=>c.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')).join('\\s*')+')$')}));
const LAW_NOT_NAMES=new Set(['방법','불법','위법','적법','합법','편법','입법','사법','기법','용법','문법','해법','수법','요법','처방법','세법','회사법','노동법','공법','사법','국제법','현행법','관련법','해당법','특별법','일반법','상위법','하위법','구법','신법','개정법']);
const LAW_ARTICLE=/제\d+조(?:의\d+)?(?:\s?제\d+항)?(?:\s?제\d+호)?(?:\s?[가-하]목)?/g;
function lawNameBefore(pre,ctx,jo){
  let t=pre.replace(/\s+$/,''), suffix='', cut=t.length;
  const sm=/(?:^|[^가-힣])(시행령|시행규칙)$/.exec(t);
  if(sm){ suffix=' '+sm[1]; t=t.slice(0,t.length-sm[1].length).replace(/\s+$/,''); }
  const done=(base,startInPre)=>({name:base+suffix,base,back:pre.length-startInPre});
  if(t.endsWith('」')){
    const i=t.lastIndexOf('「');
    if(i>=0&&t.length-i<=62&&!/규정|기준|세칙|정관/.test(t.slice(i))) return done(t.slice(i+1,-1).trim(),i);
    return null;
  }
  for(const k of LAW_LONG_NAMES){ const m=k.re.exec(t); if(m) return done(k.name,t.length-m[1].length); }
  const same=/(?:^|[^가-힣])(같은\s?법|동법|이\s?법|법)$/.exec(t);
  if(same) return ctx.base?done(ctx.base,t.length-same[1].length):null;
  const tok=/(?:^|[^가-힣A-Za-z0-9·ㆍ])([가-힣A-Za-z0-9·ㆍ]{1,30}(?:법률|법))$/.exec(t);
  if(tok&&!LAW_NOT_NAMES.has(tok[1])) return done(tok[1],t.length-tok[1].length);
  if(suffix) return ctx.base?done(ctx.base,t.length+ (pre.replace(/\s+$/,'').length-t.length-suffix.trim().length)):null;
  if(!ctx.law) return null;
  const bare=name=>({name,base:ctx.base,back:0,bare:true});
  const linked=t===''||/[(（,·ㆍ→\/~\[]$/.test(t)||/(?:^|\s)(?:및|또는|내지|과|와)$/.test(t);
  if(!linked) return null;
  if(ctx.seen&&ctx.seen[jo]) return bare(ctx.seen[jo]);
  if(/[조항호목]\s*(?:[,·ㆍ→]|및|또는|내지|과|와)$/.test(t)) return bare(ctx.law);
  return ctx.law===ctx.base?bare(ctx.base):null;
}
function lawUrl(name,article){
  const jo=/^제\d+조(?:의\d+)?/.exec(article)[0];
  return 'https://www.law.go.kr/'+encodeURIComponent('법령')+'/'+encodeURIComponent(name.replace(/\s+/g,''))+'/'+encodeURIComponent(jo);
}
function lawLinkSpans(text,ctx,carry){
  const out=[]; LAW_ARTICLE.lastIndex=0; let m;
  while((m=LAW_ARTICLE.exec(text))){
    const jo=/^제\d+조(?:의\d+)?/.exec(m[0])[0];
    const got=lawNameBefore((carry||'')+text.slice(0,m.index),ctx,jo);
    if(!got) continue;
    if(!got.bare){ ctx.law=got.name; ctx.base=got.base; (ctx.seen=ctx.seen||{})[jo]=got.name; }
    const start=Math.max(out.length?out[out.length-1].end:0, m.index-Math.min(got.back,m.index));
    out.push({start,end:m.index+m[0].length,url:lawUrl(got.name,m[0]),name:got.name});
  }
  return out;
}
function linkLawRefs(html){
  if(!html||!/제\d+조/.test(html)||typeof document==='undefined') return html;
  const box=document.createElement('template'); box.innerHTML=html;
  const walker=document.createTreeWalker(box.content,4), nodes=[];
  while(walker.nextNode()) nodes.push(walker.currentNode);
  const ctx={law:'',base:''}; let carry='';
  for(const node of nodes){
    const text=node.nodeValue;
    if(node.parentElement&&node.parentElement.closest('a,code,pre')){ carry=(carry+text).slice(-80); continue; }
    const spans=lawLinkSpans(text,ctx,carry);
    carry=(carry+text).slice(-80);
    if(!spans.length) continue;
    const frag=document.createDocumentFragment(); let at=0;
    for(const sp of spans){
      if(sp.start>at) frag.appendChild(document.createTextNode(text.slice(at,sp.start)));
      const a=document.createElement('a');
      a.href=sp.url; a.target='_blank'; a.rel='noopener noreferrer'; a.className='law-ref';
      a.title=sp.name+' · 국가법령정보센터'; a.textContent=text.slice(sp.start,sp.end);
      frag.appendChild(a); at=sp.end;
    }
    if(at<text.length) frag.appendChild(document.createTextNode(text.slice(at)));
    node.replaceWith(frag);
  }
  return box.innerHTML;
}
function renderMarkdown(md, ctx){ return linkLawRefs(renderMarkdownRaw(md, ctx)); }
function mdImage(alt, path, ctx){
  const p=String(path).replace(/\\/g,'/');
  if(!ctx||!ctx.tid||/^[a-z][a-z0-9+.-]*:|^\/|^~/i.test(p)||p.split('/').includes('..')) return '['+alt+']';
  const rel=((ctx.dir?ctx.dir.replace(/\/+$/,'')+'/':'')+p).split('/').filter(s=>s&&s!=='.').map(encodeURIComponent).join('/');
  return '<img class="md-figure" loading="lazy" alt="'+alt+'" src="/api/works/'+encodeURIComponent(ctx.tid)+'/files/'+rel+'">';
}
function renderMarkdownRaw(md, ctx){
  if(!md)return '';
  const sourceMark='\n\n## 근거 원문\n\n';
  const sourceAt=md.indexOf(sourceMark);
  if(sourceAt>=0 && /<a id="source-[a-f0-9]+-\d+"><\/a>/.test(md.slice(sourceAt))){
    const count=(md.slice(sourceAt).match(/<a id="source-[a-f0-9]+-\d+"><\/a>/g)||[]).length;
    return renderMarkdownRaw(md.slice(0,sourceAt),ctx)+'<details class="answer-sources"><summary>근거 원문 · '+count+'개</summary>'+renderMarkdownRaw(md.slice(sourceAt+sourceMark.length),ctx)+'</details>';
  }
  let h=esc(md);
  h=h.replace(/&lt;a id=(?:&quot;|")(source-[a-f0-9]+-\d+)(?:&quot;|")&gt;&lt;\/a&gt;/g,'<a id="$1"></a>');
  h=h.replace(/\[([^\]\n]+)\]\(#(source-[a-f0-9]+-\d+)\)/g,'<a href="#$2">$1</a>');
  h=h.replace(MD_INLINE_TAGS, (m, slash, tag) => '<' + slash + tag.toLowerCase() + '>');
  h=h.replace(/```([\s\S]*?)```/g, (m, c) => '<pre><code>' + c.trim() + '</code></pre>');
  h=h.replace(/!\[([^\]\n]*)\]\(([^)\n]+)\)/g, (m, alt, path) => mdImage(alt, path.replace(/&amp;/g,'&'), ctx));
  h=h.replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s<>]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
  h=h.replace(/^#### (.*$)/gim, '<h5 style="font-size:14px;margin:12px 0 6px;color:var(--primary)">$1</h5>');
  h=h.replace(/^### (.*$)/gim, '<h4 style="font-size:15px;margin:14px 0 6px;color:var(--primary)">$1</h4>');
  h=h.replace(/^## (.*$)/gim, '<h3 style="font-size:17px;margin:16px 0 8px;color:var(--primary);border-bottom:1px solid var(--line);padding-bottom:4px">$1</h3>');
  h=h.replace(/^# (.*$)/gim, '<h2 style="font-size:19px;margin:18px 0 10px;color:var(--primary);border-bottom:2px solid var(--primary);padding-bottom:6px">$1</h2>');
  h=h.replace(/^\s*(---|___|\*\*\*)\s*$/gm, '<hr style="border:0;border-top:1px solid var(--line);margin:14px 0">');
  h=h.replace(/\*\*(.*?)\*\*/g, '<b>$1</b>');
  h=h.replace(/`([^`\n]+)`/g, '<code style="background:var(--bg);border:1px solid var(--line);border-radius:4px;padding:1px 4px;font-size:12.5px">$1</code>');
  h=h.replace(/^(?:[ \t]*&gt;[^\n]*(?:\n|$))+/gm, block=>'<blockquote class="md-quote">'+block.trimEnd().split('\n').map(line=>line.replace(/^[ \t]*&gt; ?/,'')).join('<br>')+'</blockquote>');
  h=h.replace(/^\s*[\-\*]\s+(.*$)/gim, '<li>$1</li>');
  const lines=h.split('\n');
  let inTbl=false, tblBuf=[];
  const outLines=[];
  for(let line of lines){
    if(line.trim().startsWith('|') && line.trim().endsWith('|')){
      inTbl=true;
      tblBuf.push(line.trim());
    }else{
      if(inTbl){
        outLines.push(renderMdTable(tblBuf));
        inTbl=false;tblBuf=[];
      }
      outLines.push(line);
    }
  }
  if(inTbl)outLines.push(renderMdTable(tblBuf));
  return joinMdLines(outLines);
}

const MD_BLOCK=/^<(h\d|pre|div|ul|ol|hr|blockquote|table|img)/i;
function joinMdLines(lines){
  const out=[]; let li=[];
  const flushLi=()=>{ if(li.length){ out.push('<ul style="margin:6px 0 6px 20px;padding:0">'+li.join('')+'</ul>'); li=[]; } };
  for(const raw of lines){
    const t=raw.trim();
    if(t.startsWith('<li')){ li.push(t); continue; }
    flushLi();
    if(!t){ out.push('<div style="height:8px"></div>'); continue; }
    out.push(MD_BLOCK.test(t) ? t : (t+'<br>'));
  }
  flushLi();
  return out.join('');
}

const TBL_WRAP='overflow-x:auto;margin:10px 0';
const TBL='width:max-content;min-width:100%;border-collapse:collapse;font-size:13.5px';
const CELL='border:1px solid var(--line);padding:7px 10px;white-space:nowrap';

const NOT_NUMERIC_HDR=/번호|코드|no\.?$|id$|연도|년도/i;

function isNumericCell(v){
  return /^-?[\d,]+(\.\d+)?%?$/.test(String(v||'').trim()) && /\d/.test(v);
}

function fmtCell(v, header){
  const t=String(v==null?'':v).trim();
  if(!isNumericCell(t) || t.includes(',')) return t;
  if(NOT_NUMERIC_HDR.test(String(header||''))) return t;
  const pct=t.endsWith('%');
  const raw=pct?t.slice(0,-1):t;
  const n=Number(raw);
  if(!isFinite(n)) return t;
  if(Math.abs(n)<1000) return t;
  if(/^\d{4}$/.test(raw)) return t;
  const [i,frac]=raw.split('.');
  const out=Number(i).toLocaleString('ko-KR')+(frac?('.'+frac):'');
  return pct?(out+'%'):out;
}

function tableHtml(rows, aligns, pre){
  if(!rows.length)return '<div class="muted">내용이 없습니다.</div>';
  const head=rows[0]||[];
  let html='<div style="'+TBL_WRAP+'"><table style="'+TBL+'">';
  rows.forEach((cells, idx)=>{
    const tag=idx===0?'th':'td';
    html+='<tr>'+cells.map((c,ci)=>{
      const val=idx===0?String(c):fmtCell(c, head[ci]);
      const numeric=idx>0 ? isNumericCell(val) : isNumericCell((rows[1]||[])[ci]);
      const al=(aligns&&aligns[ci]) || (numeric?'right':'left');
      const extra=idx===0
        ? 'background:var(--bg);font-weight:600'
        : (numeric?'font-variant-numeric:tabular-nums':'');
      return '<'+tag+' style="'+CELL+';text-align:'+al+';'+extra+'">'+(pre?val:esc(val))+'</'+tag+'>';
    }).join('')+'</tr>';
  });
  return html+'</table></div>';
}

function renderMdTable(rows){
  if(rows.length<2)return rows.join('<br>');
  let aligns=null;
  const sep=rows.find(r=>/^\|[\s:\-|]+\|$/.test(r.trim()));
  if(sep){
    aligns=sep.split('|').slice(1,-1).map(c=>{
      const t=c.trim();
      if(t.endsWith(':')&&t.startsWith(':'))return 'center';
      if(t.endsWith(':'))return 'right';
      if(t.startsWith(':'))return 'left';
      return '';
    });
  }
  const cleanRows=rows.filter(r=>!/^\|[\s:\-|]+\|$/.test(r.trim()))
    .map(r=>r.split('|').slice(1,-1).map(c=>c.trim()));
  return tableHtml(cleanRows, aligns, true);
}

function splitCsvLine(line){
  const out=[]; let cur='', q=false;
  for(let i=0;i<line.length;i++){
    const ch=line[i];
    if(q){
      if(ch==='"'&&line[i+1]==='"'){cur+='"';i++;}
      else if(ch==='"')q=false;
      else cur+=ch;
    }else if(ch==='"')q=true;
    else if(ch===','){out.push(cur);cur='';}
    else cur+=ch;
  }
  out.push(cur);
  return out.map(c=>c.trim());
}

function renderCsvTable(csv){
  if(!csv)return '<div class="muted">빈 파일입니다.</div>';
  const lines=csv.trim().split(/\r?\n/).filter(l=>l.length);
  if(!lines.length)return '<div class="muted">빈 파일입니다.</div>';
  return tableHtml(lines.map(splitCsvLine));
}

function closeFileModal(){
  el('fileModal').style.display='none';
}

function renderDocBlocks(box, d){
  box.innerHTML='';
  const blocks=d.blocks||[];
  if(!blocks.length){ box.innerHTML='<div class="muted">읽을 내용이 없습니다.</div>'; return; }
  blocks.forEach(b=>{
    if(b.type==='table'){
      const w=document.createElement('div');
      w.style.margin='10px 0';
      w.innerHTML=sheetTableHtml(b.rows||[]);
      box.appendChild(w); return;
    }
    const p=document.createElement('div');
    if(b.type==='head'){
      p.style.cssText='font-weight:700;font-size:14.5px;color:var(--primary);margin:14px 0 6px';
    }else{
      p.style.cssText='font-size:13.5px;line-height:1.7;margin:4px 0;white-space:pre-wrap';
    }
    p.textContent=b.text||'';
    box.appendChild(p);
  });
  if(d.truncated){
    const m=document.createElement('div');
    m.className='muted'; m.style.cssText='font-size:12px;margin-top:10px';
    m.textContent='앞부분만 표시했습니다 · 전체는 내려받아 보세요.';
    box.appendChild(m);
  }
}

const SCELL='border:1px solid var(--line);padding:6px 9px;vertical-align:top;'
  +'white-space:pre-wrap;word-break:break-word;max-width:320px';
function sheetTableHtml(rows){
  if(!rows.length)return '<div class="muted">표시할 내용이 없습니다.</div>';
  let h='<div style="overflow-x:auto"><table style="border-collapse:collapse;font-size:12.5px">';
  rows.forEach((cells,ri)=>{
    h+='<tr>'+cells.map(c=>{
      const v=String(c==null?'':c);
      const num=/^-?[\d,]+(\.\d+)?%?$/.test(v.trim()) && /\d/.test(v);
      const style=SCELL+';text-align:'+(num?'right':'left')
        +(ri===0?';background:var(--bg);font-weight:600':'');
      return '<td style="'+style+'">'+esc(v)+'</td>';
    }).join('')+'</tr>';
  });
  return h+'</table></div>';
}

function renderSheets(box, d){
  box.innerHTML='';
  const sheets=(d.sheets||[]).filter(s=>(s.rows||[]).length);
  if(!sheets.length){ box.innerHTML='<div class="muted">비어 있는 엑셀입니다.</div>'; return; }
  const tabs=document.createElement('div');
  tabs.className='row';
  tabs.style.cssText='gap:6px;flex-wrap:wrap;margin-bottom:10px';
  const pane=document.createElement('div');pane.className='sheet-content';
  tabs.classList.add('sheet-tabs');
  const show=(i)=>{
    [...tabs.children].forEach((b,j)=>{
      b.style.background=(i===j)?'var(--primary)':'#fff';
      b.style.color=(i===j)?'#fff':'var(--text)';
    });
    const s=sheets[i];
    const notes=[], rows=[];
    (s.rows||[]).forEach(r=>{
      const filled=r.filter(c=>String(c||'').trim());
      if(filled.length===1 && String(filled[0]).length>60) notes.push(String(filled[0]));
      else rows.push(r);
    });
    let last=0;
    rows.forEach(r=>r.forEach((c,ci)=>{ if(String(c||'').trim()) last=Math.max(last,ci); }));
    const trimmed=rows.map(r=>r.slice(0,last+1));
    pane.innerHTML='';
    notes.forEach(t=>{
      const p=document.createElement('div');
      p.className='muted';
      p.style.cssText='font-size:12px;line-height:1.6;background:var(--bg);'
        +'border-radius:8px;padding:8px 10px;margin-bottom:8px';
      p.textContent=t;
      pane.appendChild(p);
    });
    const tb=document.createElement('div');
    tb.innerHTML=sheetTableHtml(trimmed);
    pane.appendChild(tb);
    const meta=document.createElement('div');
    meta.className='muted'; meta.style.cssText='font-size:12px;margin-top:6px';
    meta.textContent=s.name+' · '+s.size[0]+'행 × '+s.size[1]+'열'
      + (d.truncated?' · 일부만 표시했습니다(내려받으면 전체)':'');
    pane.appendChild(meta);
  };
  sheets.forEach((s,i)=>{
    const b=document.createElement('button');
    b.type='button'; b.textContent=s.name;
    b.style.cssText='padding:4px 12px;font-size:12.5px;border:1px solid var(--line);border-radius:6px';
    b.onclick=()=>show(i);
    tabs.appendChild(b);
  });
  box.appendChild(tabs); box.appendChild(pane); show(0);
}

async function openFileModal(tid, relPath, fileName, ext, size, fileUrl){
  const context=workspaceFileContext(tid,relPath,fileName,ext,size,fileUrl);
  const control=id=>context?context.controls[id]:el(id);
  const modal=el('fileModal');
  control('fmTitle').textContent=fileName;
  control('fmMeta').textContent=size?'('+formatBytes(size)+')':'';
  const url=fileUrl||'/api/works/'+tid+'/files/'+encodeURIComponent(relPath);
  const dlUrl=url+'?download=true';
  control('fmDlBtn').style.display='inline-block';
  control('fmDlBtn').onclick=()=>window.open(dlUrl,'_blank');
  const textDoc=tid && /\.(md|markdown|txt)$/i.test(relPath||'');
  const exportUrl=textDoc ? '/api/works/'+encodeURIComponent(tid)+'/export/'+(relPath||'').split('/').map(encodeURIComponent).join('/') : '';
  for(const [id,fmt] of [['fmWordBtn','docx'],['fmPrintBtn','print']]){
    const b=control(id); if(!b)continue;
    b.style.display=textDoc?'inline-block':'none';
    b.onclick=()=>window.open(exportUrl+'?format='+fmt,'_blank');
  }
  
  const body=control('fmBody');
  body.classList.remove('material-dsd');
  modal.querySelectorAll('.file-dsd-controls').forEach(n=>n.remove());
  body.innerHTML='<div class="muted">파일 불러오는 중…</div>';
  if(!context)modal.style.display='flex';
  try{
  
  const e=(ext||'').toLowerCase();
  if(e==='.dsd'||e==='.ksd'){
    control('fmCopyBtn').style.display='none';
    if(!tid||fileUrl)throw Error('이 문서는 파일을 받아 공시 편집기에서 열어 주세요.');
    const r=await fetch('/api/works/'+encodeURIComponent(tid)+'/render?rel='+encodeURIComponent(relPath));
    const d=await r.json();if(!r.ok)throw Error(formatErrorMsg(d.detail,'문서를 읽지 못했습니다.'));
    body.innerHTML='<div class="dart-page">'+d.html+'</div>';
    body.classList.add('material-dsd');
    if(context){
      context.dsd=true;
      documentPreviewControls(context.zoom,context.scroll,'material:'+context.key,null);
      context.zoom.querySelector('.doc-zoom input')?.setAttribute('aria-label','자료 보기 배율');
      context.host.previewResize=context.scroll.previewResize;
      context.host.previewResume=()=>context.scroll.previewResize.observe(context.scroll);
    }else{
      const zoom=document.createElement('div');body.before(zoom);
      zoom.className='file-dsd-controls';
      documentPreviewControls(zoom,body,'file:'+tid+':'+relPath,null);
    }
    return;
  }
  if(['.jpg','.jpeg','.png','.gif','.svg','.webp'].includes(e)){
    body.innerHTML='<div style="text-align:center;padding:20px"><img src="'+url+'" style="max-width:100%;max-height:70vh;border-radius:8px;box-shadow:0 2px 10px rgba(0,0,0,0.12)"></div>';
    control('fmCopyBtn').style.display='none';
    return;
  }
  if(e==='.pdf'){
    body.innerHTML='<iframe src="'+url+'" style="width:100%;height:72vh;border:0;border-radius:8px"></iframe>';
    control('fmCopyBtn').style.display='none';
    return;
  }
  if(['.xlsx','.xlsm'].includes(e)){
    control('fmCopyBtn').style.display='none';
    body.innerHTML='<div class="muted">시트를 읽는 중…</div>';
    try{
      const r=await fetch(fileUrl?fileUrl+'?preview=sheet':'/api/works/'+tid+'/sheet/'+relPath.split('/').map(encodeURIComponent).join('/'));
      const d=await r.json();
      if(!r.ok)throw new Error(formatErrorMsg(d.detail,'실패'));
      renderSheets(body, d);
    }catch(err){
      body.innerHTML='<div class="status err">시트를 읽지 못했습니다: '+esc(err.message)+'</div>'
        +'<div style="margin-top:10px"><a href="'+dlUrl+'" target="_blank" '
        +'style="color:var(--primary);text-decoration:underline">내려받아 열기</a></div>';
    }
    return;
  }
  if(['.docx','.pptx','.hwp','.hwpx'].includes(e)){
    control('fmCopyBtn').style.display='none';
    body.innerHTML='<div class="muted">문서를 읽는 중…</div>';
    try{
      const r=await fetch(fileUrl?fileUrl+'?preview=doc':'/api/works/'+tid+'/doc/'+relPath.split('/').map(encodeURIComponent).join('/'));
      const d=await r.json();
      if(!r.ok)throw new Error(formatErrorMsg(d.detail,'실패'));
      renderDocBlocks(body, d);
    }catch(err){
      body.innerHTML='<div class="status err">'+esc(err.message)+'</div>'
        +'<div style="margin-top:10px"><a href="'+dlUrl+'" target="_blank" '
        +'style="color:var(--primary);text-decoration:underline">내려받아 열기</a></div>';
    }
    return;
  }
  if(['.doc','.ppt','.xls'].includes(e)){
    body.innerHTML='<div style="text-align:center;padding:40px 20px;background:var(--bg);border-radius:10px;margin:20px 0">'
      +'<div style="font-weight:700;font-size:16px;margin-bottom:8px;color:var(--primary)">'+esc(fileName)+'</div>'
      +'<div class="muted" style="margin-bottom:20px;font-size:13.5px">옛 형식(97-2003)은 아직 미리보기를 만들지 않았습니다. 내려받아 여세요.</div>'
      +'<a href="'+dlUrl+'" target="_blank" style="display:inline-block;padding:10px 22px;background:var(--primary);color:#fff;text-decoration:none;border-radius:8px;font-weight:600">파일 받기</a></div>';
    control('fmCopyBtn').style.display='none';
    return;
  }
  
  try{
    const res=await fetch(url);
    if(!res.ok)throw new Error("파일을 찾거나 읽을 수 없습니다.");
    const text=await res.text();
    control('fmCopyBtn').style.display='inline-block';
    control('fmCopyBtn').onclick=()=>{
      const b=control('fmCopyBtn');
      navigator.clipboard.writeText(text);
      const oldText=b.textContent;sayOk(b,'복사 완료!');setTimeout(()=>b.textContent=oldText,1500);
    };
    if(e==='.csv'){
      body.innerHTML=renderCsvTable(text);
    }else if(e==='.md'){
      const at=String(relPath||'').replace(/\\/g,'/');
      body.innerHTML='<div style="user-select:text;-webkit-user-select:text">'+renderMarkdown(text,fileUrl?null:{tid,dir:at.includes('/')?at.slice(0,at.lastIndexOf('/')):''})+'</div>';
    }else{
      body.innerHTML='<pre style="white-space:pre-wrap;word-break:break-all;font-family:Consolas,Monaco,monospace;background:#f8fafc;color:#0f172a;border:1px solid var(--line);padding:16px;border-radius:8px;font-size:13.5px;max-height:70vh;overflow:auto;user-select:text;-webkit-user-select:text">'+esc(text)+'</pre>';
    }
  }catch(err){
    body.innerHTML='<div class="status err">파일 내용 로드 실패: '+esc(err.message)+'</div>';
  }
  }catch(err){body.innerHTML='<div class="status err">'+esc(err.message)+'</div>';}
  finally{if(context&&!context.dsd)finishMaterialPreview(context,ext);}
}

const OPEN_SECTIONS=new Set();
function rememberSection(key, open){ open ? OPEN_SECTIONS.add(key) : OPEN_SECTIONS.delete(key); }
function sectionTag(key){
  const on=OPEN_SECTIONS.has(key);
  return '<details style="margin-top:10px"'+(on?' open':'')
    +' ontoggle="rememberSection(&quot;'+key+'&quot;, this.open)">';
}

const FILE_SHOWN=6;
function fileTime(ns){
  if(!ns) return '';
  const d=new Date(Number(ns)/1e6);
  if(isNaN(d)) return '';
  return String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0')
    +' '+String(d.getHours()).padStart(2,'0')+':'+String(d.getMinutes()).padStart(2,'0');
}
function fileDownloadUrl(tid, rel){
  return '/api/works/'+tid+'/files/'+encodeURIComponent(rel)+'?download=true';
}
function answerLabel(f, timeFirst){
  const m=/^답변-\d{4}(\d{2})(\d{2})-(\d{2})(\d{2})/.exec(f.name||'');
  if(!f.title||!m) return f.name;
  const when=m[1]+'.'+m[2]+' '+m[3]+':'+m[4];
  return timeFirst?when+' · '+f.title:f.title+' · '+when;
}
function fileRowHtml(tid, f, strong){
  const label=answerLabel(f,false);
  const nm=strong?('<b>'+esc(label)+'</b>'):esc(label);
  const when=fileTime(f.modified);
  return '<li class="fl-row"><span class="fl-name" title="'+esc(f.rel_path)+'">'+nm+'</span>'
    +'<span class="fl-meta">'+formatBytes(f.size)+(when?(' · '+when):'')+'</span>'
    +'<span class="fl-act">'
    +'<button type="button" data-tid="'+esc(tid)+'" data-rel="'+esc(f.rel_path)+'" data-name="'+esc(f.name)+'" data-ext="'+esc(f.ext)+'" data-size="'+f.size+'" onclick="event.stopPropagation();openFileModal(this.dataset.tid,this.dataset.rel,this.dataset.name,this.dataset.ext,Number(this.dataset.size))">보기</button>'
    +'<a class="fl-dl" href="'+fileDownloadUrl(tid,f.rel_path)+'" target="_blank" onclick="event.stopPropagation()">파일 받기</a>'
    +'</span></li>';
}
function renderFileListHtml(tid, files){
  if(!files||!files.length)return '<div class="muted" style="margin-top:8px;font-size:13px">생성된 산출물 파일이 없습니다.</div>';
  const newest=(a,b)=>Number(b.modified||0)-Number(a.modified||0);
  const out=files.filter(f=>f.kind==='deliverable'||!f.kind).sort(newest);
  const src=files.filter(f=>f.kind==='source');
  const back=files.filter(f=>f.kind==='backdata');
  const work=files.filter(f=>f.kind==='working');
  const prior=files.filter(f=>f.kind==='prior');
  let html='<div class="work-files">';
  if(out.length){
    html+='<div class="fl-title">산출물 <span class="muted">'+out.length+'개 · 최신순</span></div>';
    html+='<ul class="fl-list">'+out.slice(0,FILE_SHOWN).map(f=>fileRowHtml(tid,f,true)).join('')+'</ul>';
    if(out.length>FILE_SHOWN){
      html+=sectionTag(tid+':older')+'<summary class="fl-more">이전 산출물 '+(out.length-FILE_SHOWN)+'개</summary>'
        +'<ul class="fl-list">'+out.slice(FILE_SHOWN).map(f=>fileRowHtml(tid,f,false)).join('')+'</ul></details>';
    }
  }
  if(src.length){
    html+=sectionTag(tid+':src')+'<summary class="fl-more">첨부한 자료 '+src.length+'개</summary>'
      +fileSection(tid,'',src,false)+'</details>';
  }
  if(back.length){
    html+=sectionTag(tid+':back')
      +'<summary class="fl-more">'
      +'백데이터 '+back.length+'개 (수치의 출처·연결)</summary>'
      +fileSection(tid,'',back,false)+'</details>';
  }
  if(prior.length){
    html+=sectionTag(tid+':prior')+'<summary class="fl-more">이전부터 있던 파일 '+prior.length+'개</summary>'
      +fileSection(tid,'',prior,false)+'</details>';
  }
  if(work.length){
    html+=sectionTag(tid+':work')
      +'<summary class="fl-more">'
      +'작업 파일 '+work.length+'개 (조사에 쓴 스크립트·로그)</summary>'
      +fileSection(tid,'',work,false)+'</details>';
  }
  if(!out.length){
    html+='<div class="muted" style="margin-top:8px;font-size:12.5px">'
      +'보고서(.md)나 데이터(.csv) 산출물이 아직 없습니다 · 이어서 질문해 정리를 요청할 수 있습니다.</div>';
  }
  html+='</div>';
  return html;
}

function fileSection(tid, title, files, strong){
  if(!files.length) return '';
  let h='';
  if(title) h+='<div class="fl-title">'+esc(title)+' <span class="muted">'+files.length+'개</span></div>';
  h+='<ul class="fl-list">'+files.map(f=>fileRowHtml(tid,f,strong)).join('')+'</ul>';
  return h;
}

function indexWorkFiles(files){
  const idx=new Map();
  (files||[]).filter(f=>f.kind==='deliverable'||!f.kind).forEach(f=>{
    const key=String(f.name||'').toLowerCase();
    const prev=idx.get(key);
    if(!prev||Number(f.modified||0)>Number(prev.modified||0)) idx.set(key,f);
  });
  return idx;
}
function linkWorkFiles(box){
  const idx=WK.fileIndex;
  if(!idx||!idx.size||!WK.tid) return;
  const names=[...idx.keys()].sort((a,b)=>b.length-a.length);
  const walker=document.createTreeWalker(box,NodeFilter['SHOW_TEXT']),nodes=[];
  while(walker.nextNode()){
    const n=walker.currentNode;
    if(!n.parentElement.closest('a,button,textarea,input,pre,summary,.work-files,[style*="display:none"]')&&/\.[A-Za-z0-9]{2,5}/.test(n.textContent)) nodes.push(n);
  }
  for(const node of nodes){
    const text=node.textContent,low=text.toLowerCase();
    const hits=[];
    for(const nm of names){
      let from=0,i;
      while((i=low.indexOf(nm,from))>=0){
        from=i+nm.length;
        if(hits.some(h=>i<h.end&&i+nm.length>h.start)) continue;
        hits.push({start:i,end:i+nm.length,name:nm});
      }
    }
    if(!hits.length) continue;
    hits.sort((a,b)=>a.start-b.start);
    const frag=document.createDocumentFragment();
    let last=0;
    for(const h of hits){
      frag.append(text.slice(last,h.start));
      const a=document.createElement('a');
      a.className='file-link'; a.target='_blank';
      a.href=fileDownloadUrl(WK.tid, idx.get(h.name).rel_path);
      a.title='파일 받기'; a.textContent=text.slice(h.start,h.end);
      frag.append(a);
      last=h.end;
    }
    frag.append(text.slice(last));
    node.replaceWith(frag);
  }
}

function bindAttach(which){
  const inp=el(which==='rs'?'rsFiles':'rsFollowFiles'), ta=el(which==='rs'?'rsQ':'rsFollowInput');
  if(!inp||!ta||inp.dataset.bound)return;
  inp.dataset.bound='1';
  const zone=ta.closest(which==='rs'?'#rsComposeCard':'.research-composer')||ta;
  const hasFiles=e=>[...((e.dataTransfer&&e.dataTransfer.types)||[])].includes('Files');
  let depth=0;
  const mark=on=>{ ta.style.borderColor=on?'var(--primary)':''; ta.style.background=on?'var(--tint)':''; };
  zone.addEventListener('dragenter',e=>{ if(!hasFiles(e))return; e.preventDefault(); depth++; mark(true); });
  zone.addEventListener('dragover',e=>{ if(!hasFiles(e))return; e.preventDefault(); e.dataTransfer.dropEffect='copy'; });
  zone.addEventListener('dragleave',e=>{ if(!hasFiles(e))return; depth=Math.max(0,depth-1); if(!depth) mark(false); });
  zone.addEventListener('drop',e=>{
    if(!hasFiles(e))return;
    e.preventDefault(); depth=0; mark(false);
    addFiles(inp, e.dataTransfer.files);
  });
  let kept=[];
  inp.addEventListener('change',()=>{
    const picked=[...inp.files], dt=new DataTransfer();
    kept.filter(f=>!picked.some(x=>x.name===f.name&&x.size===f.size)).forEach(f=>dt.items.add(f));
    picked.forEach(f=>dt.items.add(f));
    inp.files=dt.files; renderPicks(inp);
  });
  inp.addEventListener('click',()=>{ kept=[...inp.files]; });
  bindPaste(ta, files=>addFiles(inp, files));
}
function addFiles(inp, list){
  const dt=new DataTransfer();
  for(const f of inp.files) dt.items.add(f);
  for(const f of list){
    if(![...dt.files].some(x=>x.name===f.name&&x.size===f.size)) dt.items.add(f);
  }
  inp.files=dt.files; renderPicks(inp);
}
function renderPicks(inp){
  const box=el(inp.id==='rsFiles'?'rsPick':'rsFollowPick');
  if(!box)return;
  box.innerHTML='';
  [...inp.files].forEach((f,i)=>{
    const c=document.createElement('span'); c.className='pick';
    const n=document.createElement('span');
    n.textContent=f.name+' ('+formatBytes(f.size)+')';
    const x=document.createElement('button');
    x.type='button'; x.className='icon-btn bare'; x.innerHTML=icon('close'); x.title='제거'; x.setAttribute('aria-label','제거');
    x.onclick=(ev)=>{ev.stopPropagation();removeFile(inp,i);};
    c.appendChild(n); c.appendChild(x); box.appendChild(c);
  });
}
function removeFile(inp, idx){
  const dt=new DataTransfer();
  [...inp.files].forEach((f,i)=>{ if(i!==idx) dt.items.add(f); });
  inp.files=dt.files; renderPicks(inp);
}
function clearFiles(inp){ inp.value=''; renderPicks(inp); }


document.addEventListener('click',event=>{
  const link=event.target.closest?.('a[href^="#source-"]'); if(!link)return;
  const id=link.getAttribute('href').slice(1);if(!/^source-[a-f0-9]+-\d+$/.test(id))return;
  const scope=link.closest('.research-message, #rsReport, #fmBody')||link.parentElement;
  const target=[...scope.querySelectorAll('a[id]')].find(node=>node.id===id);
  if(!target)return;
  event.preventDefault();const details=target.closest('details');if(details)details.open=true;
  target.setAttribute('tabindex','-1');target.focus({preventScroll:true});target.scrollIntoView({block:'nearest'});
});

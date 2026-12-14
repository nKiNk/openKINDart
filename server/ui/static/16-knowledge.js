// Local knowledge revisions and execution evidence.
let khData = {labels:{}, runs:[]};
const khTime = v => new Date(v.ts*1000).toLocaleString('ko-KR');
const khLabel = v => (khData.labels[v.kind]||v.kind)+' · '+v.name+' v'+v.id;
const khRunLabel = r => khTime(r)+' · '+({work:'문서',research:'리서치',automation:'자동 작업'}[r.kind]||'')+' '+r.tid;
async function khRequest(path,body,show){
  const button=document.activeElement;
  return busy(button?.closest('#khPanel button'),'처리 중…',async()=>{
  const status=el('khStatus');
  status.textContent='불러오는 중…';
  try{
    const response=await fetch('/api/settings/knowledge'+path,body?{
      method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)
    }:{cache:'no-store'});
    const data=await response.json();
    if(!response.ok) throw new Error(data.detail||'이력 확인 실패');
    status.textContent='';
    await show(data);
  }catch(error){status.textContent=error.message;}
  });
}
function khNode(tag,text='',parent=el('khPanel')){
  const node=document.createElement(tag);
  node.textContent=text;
  if(tag==='pre') node.style.cssText='white-space:pre-wrap;max-height:320px;overflow:auto;padding:10px;background:var(--surface)';
  if(tag==='section') node.style.cssText='display:grid;gap:5px;max-height:310px;overflow:auto';
  parent.append(node);
  return node;
}
function khButton(text,fn,parent=el('khPanel')){
  const b=skBtn(text,fn);
  b.style.textAlign='left';
  parent.append(b);
}
function khStart(title){
  el('khPanel').replaceChildren();
  khButton('목록 · 새로고침', knowledgeList);
  khNode('strong',title);
}
function khInput(label,value='',tag='input'){
  const x=khNode(tag);
  x.placeholder=label;
  x.setAttribute('aria-label',label);
  x.value=value;
  return x;
}
function khRule(v={}){
  khStart('검증 규칙 또는 지침 제안');
  const rule=JSON.parse(v.body||'{}');
  const name=khInput('이름 · 같은 이름은 기존 규칙 수정',v.name);
  const text=khInput('지침 또는 검증할 문구',rule.text,'textarea');
  const mode=khInput('적용 방법','','select');
  for(const [key,label] of Object.entries({guide:'작업 지침',require:'최종 답변에 반드시 포함',exclude:'최종 답변에 포함 금지'}))
    mode.add(new Option(label,key));
  mode.value=rule.mode||'guide';
  const scope=khInput('질문에 포함된 회사명·키워드 또는 작업 ID · 비우면 전체',rule.scope);
  khNode('span','유효기간 종료일 (선택)');
  const until=khInput('종료일',rule.until); until.type='date';
  const label=khNode('label',' 규정 자료나 앱이 변경되면 재검토 (주요 판단 규칙은 자동 지정)');
  const reg=document.createElement('input');reg.type='checkbox';reg.checked=!!rule.regulated;label.prepend(reg);
  const reason=khInput('어떤 오류 때문에 바꾸나요?');
  khButton('검토 목록에 등록',()=>khRequest('',{action:'submit',name:name.value,text:text.value,
    scope:scope.value,mode:mode.value,until:until.value,regulated:reg.checked,reason:reason.value},d=>khDetail(d.id)));
}
function knowledgeList(){
  return khRequest('',null,d=>{
    khData=d;
    khStart('승인 대기 '+d.items.filter(v=>v.status==='pending').length+'건 · 로컬 SQLite'+(d.git?' · Git 사용 가능':''));
    khButton('＋ 지침 · 검증 규칙 제안',()=>khRule());
    const items=khNode('section');
    for(const v of d.items) khButton('['+v.state+'] '+khLabel(v)+' · '+v.reason,()=>khDetail(v.id),items);
    khNode('strong','최근 실행 · 적용 지침 및 결과 비교');
    const runs=khNode('section');
    for(const r of d.runs) khButton(khRunLabel(r),()=>khShowRun(r.run),runs);
  });
}
function khDetail(id){
  return khRequest('?id='+id,null,v=>{
    khStart(khLabel(v)+' · '+khTime(v));
    khNode('span',v.actor+' · '+v.reason+' · '+({pending:'승인 대기',approved:'승인됨',rejected:'반려됨',active:'기록'}[v.status])+
      (v.git?' · Git '+v.git.slice(0,12):''));
    if(v.tid) khNode('span','출처 '+v.tid);
    if(v.run && khData.runs.some(x=>x.run===v.run)) khButton('제안이 나온 실행 보기',()=>khShowRun(v.run));
    khNode('pre',v.body||'삭제됨');
    khNode('strong','직전 버전과 차이');
    khNode('pre',v.diff||'차이 없음');
    const pending=v.status==='pending';
    const restore=v.status==='active'&&v.current!==id&&v.body&&['memory','guide','skill','rule','automation'].includes(v.kind);
    if(restore||pending){
      khNode('strong','현재 적용본 v'+v.current+'과 차이');
      khNode('pre',v.restore_diff||'차이 없음');
      if(v.kind==='automation') khNode('span','복원하면 예약이 해제됩니다. 코드를 검토한 뒤 다시 설정하세요.');
    }
    if(pending||restore||(v.kind==='rule'&&v.current===id&&v.body)){
      const why=khInput('처리 사유 (필수)');
      const act=action=>khRequest('',{id,action,expected:v.current,reason:why.value},async()=>{
        if(v.kind==='memory') await loadMemory();
        if(v.kind==='skill') await loadSkills();
        await knowledgeList();
      });
      if(pending){
        khButton('승인하고 다음 작업부터 적용',()=>act('approve'));
        khButton('반려',()=>act('reject'));
      }else if(restore) khButton('이 내용으로 새 버전 복원',()=>act('restore'));
      else khButton('규칙 폐기',()=>act('retire'));
    }
    if(v.kind==='rule'&&v.body) khButton('수정 · 재검토 제안',()=>khRule(v));
    khNode('strong','변경 이력');
    const list=khNode('section');
    for(const h of v.history) khButton('v'+h.id+' · '+khTime(h)+' · '+h.actor+' · '+h.reason,()=>khDetail(h.id),list);
    khNode('strong','적용된 실행 '+v.used.length+'건');
    for(const r of v.used) khButton(khRunLabel(r),()=>khShowRun(r.run));
  });
}
function khShowRun(run){
  return khRequest('?run='+encodeURIComponent(run),null,r=>{
    khStart(khRunLabel(r));
    khNode('pre',JSON.stringify(r.details,null,2));
    for(const v of r.versions) khButton(khLabel(v),()=>khDetail(v.id));
    const compare=other=>khRequest('?run='+encodeURIComponent(other)+'&compare='+encodeURIComponent(run),null,d=>{
      khStart('선택한 실행 → 현재 실행');
      khButton('실행으로 돌아가기',()=>khShowRun(run));
      khNode('strong','입력 · 환경 · 적용 버전 · 검증 결과');
      khNode('pre',d.inputs||'차이 없음');
      khNode('strong','답변 차이');
      khNode('pre',d.answer||'차이 없음');
    });
    if(r.source) khButton('재검증 전 결과와 비교',()=>compare(r.source));
    const select=khInput('비교할 이전 실행','','select');
    for(const x of khData.runs) if(x.run!==run&&x.kind===r.kind) select.add(new Option(khRunLabel(x),x.run));
    if(select.options.length) khButton('선택한 실행과 비교',()=>compare(select.value));
    else select.remove();
    if(r.kind==='automation') return;
    const box=khNode('details');
    khNode('summary','별도 작업으로 재검증',box);
    khNode('p','현재 모델과 지침으로 위 요청을 다시 실행하며 비용이 발생할 수 있습니다. 이전 대화나 연결 자료는 복제하지 않습니다. 문서는 작업 전 사본, 조사는 당시 첨부 파일을 사용합니다.',box);
    khButton('새 작업 실행 확인',()=>{
      return khRequest('/replay',{run,confirmed:true},async result=>{
        await knowledgeList();
        el('khStatus').textContent='재검증 시작 · '+result.tid+' · 완료 후 목록을 새로고침하세요.';
      });
    },box);
  });
}

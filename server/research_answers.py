import json
import re
import time
import uuid
from pathlib import Path

from core.agent_policy import KNOWLEDGE_PLAN_POLICY, KNOWLEDGE_ANSWER_POLICY
from core.fsatomic import write_text
from core.knowledge import bundle, store
from server import plan_gate
from server.adapters.agent import FireResult


def _object(text):
    text = str(text).strip()
    if text.startswith('```'):
        text = re.sub(r'^```(?:json)?\s*|\s*```$', '', text)
    value = json.loads(text)
    if not isinstance(value, dict):
        raise ValueError('배경지식 처리 응답은 JSON 객체여야 합니다')
    return value


def validate_plan(value):
    if type(value.get('answer_only')) is not bool or type(value.get('requires_files')) is not bool or value.get('market') not in {'kospi','kosdaq','any'} or not isinstance(value.get('scope'), str):
        raise ValueError('검색 계획에 답변 범위가 없습니다')
    queries = value.get('queries')
    if not isinstance(queries, list) or not 1 <= len(queries) <= 8 or any(
            not isinstance(q, str) or not q.strip() or len(q) > 160 for q in queries):
        raise ValueError('검색 계획에는 짧은 검색어 1~8개가 필요합니다')
    plan = value.get('plan')
    if isinstance(plan, dict) and not isinstance(plan.get('routes'), str):
        plan['routes'] = '없음'
    if not isinstance(plan, dict) or any(not isinstance(plan.get(k), str) for k in plan_gate.FIELDS):
        raise ValueError('검색 계획의 필수 항목이 없습니다')
    errors = plan_gate.machine_check(plan)
    if errors:
        raise ValueError('검색 계획 보완 필요: ' + ' / '.join(errors))
    return value


def verify_answer(value, evidence):
    out, _ = verify_answer_detail(value, evidence)
    return out


def verify_answer_detail(value, evidence):
    from core import execution
    started = time.perf_counter()
    out, why = _verify_answer_detail(value, evidence)
    corrected = sum(bool(r.get('quote_corrected')) for r in out[1]) if out else 0
    execution.record_gate('answer_citations', ('corrected' if corrected else 'passed') if out else 'rejected',
                          started, corrected=corrected)
    return out, why


def _verify_answer_detail(value, evidence):
    if not isinstance(value, dict):
        return None, '답변 형식 오류'
    if value.get('needs_research') is not False:
        return None, '모델이 추가 조사 필요로 판단: ' + str(value.get('reason') or '(사유 없음)')[:120]
    answer, citations = value.get('answer'), value.get('citations')
    if not isinstance(answer, str) or not answer.strip():
        return None, '답변 본문 없음'
    if not isinstance(citations, list) or not citations:
        return None, '인용 없음'
    if not isinstance(evidence, list) or any(not isinstance(r, dict) or not isinstance(r.get('id'), str)
            or not isinstance(r.get('text'), str) for r in evidence):
        return None, '근거 자료 형식 오류'
    rows = {r['id']: r for r in evidence}
    if any(row != rows[row['id']] for row in evidence):
        return None, '근거 ID 중복 — 원문을 구분할 수 없음'
    checked = []
    bad_id = bad_quote = missing_mark = 0
    for c in citations:
        if not isinstance(c, dict) or not isinstance(c.get('id'), str):
            return None, '인용 형식 오류'
        row = rows.get(c.get('id'))
        quote = c.get('quote')
        if not row:
            bad_id += 1
            continue
        corrected = False
        if isinstance(quote, str) and quote.strip() and quote not in row['text']:
            pattern = r'\s+'.join(re.escape(p) for p in re.split(r'\s+', quote.strip()))
            hits = re.finditer(pattern, row['text'])
            first = next(hits, None)
            if first is not None and next(hits, None) is None:
                quote, corrected = first.group(), True
        if not isinstance(quote, str) or not quote.strip() or quote not in row['text']:
            bad_quote += 1
            continue
        if '[' + row['id'] + ']' not in answer:
            missing_mark += 1
            continue
        checked.append({**row, 'quote': quote, **({'quote_corrected': True} if corrected else {})})
    if bad_id or bad_quote or missing_mark:
        return None, (f'인용 검증 실패: 원문과 다른 인용문 {bad_quote}건 · 없는 근거 ID {bad_id}건 · '
                      f'본문에 표시 없는 인용 {missing_mark}건 (전체 {len(citations)}건)')
    if set(re.findall(r'\[([a-f0-9]{20})\]', answer)) != {r['id'] for r in checked}:
        return None, '본문의 근거 표시와 인용 목록이 일치하지 않음'
    return (answer.strip(), checked), ''


_EMBED = re.compile(r"!\[[^\]\n]*\]\(([^)\n]+)\)")
_TAIL_HEADING = re.compile(r"^#{1,3} *(?:확인하지 못한|한계|미확인|산출물|근거 원문)", re.M)
CHART_DIR = "차트"
CHART_EXT = (".png", ".jpg", ".jpeg")


def chart_files(base) -> list[str]:
    root = Path(base) / CHART_DIR
    if not root.is_dir():
        return []
    out = []
    for folder in sorted({p.parent for p in root.rglob("*") if p.suffix.lower() in CHART_EXT}):
        pics = sorted(p for p in folder.iterdir() if p.suffix.lower() in CHART_EXT and p.stat().st_size)
        named = [p for p in pics if not re.fullmatch(r"figure-\d+", p.stem)]
        out += [p.relative_to(base).as_posix() for p in (named or pics)]
    return out


def embed_charts(base, answer: str) -> str:
    try:
        charts = chart_files(base)
    except OSError:
        return answer
    if not charts:
        return answer
    flat = answer.replace("\\", "/")
    done = {m.replace("\\", "/") for m in _EMBED.findall(answer)}
    name = lambda c: c.rsplit("/", 1)[-1]
    done_names = {name(d) for d in done}
    mtime = lambda c: (Path(base) / c).stat().st_mtime
    picked, by_name = [], {}
    for c in charts:
        if c in done:
            continue
        if c in flat:
            picked.append(c)
        elif (not re.fullmatch(r"figure-\d+\.\w+", name(c)) and name(c) in flat and name(c) not in done_names):
            by_name.setdefault(name(c), []).append(c)
    picked += [max(v, key=mtime) for k, v in by_name.items() if not any(name(x) == k for x in picked)]
    if not picked and not done:
        prior = [p.stat().st_mtime for p in Path(base).glob("답변-*.md")]
        since = max(prior) if prior else 0
        picked = [c for c in charts if mtime(c) > since]
    if not picked:
        return answer
    block = "## 차트\n\n" + "\n\n".join(f"![{c.rsplit('/', 1)[-1].rsplit('.', 1)[0]}]({c})" for c in picked) + "\n\n"
    m = _TAIL_HEADING.search(answer)
    if m:
        return answer[:m.start()] + block + answer[m.start():]
    return answer.rstrip() + "\n\n" + block.rstrip() + "\n"


def save_answer(base, answer, evidence=()):
    answer = embed_charts(base, answer)
    stem = '답변-' + time.strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:8]
    source_name = stem + '-근거.json'
    references = []
    grouped = {}
    for row in evidence:
        if row['id'] not in grouped:
            grouped[row['id']] = dict(row)
        elif row['quote'] not in grouped[row['id']]['quote']:
            grouped[row['id']]['quote'] += '\n\n' + row['quote']
    for i, row in enumerate(grouped.values(), 1):
        anchor = 'source-' + stem.rsplit('-',1)[-1] + '-' + str(i)
        answer = answer.replace('[' + row['id'] + ']', f'[{i}](#{anchor})')
        metadata = [str(row.get('version') or '').strip()]
        location = str(row.get('anchor') or '').strip()
        if location and not str(row['source']).endswith('p.' + location):
            metadata.append('위치 ' + location)
        suffix = ''.join(' · ' + item for item in metadata if item)
        references.append(f'<a id="{anchor}"></a>\n\n**{i}. {row["source"]}**{suffix}\n\n'
                          + '\n'.join('> ' + line for line in row['quote'].splitlines()))
    if references:
        answer += '\n\n## 근거 원문\n\n' + '\n\n'.join(references)
        write_text(Path(base) / source_name, json.dumps(list(evidence), ensure_ascii=False, indent=2))
    write_text(Path(base) / (stem + '.md'), answer + '\n')
    return answer


def _partial_answer(buf: str) -> str:
    i = buf.find('"answer"')
    if i < 0:
        return ""
    j = buf.find('"', buf.find(':', i) + 1)
    if j < 0:
        return ""
    body = buf[j + 1:]
    out, k = [], 0
    while k < len(body):
        c = body[k]
        if c == '\\':
            if k + 1 >= len(body):
                break
            out.append(body[k:k + 2]); k += 2
            continue
        if c == '"':
            break
        out.append(c); k += 1
    raw = "".join(out)
    try:
        return json.loads('"' + raw + '"')
    except ValueError:
        return raw.replace("\\n", "\n")


def set_draft(tid, text):
    try:
        from server.api.works import set_draft as _set
        _set(tid, text)
    except Exception:
        pass


def prepare(settings, tid, base, question, context='', progress=lambda text: None):
    if settings.runner == 'none' or not store.db_path().is_file():
        return None, '', False
    from core import settings_store
    from server.adapters.agent.api_runner import ask_once
    from server.adapters.agent.engines import resolve_model
    key = settings_store.load_secrets().get(f'{settings.engine}_api_key') or ''
    model = resolve_model(settings.engine, settings.model)

    def ask(policy, data, on_text=None):
        return ask_once(settings.engine, key, model,
                               policy + '\n[분석 자료]\n' + json.dumps(data, ensure_ascii=False),
                               timeout=180, tid=tid, on_text=on_text)

    progress('질문 범위와 배경지식 검색 계획 확인')
    plan_text = ask(KNOWLEDGE_PLAN_POLICY, {'question': question, 'context': context})
    plan = {}
    try:
        plan = _object(plan_text)
        validate_plan(plan)
    except ValueError as error:
        plan_gate.reset(tid, question=plan_gate.question_of(tid) or question, settings=settings)
        progress('수집 계획 보완 후 조사 계속')
        prepared = '[사전 계획 보완 사항]\n' + str(error) + '\n[미승인 계획 초안]\n' + str(plan_text)
        return None, prepared, plan.get('requires_files') is True
    from concurrent.futures import ThreadPoolExecutor
    progress('검색·조사 계획 감리 · 배경지식 조회')

    jev = getattr(settings, 'jev_enabled', False) and plan['answer_only'] and not plan['requires_files']

    def _collect():
        return bundle.collect(base, plan['queries'], source_contains={'kospi':'유가증권','kosdaq':'코스닥','any':''}[plan['market']], preview_chars=16000)

    def _answer(src):
        if not plan['answer_only'] or plan['requires_files'] or not src['evidence']:
            return None
        from core import ontology
        return ask(KNOWLEDGE_ANSWER_POLICY + '\n' + ontology.answer_musts(question)
                   + '\n[표기] 대괄호 [ ] 안에는 위 근거 ID 만 쓴다. 문서명·접수번호·조항은 대괄호 없이 본문에 적는다.',
                   {'question': question, 'context': context, 'scope': plan['scope'], 'sources': src},
                   on_text=lambda buf: set_draft(tid, _partial_answer(buf)))

    def _draft():
        src = _collect()
        return src, (None if jev else _answer(src))
    import contextvars
    with ThreadPoolExecutor(2) as ex:
        review_f = ex.submit(contextvars.copy_context().run, plan_gate.judge, json.dumps(plan, ensure_ascii=False),
                             tid=tid, question=plan_gate.question_of(tid) or question, key=tid)
        draft_f = ex.submit(contextvars.copy_context().run, _draft)
        approved, review = review_f.result()
        if not approved:
            return None, '[사전 계획 감리 보완 사항]\n' + review, plan['requires_files']
        sources, answer_text = draft_f.result()
    if jev:
        from core.knowledge.jev import key_of, rerank
        sources = rerank(base, question, sources, key_of(settings_store.load_secrets()), progress)
        answer_text = _answer(sources)
    plan_gate.approve(tid)
    prepared = '[프로그램이 감리 후 조회한 배경지식 — 중복 탐색하지 말고 부족한 근거만 보강]\n' + json.dumps(
        {'scope': plan['scope'], 'plan': plan['plan'], 'review': review, 'sources': sources}, ensure_ascii=False)
    if answer_text is None:
        return None, prepared, plan['requires_files']
    progress(f'배경지식 {sources["returned_chunks"]}개 원문으로 답변 검토')
    try:
        result = _object(answer_text)
    except ValueError:
        result = {'needs_research': True, 'reason': '답변과 인용의 구조를 확인하지 못했습니다.'}
    verified, why = verify_answer_detail(result, sources['evidence'])
    if verified is None:
        progress('추가 근거 확인이 필요해 조사 에이전트로 연결 · ' + why)
        if plan['answer_only']:
            plan_gate.reset(tid, question=plan_gate.question_of(tid) or question, settings=settings)
        return None, prepared + '\n[보강 사유]\n' + str(result.get('reason') or why), plan['requires_files']
    answer, evidence = verified
    progress('인용 원문 확인 및 답변 저장')
    answer = save_answer(base, answer, evidence)
    return FireResult(True, summary=answer), prepared, False

import asyncio
import json
import math
import time
import uuid
from pathlib import Path

from typing import NamedTuple

import httpx

from core.agent_policy import JEV_RELEVANCE_POLICY, JEV_RELEVANCE_LEVELS
from core.fsatomic import write_text

URL = 'https://ai-gateway.vercel.sh/v4/ai/evaluation-model'
DIRECT_URL = 'https://api.typesafe.ai/v1/systemone'
DIRECT_MODEL = 'jev-latest'
DEADLINE = 8


class Key(NamedTuple):
    value: str
    provider: str = 'vercel'


def as_key(key) -> Key:
    return key if isinstance(key, Key) else Key(str(key or ''), 'vercel')


def key_of(secrets: dict) -> Key:
    direct = str(secrets.get('typesafe_api_key') or '').strip()
    if direct:
        return Key(direct, 'typesafe')
    return Key(str(secrets.get('vercel_api_key') or '').strip(), 'vercel')


def _wire(key: Key) -> tuple:
    if key.provider == 'typesafe':
        return DIRECT_URL, {'Authorization': 'Bearer ' + key.value,
                            'Content-Type': 'application/json'}, {'model': DIRECT_MODEL}
    return URL, {'Authorization': 'Bearer ' + key.value,
                 'ai-gateway-protocol-version': '0.0.1',
                 'ai-gateway-auth-method': 'api-key',
                 'ai-evaluation-model-specification-version': '4',
                 'ai-model-id': 'typesafe-ai/jev'}, {'providerOptions': {'gateway': {'zeroDataRetention': False}}}


def _ask(questions: dict, key: Key) -> dict:
    if key.provider != 'typesafe':
        return questions
    return {qid: ({**q, 'type': 'noul'} if q.get('type') == 'boolean' else q)
            for qid, q in questions.items()}


def _answers(raw: dict, key: Key) -> dict:
    if key.provider != 'typesafe':
        return raw
    out = {}
    for qid, a in (raw or {}).items():
        if isinstance(a, dict) and a.get('type') == 'noul':
            out[qid] = {'type': 'boolean', 'probability': a.get('noul')}
        else:
            out[qid] = a
    return out


def model_name(key: Key) -> str:
    return DIRECT_MODEL if key.provider == 'typesafe' else 'typesafe-ai/jev'


async def _scores(question, rows, key, transport=None):
    key = as_key(key)
    url, headers, extra = _wire(key)
    semaphore = asyncio.Semaphore(2)
    async with httpx.AsyncClient(headers=headers, timeout=4, transport=transport,
                                 follow_redirects=False) as client:
        async def batch(part):
            async with semaphore:
                documents = [{k: row.get(k, '') for k in ('id', 'source', 'version')} |
                             {'text': row['text'][:1800]} for row in part]
                questions = {r['id']: {'type': 'score',
                             'instructions': 'Document ' + r['id'] + ': ' + JEV_RELEVANCE_POLICY,
                             'criteria': JEV_RELEVANCE_LEVELS} for r in part}
                response = await client.post(url, json={
                    'state': {'question': question[:4000], 'documents': documents},
                    'questions': _ask(questions, key), **extra})
                response.raise_for_status()
                answers = _answers(response.json()['answers'], key)
                if not isinstance(answers, dict) or set(answers) != set(questions):
                    raise ValueError('Invalid evaluation IDs')
                result = {}
                for rid, answer in answers.items():
                    score = answer.get('score')
                    if (answer.get('type') != 'score' or type(score) not in (int, float)
                            or not math.isfinite(score) or not 0 <= score <= 3):
                        raise ValueError('Invalid evaluation score')
                    result[rid] = score
                return result
        groups = await asyncio.wait_for(asyncio.gather(
            *(batch(rows[i:i+8]) for i in range(0, len(rows), 8))), timeout=DEADLINE)
    return {rid: score for group in groups for rid, score in group.items()}


def rerank(base, question, sources, key, progress, *, transport=None):
    started = time.monotonic()
    key = as_key(key)
    if not key.value:
        progress('JEV 키 미등록 · 환경설정 확인 필요 · 기존 검색 순서 사용')
        return sources
    try:
        full = json.loads((Path(base) / sources['stored']).read_text(encoding='utf-8'))
        rows = full['evidence']
        if len(rows) < 2:
            return sources
        if len(rows) > 72 or len({r['id'] for r in rows}) != len(rows):
            raise ValueError('Invalid candidate bounds')
        progress(f'JEV로 배경지식 {len(rows)}개 관련도 평가')
        scores = asyncio.run(_scores(question, rows, key, transport))
        ordered = sorted(rows, key=lambda r: -scores[r['id']])
        selected = []
        for row in ordered:
            if len(selected) == 15:
                break
            if len(json.dumps({**sources, 'evidence': selected + [row]}, ensure_ascii=False)) <= 16000:
                selected.append(row)
        if not selected:
            raise ValueError('No complete source fits')
        relative = '.agent-results/jev-' + uuid.uuid4().hex + '.json'
        audit = {'model': model_name(key), 'source_bundle': sources['stored'],
                 'scores': scores, 'selected': [r['id'] for r in selected],
                 'seconds': round(time.monotonic() - started, 3)}
        write_text(Path(base) / relative, json.dumps(audit, ensure_ascii=False, indent=2))
        progress(f'JEV 관련도 평가 완료 · 답변 근거 {len(selected)}개 · {audit["seconds"]}초')
        return {**sources, 'evidence': selected, 'returned_chunks': len(selected),
                'omitted_chunks': len(rows)-len(selected),
                'jev': {'model': audit['model'], 'seconds': audit['seconds'], 'stored': relative},
                'limits': sources.get('limits', '') + ' JEV 관련도 순서이며 제외 원문은 stored 파일에 보존됩니다. 관련도는 근거의 충분성·정확성을 보장하지 않습니다.'}
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError, OSError, TimeoutError):
        progress('JEV 평가 실패 또는 시간 초과 · 기존 검색 순서로 계속 · 환경설정의 키·잔액 확인')
        return sources


from core.agent_policy import JEV_SUPERVISE_EVERY as SUPERVISE_EVERY, JEV_STUCK_THRESHOLD as STUCK_THRESHOLD


def evaluate(state, questions: dict, key: str, *, transport=None, timeout: float = 4.0) -> dict:
    key = as_key(key)
    if not key.value:
        return {}
    url, headers, extra = _wire(key)
    try:
        with httpx.Client(headers=headers, timeout=timeout, transport=transport, follow_redirects=False) as client:
            r = client.post(url, json={'state': state, 'questions': _ask(questions, key), **extra})
            r.raise_for_status()
            return _answers(r.json().get('answers') or {}, key)
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return {}


def supervise(recent_calls: list[str], tools: list[str], errors: int, key: str, *, transport=None) -> dict:
    ans = evaluate({'recent_tool_calls': [c[:160] for c in recent_calls], 'tools': tools, 'errors_in_window': errors},
                   {'stuck': {'type': 'boolean', 'instructions': 'Is the agent looping, repeating the same command, or hitting repeated failures without adapting?'},
                    'progress': {'type': 'boolean', 'instructions': 'Is the agent making meaningful progress toward a research deliverable in these steps?'}},
                   key, transport=transport)
    out = {}
    for k in ('stuck', 'progress'):
        a = ans.get(k) or {}
        if a.get('type') == 'boolean' and isinstance(a.get('probability'), (int, float)):
            out[k] = float(a['probability'])
    return out


class Supervisor:

    def __init__(self, key: str, progress=None, transport=None):
        from collections import deque
        from queue import Queue, SimpleQueue
        from threading import Event
        self.key, self.progress, self.transport = as_key(key), progress, transport
        self.calls, self.tools = deque(maxlen=SUPERVISE_EVERY), deque(maxlen=SUPERVISE_EVERY)
        self.errors = self.turn = 0
        self.flags = []
        self._pending, self._ready = Queue(maxsize=1), SimpleQueue()
        self._closed, self._thread = Event(), None

    def _replace_pending(self, job):
        from queue import Empty, Full
        try:
            self._pending.put_nowait(job)
        except Full:
            try:
                self._pending.get_nowait()
            except Empty:
                pass
            self._pending.put_nowait(job)

    def feed(self, tool: str, call: str, error: bool = False) -> None:
        if not self.key.value or self._closed.is_set():
            return
        self.turn += 1
        self.calls.append(call[:160])
        self.tools.append(tool)
        self.errors += int(error)
        if self.turn % SUPERVISE_EVERY:
            return
        self._replace_pending((self.turn, list(self.calls), list(self.tools), self.errors))
        self.errors = 0
        if self._thread is None:
            from threading import Thread
            self._thread = Thread(target=self._work, daemon=True, name='kindart-jev-supervisor')
            self._thread.start()

    def _work(self):
        while not self._closed.is_set():
            job = self._pending.get()
            if job is None or self._closed.is_set():
                return
            turn, calls, tools, errors = job
            try:
                result = supervise(calls, tools, errors, self.key, transport=self.transport)
            except Exception:
                result = {}
            if self._closed.is_set():
                return
            if result:
                prefixes = [c[:60] for c in calls]
                self._ready.put({'turn': turn, 'stuck': round(result.get('stuck', 0), 2),
                                 'progress': round(result.get('progress', 0), 2),
                                 'repeat': max(prefixes.count(c) for c in prefixes)})

    def poll(self) -> list[dict]:
        from queue import Empty
        flags = []
        if self._closed.is_set():
            return flags
        while True:
            try:
                flag = self._ready.get_nowait()
            except Empty:
                break
            self.flags.append(flag)
            flags.append(flag)
            if flag['stuck'] >= STUCK_THRESHOLD and self.progress:
                self.progress(f"감독 신호: {flag['turn']}번째 호출까지의 최근 5회 · "
                              f"헛돎 {flag['stuck']:.2f} · 진전 {flag['progress']:.2f} · 반복 {flag['repeat']}")
        return flags

    def close(self) -> None:
        self._closed.set()
        self._replace_pending(None)

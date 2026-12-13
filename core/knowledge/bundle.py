import hashlib
import json
import re
import time
from contextlib import closing
from pathlib import Path
from core.knowledge import store
from core.fsatomic import write_text


def collect(workspace, queries, code='', *, source_contains='', preview_chars=6500):
    if not isinstance(queries, list) or not 1 <= len(queries) <= 8 or any(not isinstance(q, str) or not q.strip() or len(q)>160 for q in queries):
        raise ValueError('queries는 1~8개의 짧은 검색어 문자열이어야 합니다.')
    queries = list(dict.fromkeys(q.strip() for q in queries))
    started = time.perf_counter()
    rows, matches = {}, []
    for q in queries:
        hits = store.search_chunks(q, limit=4, code=code, source_contains=source_contains)
        if source_contains and len(hits) < 3:
            seen = {r['rowid'] for r in hits}
            hits += [r for r in store.search_chunks(q, limit=4, code=code) if r['rowid'] not in seen]
        matches.append({'query': q, 'hits': [r['rowid'] for r in hits[:3]], 'more_hits': len(hits)>3,
                        'match': 'all' if any(r.get('match', 'all') == 'all' for r in hits[:3]) else ('partial' if hits else 'none')})
        rows.update((r['rowid'], r) for r in hits[:3])
    direct = set(rows)
    if rows:
        with closing(store._connect()) as con:
            for rid, row in list(rows.items()):
                identity = lambda r: (re.sub(r' p\.\d+$', '', r['source']), r['code'], r['version'], r['kind'])
                for near in con.execute('SELECT rowid,* FROM chunks WHERE rowid IN (?,?)', (rid-1, rid+1)):
                    if identity(near) == identity(row):
                        rows.setdefault(near['rowid'], dict(near))
    evidence=[]
    for rid,row in rows.items():
        text=row['text']
        evidence.append({k:row[k] for k in ('rowid','source','code','version','kind','anchor')} | {
            'id': hashlib.sha256(json.dumps([row['source'],row['version'],row['anchor'],text],ensure_ascii=False).encode()).hexdigest()[:20],
            'relation':('match' if row.get('match','all')=='all' else 'partial') if rid in direct else 'neighbor', 'text':text})
    missing=[m['query'] for m in matches if not m['hits']]
    full={'queries':matches,'evidence':evidence,'missing':missing,
          'limits':'검색 상위 3개와 같은 문서의 인접 조각입니다. relation=partial 은 검색어 일부 낱말만 맞은 조각이라 관련성을 직접 확인하세요. 예외·정의·최신 개정의 완전성을 보장하지 않습니다.',
          'seconds':round(time.perf_counter()-started,4)}
    body=json.dumps(full,ensure_ascii=False,indent=2)
    digest=hashlib.sha256(body.encode()).hexdigest()[:20]
    relative=Path('.agent-results')/('guide-'+digest+'.json')
    write_text(Path(workspace)/relative,body)
    preview=[]
    for row in sorted(evidence,key=lambda r:r['relation']!='match'):
        candidate={**full,'evidence':preview+[row],'stored':relative.as_posix()}
        if len(json.dumps(candidate,ensure_ascii=False))>preview_chars:
            continue
        preview.append(row)
    if missing:
        full['missing_note']=(f"결과 없는 검색어 {len(missing)}/{len(matches)}개. 받아 둔 안내서·규정에 이 주제가 "
                              "없을 가능성이 크다. 같은 주제를 표현만 바꿔 다시 검색하지 말고, 공시 원문"
                              "(dart_get_document find)이나 법령 원문으로 확인하라. 답에는 '받아 둔 자료에 없음'을 밝혀라.")
    return {**full,'evidence':preview,'stored':relative.as_posix(),
            'returned_chunks':len(preview),'omitted_chunks':len(evidence)-len(preview),'total_chunks':len(evidence)}

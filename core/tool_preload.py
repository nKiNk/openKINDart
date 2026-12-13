import asyncio
import math
import time

import httpx

from core.agent_policy import (JEV_TOOL_CHOICE_POLICY, JEV_PRELOAD_DEADLINE,
                               JEV_PRELOAD_MAX_TOOLS)
from core.knowledge.jev import URL


async def _choose(question, tools, key, transport):
    criteria = {t['name']: t['description'] for t in tools}
    criteria['none'] = 'No listed tool is needed or appropriate.'
    headers = {'Authorization': 'Bearer ' + key, 'ai-gateway-protocol-version': '0.0.1',
               'ai-gateway-auth-method': 'api-key', 'ai-evaluation-model-specification-version': '4',
               'ai-model-id': 'typesafe-ai/jev'}
    async with httpx.AsyncClient(headers=headers, timeout=JEV_PRELOAD_DEADLINE,
                                 transport=transport, follow_redirects=False) as client:
        r = await client.post(URL, json={'state': {'request': question[:4000]},
            'questions': {'next_tool': {'type': 'choice', 'instructions': JEV_TOOL_CHOICE_POLICY,
                                      'criteria': criteria}},
            'providerOptions': {'gateway': {'zeroDataRetention': False}}})
        r.raise_for_status()
        answer = r.json()['answers']['next_tool']
    if answer.get('type') != 'choice' or answer.get('choice') not in criteria:
        raise ValueError('Invalid choice')
    probabilities = answer['probabilities']
    if not isinstance(probabilities, dict) or set(probabilities) != set(criteria):
        raise ValueError('Invalid choice IDs')
    if any(type(p) not in (int, float) or not math.isfinite(p) or not 0 <= p <= 1
           for p in probabilities.values()):
        raise ValueError('Invalid probability')
    if not 0.98 <= sum(probabilities.values()) <= 1.02:
        raise ValueError('Invalid distribution')
    if answer['choice'] == 'none':
        return []
    return [name for name in sorted(probabilities, key=lambda n: (-probabilities[n], n))
            if name != 'none' and probabilities[name] > 0][:JEV_PRELOAD_MAX_TOOLS]


def recommend(question, tools, key, *, transport=None):
    started = time.perf_counter()
    if not question or not key or not tools:
        return {'names': [], 'status': 'skipped', 'seconds': 0.0}

    async def bounded():
        return await asyncio.wait_for(_choose(question, tools, key, transport), JEV_PRELOAD_DEADLINE)
    try:
        names = asyncio.run(bounded())
        status = 'recommended' if names else 'no_recommendation'
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError, TimeoutError):
        names, status = [], 'unavailable'
    return {'names': names, 'status': status, 'seconds': round(time.perf_counter() - started, 3)}

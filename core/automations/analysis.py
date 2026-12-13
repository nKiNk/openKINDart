from __future__ import annotations


def missing(draft):
    return [p for p in draft['params'] if not p.get('secret') and not p.get('empty_label')]


def apply(draft, fields, guidance):
    required = {p['key'] for p in missing(draft)}
    if not isinstance(fields, list) or {x.get('key') for x in fields if isinstance(x, dict)} != required or len(fields) != len(required):
        raise ValueError('모든 입력 항목의 코드 분석 결과가 필요합니다. 다시 분석하세요.')
    sources = {**draft['files'], 'SKILL.md': guidance}
    updates = {}
    for field in fields:
        label, note = field.get('empty_label'), field.get('note')
        if not isinstance(label, str) or not label.strip() or not isinstance(note, str) or not note.strip():
            raise ValueError('입력 생략 동작과 처리 범위를 구체적으로 설명해야 합니다: ' + field['key'])
        evidence = field.get('evidence')
        if not isinstance(evidence, list) or not evidence:
            raise ValueError('설명의 근거 코드가 필요합니다: ' + field['key'])
        verified = []
        for ref in evidence:
            path, quote = ref.get('file'), ref.get('quote')
            if path not in sources or not isinstance(quote, str) or not quote.strip() or quote not in sources[path]:
                raise ValueError('설명의 근거가 실제 코드·지침과 일치하지 않습니다: ' + field['key'])
            line = sources[path][:sources[path].index(quote)].count('\n') + 1
            verified.append({'file': path, 'line': line, 'quote': quote})
        if not any(ref['file'] in draft['files'] for ref in verified):
            raise ValueError('지침뿐 아니라 실제 코드 근거도 필요합니다: ' + field['key'])
        updates[field['key']] = {'empty_label': label.strip(), 'note': note.strip(), 'evidence': verified}
    for param in draft['params']:
        if param['key'] in updates:
            param.update(updates[param['key']])
    return draft

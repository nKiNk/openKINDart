import json
from pathlib import Path

FIELDS = ('target_report', 'period', 'form', 'references', 'backdata')
FILENAME = '작업개요.json'

def read_brief(base: Path) -> dict:
    path = base / FILENAME
    if not path.is_file():
        return {}
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(value, dict):
            return {}
        return {k: v for k, v in value.items() if k in FIELDS and isinstance(v, str)}
    except (ValueError, OSError):
        return {}

def write_brief(base: Path, value: dict):
    if any(k not in FIELDS or not isinstance(v, str) or len(v) > 4000 for k, v in value.items()):
        raise ValueError('작업 개요는 항목별 4,000자 이내의 텍스트로 입력하세요.')
    path = base / FILENAME
    if path.exists():
        import uuid
        history = base / '.history' / 'brief'
        history.mkdir(parents=True, exist_ok=True)
        (history / (uuid.uuid4().hex + '.json')).write_bytes(path.read_bytes())
    temp = path.with_suffix('.json.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    temp.replace(path)

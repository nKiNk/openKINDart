from pathlib import Path
from core.fsatomic import write_text


def export_client(destination):
    dst = Path(destination)
    dst.mkdir(parents=True, exist_ok=True)
    write_text(dst/'__init__.py', '')
    for name in ('client.py', 'hold.py', 'ratewindow.py'):
        write_text(dst/name, (Path(__file__).parent/name).read_text(encoding='utf-8'))

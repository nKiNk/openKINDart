import hashlib
import html
import re
from pathlib import Path

UI_DIR = Path(__file__).parent


def _asset(match):
    name = match.group(1)
    digest = hashlib.sha256((UI_DIR / "static" / name).read_bytes()).hexdigest()[:12]
    return f'/static/{name}?v={digest}'


HTML = re.sub(r'/static/([\w.-]+)', _asset,
              (UI_DIR / "page.html").read_text(encoding="utf-8"))

from server.adapters.agent.engines import install_for
for _engine in ('claude_code', 'codex', 'antigravity'):
    HTML = HTML.replace('{{INSTALL_WINDOWS_' + _engine.upper() + '}}',
                        html.escape(install_for(_engine, windows=True)['cmd']))

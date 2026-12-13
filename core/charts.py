import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

from core.processes import group_options, kill_group


def render(workspace, code, timeout=120):
    workspace = Path(workspace).resolve()
    if not isinstance(code, str) or not code.strip():
        return {'ok': False, 'error': '차트 코드가 비어 있습니다'}
    try:
        compile(code, 'chart.py', 'exec')
    except SyntaxError as error:
        return {'ok': False, 'error': f'차트 코드 {error.lineno}행: {error.msg}'}
    run_id = 'chart-' + uuid.uuid4().hex[:12]
    folder = workspace / '.cache' / 'charts' / run_id
    folder.mkdir(parents=True)
    output = workspace / '차트' / run_id
    output.mkdir(parents=True)
    script = folder / 'chart.py'
    script.write_text(code, encoding='utf-8')
    job = folder / 'job.json'
    from core.runtime import home
    cache = home() / 'cache' / ('matplotlib-app' if getattr(sys, 'frozen', False) else 'matplotlib')
    cache.mkdir(parents=True, exist_ok=True)
    job.write_text(json.dumps({'workspace': str(workspace), 'folder': str(folder), 'output': str(output), 'cache': str(cache)}, ensure_ascii=False), encoding='utf-8')
    command = ([sys.executable, '--render-chart'] if getattr(sys, 'frozen', False)
               else [sys.executable, '-c', 'import sys; from core.charts import worker; worker(sys.argv[1])']) + [str(job)]
    env = {**os.environ, 'MPLBACKEND': 'Agg', 'PYTHONUTF8': '1'}
    env.pop('PYINSTALLER_RESET_ENVIRONMENT', None)
    env['XDG_CACHE_HOME'] = str(home() / 'cache')
    env.pop('KINDART_RUN_SCRIPT', None)
    env['PYTHONPATH'] = str(Path(__file__).resolve().parents[1])
    started = time.monotonic()
    with (folder / 'execution.log').open('w', encoding='utf-8') as log:
        proc = subprocess.Popen(command, cwd=workspace, env=env, stdout=log,
                                stderr=subprocess.STDOUT, **group_options())
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            kill_group(proc)
            proc.wait()
            return {'ok': False, 'error': '차트 실행 시간 초과', 'log': str((folder/'execution.log').relative_to(workspace))}
    result = folder / 'result.json'
    if proc.returncode or not result.is_file():
        return {'ok': False, 'error': (folder/'execution.log').read_text(encoding='utf-8')[-5000:],
                'log': str((folder/'execution.log').relative_to(workspace))}
    data = json.loads(result.read_text(encoding='utf-8'))
    return {**data, **embed_lines(data.get('files') or []), 'seconds': round(time.monotonic()-started, 2),
            'code': str(script.relative_to(workspace))}


IMAGE_EXT = ('.png', '.jpg', '.jpeg')


def embed_lines(files) -> dict:
    lines = []
    for f in files:
        rel = str(f).replace('\\', '/')
        if rel.lower().endswith(IMAGE_EXT):
            lines.append(f"![{rel.rsplit('/', 1)[-1].rsplit('.', 1)[0]}]({rel})")
    if not lines:
        return {}
    return {'embed': lines, 'embed_note': '답변 본문에서 이 차트를 설명하는 자리에 embed 줄을 그대로 넣는다(경로만 적으면 화면에 그림이 안 보인다).'}


def worker(job_path):
    job = json.loads(Path(job_path).read_text(encoding='utf-8'))
    os.environ['MPLCONFIGDIR'] = job['cache']
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    from matplotlib import font_manager
    folder = Path(job['folder'])
    output = Path(job['output'])
    os.chdir(job['workspace'])
    names = {font.name for font in font_manager.fontManager.ttflist}
    font = next((name for name in ('Malgun Gothic', 'AppleGothic', 'Noto Sans CJK KR',
                 'Noto Sans KR', 'NanumGothic') if name in names), 'DejaVu Sans')
    plt.rcParams.update({'font.family': font, 'axes.unicode_minus': False,
                         'savefig.dpi': 150, 'figure.constrained_layout.use': True})
    import warnings
    warnings.filterwarnings('error', message=r'Glyph .* missing from font')
    script = folder/'chart.py'
    namespace = {'__name__': '__main__', '__file__': str(script), 'plt': plt, 'np': np,
                 'output_dir': output, 'workspace': Path(job['workspace'])}
    exec(compile(script.read_text(encoding='utf-8'), str(script), 'exec'), namespace)
    named = [p for p in output.rglob('*') if p.suffix.lower() in {'.png', '.jpg', '.jpeg'} and p.stat().st_size]
    for i, number in enumerate(plt.get_fignums(), 1):
        if named:
            break
        figure = plt.figure(number)
        for ext in ('png', 'svg'):
            figure.savefig(output/f'figure-{i}.{ext}', bbox_inches='tight')
    plt.close('all')
    files = [str(p.relative_to(job['workspace'])) for p in sorted(output.rglob('*'))
             if p.suffix.lower() in {'.png', '.svg', '.pdf'} and p.stat().st_size]
    if not files:
        raise ValueError('생성된 차트가 없습니다. plt로 figure를 만들거나 output_dir에 저장하세요.')
    (folder/'result.json').write_text(json.dumps({'ok': True, 'files': files, 'font': font,
        'matplotlib': matplotlib.__version__}, ensure_ascii=False), encoding='utf-8')


if __name__ == '__main__':
    worker(sys.argv[1])

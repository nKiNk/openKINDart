import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time

LOGIN = {'claude_code': ('claude', 'auth', 'login'),
         'anthropic': ('claude', 'auth', 'login'),
         'codex': ('codex', 'login'), 'gemini': ('gemini',), 'antigravity': ('agy',)}
NAMES = {'claude_code': 'Claude', 'anthropic': 'Claude', 'codex': 'Codex', 'antigravity': 'Antigravity',
         'openai': 'OpenAI', 'gemini': 'Gemini', 'solar': 'Solar'}
_LOCK = threading.Lock()
_OPENED = {}
AUTH_ENV = ('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_BASE_URL',
            'OPENAI_API_KEY', 'OPENAI_BASE_URL', 'GEMINI_API_KEY', 'GOOGLE_API_KEY')


def login_env(env):
    return {k: v for k, v in env.items() if k not in AUTH_ENV}


def recovery(engine, text, cli=None):
    text = str(text or '').lower()
    if any(v in text for v in ('quota', 'rate limit', 'usage limit', 'insufficient_quota', 'credit balance', 'too many requests')):
        return None
    oauth = any(v in text for v in ('oauth', 'session expired', 'not logged in', 'please log in', 'please login', '/login', 'refresh token', 'failed to authenticate', 'authentication required', 'antigravity 로그인이 필요'))
    invalid = any(v in text for v in ('invalid_api_key', 'invalid api key', 'incorrect api key', 'api key not valid', 'authentication_error', 'unauthorized', 'authentication failed', 'api 키가 없습니다', 'api 키가 설정되지'))
    invalid = invalid or bool(re.search(r"\b401\b",text))
    if not (oauth or invalid):
        return None
    if cli is None:
        cli = engine in {'claude_code','codex','antigravity'} or (oauth and engine in LOGIN)
    name = NAMES.get(engine, engine or 'LLM공급자')
    action = 'login' if cli and engine in LOGIN else 'settings'
    return {'engine': engine, 'action': action,
            'title': f'{name} 로그인이 필요합니다' if action == 'login' else f'{name} API 인증을 확인하세요',
            'message': '로그인 창에서 인증한 뒤 연결을 확인하고 요청을 다시 보내세요.' if action == 'login' else '환경설정에서 API 키와 이용 권한을 확인한 뒤 요청을 다시 보내세요.',
            'command': shlex.join(LOGIN[engine]) if action == 'login' else ''}


def for_work(work):
    if work.get('status') not in {'실패', '보류'}:
        return None
    engine = str(work.get('run_engine') or '').split(' · ')[0].split(' ')[0]
    activity = work.get('activity') or []
    if not engine:
        for item in reversed(activity):
            if item.get('role') == 'system':
                match = re.search(r'에이전트 실행:\s*(claude_code|anthropic|codex|antigravity|gemini|openai|solar)\b', str(item.get('text') or ''))
                if match:
                    engine = match.group(1)
                    break
    errors = []
    for item in reversed(activity):
        if item.get('role') == 'user':
            break
        if item.get('role') == 'system':
            errors.append(str(item.get('text') or ''))
    mode = work.get('run_transport')
    return recovery(engine, '\n'.join(errors), cli=(mode == 'cli') if mode else None)


INSTALLABLE = ('claude_code', 'codex', 'antigravity')


def _open_windows_script(script, env):
    clean = {k: v for k, v in env.items() if k.casefold() != 'psmodulepath'}
    root = Path(env.get('SystemRoot') or env.get('SYSTEMROOT') or r'C:\Windows')
    launcher = script.with_suffix('.cmd')
    launcher.write_text('@echo off\n'
                        '"%SystemRoot%\\System32\\WindowsPowerShell\\v1.0\\powershell.exe" '
                        '-NoProfile -ExecutionPolicy Bypass -File "%~dp0' + script.name + '"\n',
                        encoding='ascii', newline='\r\n')
    subprocess.Popen([str(root / 'System32' / 'cmd.exe'), '/d', '/v:off', '/k', launcher.name],
                     cwd=script.parent, env=clean, creationflags=getattr(subprocess, 'CREATE_NEW_CONSOLE', 0))


def install_script(engine, platform=None):
    from server.adapters.agent.engines import CLI_INSTALL
    if engine not in INSTALLABLE:
        raise ValueError('설치 창은 Claude Code·Codex·Antigravity 구독에서만 엽니다. LLM공급자 API는 환경설정에서 키를 넣으세요.')
    plat = platform or sys.platform
    ins = CLI_INSTALL[engine]
    login = list(LOGIN[engine][1:])
    if plat == 'win32':
        if not ins.get('bin_win'):
            fresh = ("$env:Path = [Environment]::GetEnvironmentVariable('Path','User') + ';' + "
                     "[Environment]::GetEnvironmentVariable('Path','Machine') + ';' + $env:Path")
            return ins['win_ps'] + '; ' + fresh + '; & ' + ' '.join(LOGIN[engine])
        exe = ins['bin_win']
        return ins['win_ps'] + '; & "' + exe + '" ' + ' '.join(login)
    if not ins.get('bin_mac'):
        return ins['mac'] + ' && "${SHELL:-/bin/bash}" -lic ' + shlex.quote(shlex.join(LOGIN[engine]))
    exe = ins['bin_mac'].replace('~', '"$HOME"', 1)
    return ins['mac'] + ' && ' + exe + ' ' + shlex.join(login)


def open_install(engine):
    from server.adapters.agent.engines import WINDOWS_INSTALL_PRELUDE
    command = install_script(engine)
    with _LOCK:
        key = 'install:' + engine
        if time.monotonic() - _OPENED.get(key, -1000) < 10:
            return {'ok': True, 'message': '이미 설치 창을 열었습니다. 열린 창을 확인하세요.'}
        folder = Path(tempfile.mkdtemp(prefix='kindart-install-'))
        env = login_env(os.environ)
        done = '설치와 로그인이 끝나면 이 창을 닫고 KINDart에서 [지금 확인]을 누르세요.'
        if sys.platform == 'darwin':
            script = folder / 'install.command'
            script.write_text('#!/bin/bash\ncd '+shlex.quote(str(folder))+'\nunset '+' '.join(AUTH_ENV)+'\n'
                              + command + '\nprintf "\\n'+done+'\\n"\n', encoding='utf-8')
            script.chmod(0o700)
            subprocess.run(['open', '-a', 'Terminal', str(script)], check=True, timeout=10, env=env, capture_output=True)
        elif sys.platform == 'win32':
            script = folder / 'install.ps1'
            script.write_text("$ErrorActionPreference = 'Stop'\ntry {\n" + WINDOWS_INSTALL_PRELUDE + command
                              + "\nWrite-Host ''\nWrite-Host '" + done
                              + "'\n} catch { Write-Host ('설치 실패: ' + $_.Exception.Message) -ForegroundColor Red }\n",
                              encoding='utf-8-sig')
            _open_windows_script(script, env)
        else:
            terminal = next((x for x in ('x-terminal-emulator', 'gnome-terminal', 'konsole', 'xterm') if shutil.which(x)), None)
            if not terminal:
                raise ValueError('터미널을 찾지 못했습니다. 표시된 설치 명령을 직접 실행하세요.')
            subprocess.Popen([terminal, '--' if terminal == 'gnome-terminal' else '-e', 'bash', '-c', command + '; exec bash'],
                             cwd=folder, env=env, start_new_session=True)
        _OPENED[key] = time.monotonic()
    return {'ok': True, 'message': '설치 창을 열었습니다. 설치와 로그인을 마친 뒤 [지금 확인]을 누르세요.'}


def open_login(engine):
    from server.adapters.agent.engines import resolve_cli
    if engine not in LOGIN:
        raise ValueError('로그인 창을 지원하지 않는 LLM공급자입니다. 환경설정에서 API 키를 확인하세요.')
    args = list(LOGIN[engine])
    exe = resolve_cli(args[0])
    if not exe:
        raise ValueError(f'{args[0]} CLI가 설치되어 있지 않습니다. 환경설정 → AI 에이전트에서 [설치]를 누르세요.')
    args[0] = exe
    with _LOCK:
        if time.monotonic() - _OPENED.get(engine, -1000) < 10:
            return {'ok': True, 'message': '이미 로그인 창을 열었습니다. 열린 창을 확인하세요.'}
        folder = Path(tempfile.mkdtemp(prefix='kindart-login-'))
        env = login_env(os.environ)
        if sys.platform == 'darwin':
            script = folder / 'login.command'
            script.write_text('#!/bin/sh\ncd '+shlex.quote(str(folder))+'\nexport PATH='+shlex.quote(env.get('PATH', ''))+'\nunset '+' '.join(AUTH_ENV)+'\n'+shlex.join(args)+'\nprintf "\\n로그인 창을 닫고 KINDart에서 연결을 확인하세요.\\n"\n', encoding='utf-8')
            script.chmod(0o700)
            subprocess.run(['open','-a','Terminal',str(script)],check=True,timeout=10,env=env,capture_output=True)
        elif sys.platform == 'win32':
            quote = lambda v: "'" + str(v).replace("'", "''") + "'"
            command = '& ' + ' '.join(quote(v) for v in args)
            script = folder / 'login.ps1'
            script.write_text(command + "\n", encoding='utf-8-sig')
            _open_windows_script(script, env)
        else:
            terminal = next((x for x in ('x-terminal-emulator','gnome-terminal','konsole','xterm') if shutil.which(x)), None)
            if not terminal:
                raise ValueError('터미널을 찾지 못했습니다. 표시된 로그인 명령을 직접 실행하세요.')
            subprocess.Popen([terminal, '--' if terminal=='gnome-terminal' else '-e', *args],cwd=folder,env=env,start_new_session=True)
        _OPENED[engine] = time.monotonic()
    hint = ' 열린 Gemini 창에서 /auth를 입력해 로그인하세요.' if engine=='gemini' else ''
    return {'ok': True, 'message': '로그인 창을 열었습니다. 인증 후 연결 확인을 누르세요.' + hint}

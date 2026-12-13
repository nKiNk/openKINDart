from __future__ import annotations

from contextlib import closing
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import sqlite3
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET


def home():
    if __package__ == 'core.dart':
        from core.runtime import home as runtime_home
        return runtime_home()
    return Path(os.environ.get('KINDART_HOME') or Path.home() / '.kindart')


def keys(value=None, env=None):
    if value is None:
        source = os.environ if env is None else env
        value = source.get('OPENDART_API_KEY', '')
        if __package__ == 'core.dart':
            from core.settings_store import load_secrets
            value = [value, load_secrets().get('opendart_api_keys', [])]
    def flatten(v):
        if isinstance(v, (list, tuple)):
            for x in v:
                yield from flatten(x)
        else:
            yield from re.split(r'[,\n\r]+', str(v or ''))
    return list(dict.fromkeys(k for x in flatten(value) if (k := x.strip().strip('\"\'')) and '입력' not in k))


class DartError(RuntimeError):
    def __init__(self, status, message):
        self.status = status
        super().__init__(f'OpenDART {status}: {message}')


def _db():
    home().mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(home()/'opendart_keys.db', timeout=30, isolation_level=None)
    c.execute('CREATE TABLE IF NOT EXISTS keys (id TEXT PRIMARY KEY, used INTEGER DEFAULT 0, until REAL DEFAULT 0, status TEXT DEFAULT "")')
    c.execute('CREATE TABLE IF NOT EXISTS usage (day TEXT, api TEXT, n INTEGER, PRIMARY KEY(day,api))')
    c.execute('CREATE TABLE IF NOT EXISTS recovery (id INTEGER PRIMARY KEY CHECK(id=1), generation INTEGER NOT NULL, pending_until REAL NOT NULL)')
    c.execute('INSERT OR IGNORE INTO recovery VALUES(1,0,0)')
    return c


def note_call(api, n=1):
    with closing(_db()) as c:
        c.execute('INSERT INTO usage VALUES (?,?,?) ON CONFLICT(day,api) DO UPDATE SET n=n+excluded.n',
                  (time.strftime('%Y-%m-%d'), api, n))


def usage_history():
    with closing(_db()) as c:
        rows = c.execute('SELECT day,api,n FROM usage').fetchall()
    result = {}
    try:
        result = json.loads((home()/'api_calls.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        pass
    for day, api, n in rows:
        group = result.setdefault(day, {})
        group[api] = group.get(api, 0) + n
    return result


def _id(key):
    return hashlib.sha256(key.encode()).hexdigest()


def _select(pool, tried):
    c = _db()
    try:
        c.execute('BEGIN IMMEDIATE')
        eligible = []
        for i, key in enumerate(pool):
            ident = _id(key)
            c.execute('INSERT OR IGNORE INTO keys(id) VALUES (?)', (ident,))
            used, until = c.execute('SELECT used, until FROM keys WHERE id=?', (ident,)).fetchone()
            if key not in tried and until <= time.time():
                eligible.append((used, i, key))
        if not eligible:
            raise DartError('keys_unavailable', '사용 가능한 인증키가 없습니다. 키 상태와 요청 한도를 확인하세요.')
        key = min(eligible)[2]
        seq = c.execute('SELECT COALESCE(MAX(used),0)+1 FROM keys').fetchone()[0]
        c.execute('UPDATE keys SET used=? WHERE id=?', (seq, _id(key)))
        c.execute('COMMIT')
        return key
    finally:
        c.close()


def _exclude(key, status):
    seconds = {'020': 3600, 'connection_reset': 120}.get(status, 43200)
    with closing(_db()) as c:
        c.execute('UPDATE keys SET until=?,status=? WHERE id=?', (time.time() + seconds, status, _id(key)))


_CTX = None
_PROXY = None
_LOCAL = threading.local()


class _Stale(Exception):
    pass


def _context():
    global _CTX
    if _CTX is None:
        context = ssl.create_default_context()
        try:
            import certifi
            context.load_verify_locations(certifi.where())
        except ImportError:
            pass
        _CTX = context
    return _CTX


def _proxied():
    global _PROXY
    if _PROXY is None:
        _PROXY = bool(urllib.request.getproxies().get('https'))
    return _PROXY


def _send(url, timeout):
    headers = {'User-Agent': 'KINDart'}
    if _proxied():
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout, context=_context()) as response:
            return response.read()
    parsed = urllib.parse.urlparse(url)
    conn = getattr(_LOCAL, 'conn', None)
    reused = conn is not None
    if conn is None:
        conn = http.client.HTTPSConnection(parsed.hostname, timeout=timeout, context=_context())
        _LOCAL.conn = conn
    elif conn.sock is not None:
        conn.sock.settimeout(timeout)
    try:
        conn.request('GET', parsed.path + ('?' + parsed.query if parsed.query else ''), headers=headers)
        response = conn.getresponse()
        body = response.read()
    except Exception:
        conn.close()
        _LOCAL.conn = None
        if reused:
            raise _Stale() from None
        raise
    if response.will_close:
        conn.close()
        _LOCAL.conn = None
    if response.status >= 400:
        raise urllib.error.HTTPError(url, response.status, response.reason, response.headers, None)
    if 300 <= response.status < 400:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout, context=_context()) as again:
            return again.read()
    return body


def _decode(endpoint, raw):
    try:
        if endpoint.endswith('.json'):
            result = json.loads(raw.decode('utf-8-sig'))
            status = str(result.get('status', 'invalid'))
        else:
            result = raw
            status = '000' if raw.startswith(b'PK') else (ET.fromstring(raw).findtext('status') or 'invalid')
        return result, status
    except (ValueError, AttributeError, ET.ParseError):
        raise DartError('invalid', '응답 형식을 확인할 수 없습니다.') from None


def _wait_recovery():
    from . import hold
    while True:
        hold.check()
        with closing(_db()) as c:
            generation, pending = c.execute('SELECT generation,pending_until FROM recovery WHERE id=1').fetchone()
            if not pending:
                return generation
            if pending < time.time():
                hold.set_hold('교체 키 시험 응답 시간 초과', cause='probe_timeout')
                c.execute('UPDATE recovery SET pending_until=0 WHERE id=1 AND generation=? AND pending_until=?',
                          (generation, pending))
        time.sleep(.05)


def _probe_after_reset(endpoint, params, pool, failed_key, generation, timeout, send):
    from . import hold, ratewindow
    with closing(_db()) as c:
        c.execute('BEGIN IMMEDIATE')
        current, pending = c.execute('SELECT generation,pending_until FROM recovery WHERE id=1').fetchone()
        owner = current == generation and not pending
        if owner:
            c.execute('UPDATE recovery SET generation=generation+1,pending_until=? WHERE id=1',
                      (time.time() + timeout + ratewindow.WINDOW_SECONDS + 30,))
        c.execute('COMMIT')
    if not owner:
        _wait_recovery()
        return None
    try:
        try:
            alternate = _select(pool, {failed_key})
            _exclude(failed_key, 'connection_reset')
        except DartError:
            alternate = failed_key
            time.sleep(1.0)
        same = alternate == failed_key
        url = 'https://opendart.fss.or.kr/api/' + endpoint + '?' + urllib.parse.urlencode({**params, 'crtfc_key': alternate})
        conn = getattr(_LOCAL, 'conn', None)
        if conn is not None:
            conn.close()
            _LOCAL.conn = None
        ratewindow.acquire()
        hold.check()
        note_call(endpoint.split('.')[0])
        import logging
        log = logging.getLogger(__name__)
        try:
            raw = (send or _send)(url, timeout)
        except hold.OpenDartHeld:
            raise
        except Exception as exc:
            cause = ('network' if hold.is_dns_error(exc)
                     else 'reset_twice' if hold.is_reset_error(exc, chain=False) else 'transport')
            hold.set_hold(f'{endpoint}: {type(exc).__name__}', cause=cause, where=endpoint)
            log.warning('OpenDART %s: %s 시험도 실패(%s) → %s', endpoint, '같은 키' if same else '교체 키',
                        type(exc).__name__, hold.message())
            raise DartError('transport', f'{endpoint} ' + ('주소 조회 실패: ' if cause == 'network' else '연결 끊김: ') + hold.message()) from None
        result, status = _decode(endpoint, raw)
        if status in {'010', '011', '012', '020', '901'}:
            _exclude(alternate, status)
            meaning = {'020': '요청 한도 초과'}.get(status, '인증키 오류')
            log.warning('OpenDART %s: 연결 끊김 뒤 %s 시험 키가 %s(%s)', endpoint, '같은' if same else '교체', meaning, status)
            raise DartError(status, f'연결이 끊긴 뒤 {"같은" if same else "교체"} 키로 시험했더니 {meaning}({status})입니다. 정지는 걸지 않았습니다.')
        if status not in {'000', '013', '014'}:
            meaning = {'021': '한 번에 조회할 수 있는 회사 수를 초과했습니다. 조회 범위를 나누세요.',
                       '100': '조회 조건이 올바르지 않습니다.', '800': '서비스 점검 중입니다.'}.get(status, '요청을 처리하지 못했습니다.')
            raise DartError(status, meaning)
        log.info('OpenDART %s: %s 시험 성공, 수집 재개', endpoint, '같은 키 새 연결' if same else '교체 키')
        return result, status
    finally:
        with closing(_db()) as c:
            c.execute('UPDATE recovery SET pending_until=0 WHERE id=1 AND generation=?', (generation + 1,))


def request(endpoint, params=None, *, api_keys=None, env=None, timeout=60, send=None):
    from . import hold, ratewindow
    _wait_recovery()
    pool = keys(api_keys, env)
    if not pool:
        raise DartError('no_key', '환경설정에서 API 키를 등록하세요.')
    if not re.fullmatch(r'[A-Za-z0-9_]+\.(json|xml)', endpoint):
        raise ValueError('OpenDART endpoint 형식 오류')
    params = dict(params or {})
    params.pop('crtfc_key', None)
    tried = set()
    while len(tried) < len(pool):
        generation = _wait_recovery()
        key = _select(pool, tried)
        try:
            decoded = None
            for attempt in (1, 2):
                with ratewindow.slot():
                    current = _wait_recovery()
                    if current != generation:
                        key = _select(pool, tried)
                    generation = current
                    tried.add(key)
                    url = 'https://opendart.fss.or.kr/api/' + endpoint + '?' + urllib.parse.urlencode({**params, 'crtfc_key': key})
                    note_call(endpoint.split('.')[0])
                    try:
                        raw = (send or _send)(url, timeout)
                        break
                    except _Stale:
                        if attempt == 2:
                            raise ConnectionError('다시 맺은 연결도 끊겼습니다') from None
                    except socket.gaierror:
                        if attempt == 2:
                            raise
                        time.sleep(1.0)
        except hold.OpenDartHeld:
            raise
        except DartError:
            raise
        except Exception as exc:
            if hold.is_reset_error(exc):
                decoded = _probe_after_reset(endpoint, params, pool, key, generation, timeout, send)
                if decoded is None:
                    tried.clear()
                    continue
            else:
                why = '주소 조회 실패: 이 PC 의 네트워크 문제' if hold.is_dns_error(exc) else type(exc).__name__
                raise DartError('transport', f'{endpoint} 연결 실패 ({why})') from None
        result, status = decoded if decoded is not None else _decode(endpoint, raw)
        if status in {'010', '011', '012', '020', '901'}:
            _exclude(key, status)
            continue
        if status not in {'000', '013'}:
            meaning = {'021': '한 번에 조회할 수 있는 회사 수를 초과했습니다. 조회 범위를 나누세요.',
                       '100': '조회 조건이 올바르지 않습니다.', '014': '파일이 존재하지 않습니다.',
                       '800': '서비스 점검 중입니다.'}.get(status, '요청을 처리하지 못했습니다.')
            raise DartError(status, meaning)
        return result
    raise DartError('keys_unavailable', '모든 인증키가 요청 제한 또는 인증 오류를 반환했습니다.')


def request_url(url, timeout=60):
    parsed = urllib.parse.urlparse(url)
    if parsed.hostname != 'opendart.fss.or.kr':
        raise ValueError('OpenDART 주소만 허용합니다')
    params = dict(urllib.parse.parse_qsl(parsed.query))
    pool = params.pop('crtfc_key', None)
    return request(parsed.path.rsplit('/', 1)[-1], params, api_keys=pool, timeout=timeout)

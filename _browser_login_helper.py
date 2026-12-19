"""
Standalone script spawned as a subprocess by the main app.
Opens kick.com/login in a native WebView2 window.
"""
import faulthandler
import json
import logging
import os
import re
import sys
import threading
import time
import traceback

if getattr(sys, 'frozen', False):
    _APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    _APP_DIR = os.path.dirname(os.path.abspath(__file__))

_LOG_FILE = os.path.join(_APP_DIR, 'crash.log')
_LOG = logging.getLogger('LoginHelper')
_LOG.setLevel(logging.DEBUG)
try:
    class _FlushHandler(logging.FileHandler):
        def emit(self, record):
            super().emit(record)
            self.flush()

    _fh = _FlushHandler(_LOG_FILE, mode='a', encoding='utf-8')
    _fh.setFormatter(logging.Formatter(
        '%(asctime)s [%(levelname)s] [%(threadName)s] LoginHelper: %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S',
    ))
    _LOG.addHandler(_fh)
    _fault_fh = open(_LOG_FILE, 'a', encoding='utf-8', buffering=1)
    faulthandler.enable(file=_fault_fh, all_threads=True)
except Exception:
    pass


def _sys_hook(exc_type, exc_value, exc_tb):
    _LOG.critical('Uncaught exception:\n%s', ''.join(traceback.format_exception(exc_type, exc_value, exc_tb)))


def _thread_hook(args):
    _LOG.critical(
        'Uncaught thread exception:\n%s',
        ''.join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)),
    )


sys.excepthook = _sys_hook
threading.excepthook = _thread_hook

try:
    import webview
except ImportError:
    _LOG.error('pywebview is not installed')
    print('ERROR: pywebview is not installed', file=sys.stderr)
    sys.exit(2)

# ── URL patterns ──────────────────────────────────────────────────────────────

_STILL_AUTHING = re.compile(
    r'accounts\.google\.|appleid\.apple\.|idmsa\.apple\.|'
    r'kick\.com/login|kick\.com/register|kick\.com/auth|'
    r'/oauth|/sso|/callback|/authorize',
    re.IGNORECASE,
)

_KICK_DOMAIN = re.compile(r'https?://(www\.)?kick\.com', re.IGNORECASE)

_TOKEN_KEYS = (
    'session_token',
    'kick_session',
    'laravel_session',
    'auth_token',
    'access_token',
    'token',
)

# ── globals ───────────────────────────────────────────────────────────────────

_done = threading.Event()
_result: dict = {}

# ── helpers ───────────────────────────────────────────────────────────────────

def _is_logged_in_url(url: str) -> bool:
    if not url:
        return False
    if not _KICK_DOMAIN.match(url):
        return False
    if _STILL_AUTHING.search(url):
        return False
    return True


def _harvest(window) -> dict:
    """Collect every auth artifact we can find from the webview."""
    bag: dict[str, str] = {}

    try:
        for c in (window.get_cookies() or []):
            if isinstance(c, dict):
                name, val = c.get('name', ''), c.get('value', '')
            else:
                name, val = getattr(c, 'name', ''), getattr(c, 'value', '')
            if name and val:
                bag[name] = val
    except Exception as exc:
        _LOG.warning('get_cookies error: %s', exc)

    try:
        raw = window.evaluate_js('document.cookie') or ''
        for part in raw.split(';'):
            part = part.strip()
            if '=' in part:
                k, v = part.split('=', 1)
                bag.setdefault(k.strip(), v.strip())
    except Exception as exc:
        _LOG.warning('document.cookie error: %s', exc)

    try:
        js = (
            '(function(){'
            '  var o={};'
            '  for(var i=0;i<localStorage.length;i++){'
            '    var k=localStorage.key(i);'
            '    o[k]=localStorage.getItem(k);'
            '  }'
            '  return JSON.stringify(o);'
            '})()'
        )
        raw_ls = window.evaluate_js(js)
        if raw_ls:
            ls = json.loads(raw_ls)
            for k, v in ls.items():
                if v and isinstance(v, str) and len(v) > 10:
                    bag[f'__ls_{k}'] = v
    except Exception as exc:
        _LOG.warning('localStorage error: %s', exc)

    try:
        js = (
            '(function(){'
            '  var o={};'
            '  for(var i=0;i<sessionStorage.length;i++){'
            '    var k=sessionStorage.key(i);'
            '    o[k]=sessionStorage.getItem(k);'
            '  }'
            '  return JSON.stringify(o);'
            '})()'
        )
        raw_ss = window.evaluate_js(js)
        if raw_ss:
            ss = json.loads(raw_ss)
            for k, v in ss.items():
                if v and isinstance(v, str) and len(v) > 10:
                    bag[f'__ss_{k}'] = v
    except Exception as exc:
        _LOG.warning('sessionStorage error: %s', exc)

    return bag


def _promote_token(bag: dict) -> dict | None:
    if not bag:
        return None

    for key in _TOKEN_KEYS:
        if bag.get(key) and len(bag[key]) > 20:
            bag['session_token'] = bag[key]
            return bag

    for prefix in ('__ls_', '__ss_'):
        for key in _TOKEN_KEYS:
            full = f'{prefix}{key}'
            if bag.get(full) and len(bag[full]) > 20:
                bag['session_token'] = bag[full]
                return bag

    for val in bag.values():
        if isinstance(val, str) and val.startswith('eyJ') and len(val) > 50:
            bag['session_token'] = val
            return bag

    for key, val in bag.items():
        if (
            isinstance(val, str)
            and len(val) > 40
            and 'xsrf' not in key.lower()
            and 'csrf' not in key.lower()
        ):
            bag['session_token'] = val
            return bag

    return None


# ── polling thread ────────────────────────────────────────────────────────────

def _poll(window: webview.Window):
    last_url = ''
    time.sleep(1.5)

    while not _done.is_set():
        time.sleep(0.8)
        try:
            url = window.get_current_url() or ''

            if url == last_url:
                continue
            last_url = url
            _LOG.info('Navigated to: %s', url)

            if not _is_logged_in_url(url):
                continue

            time.sleep(1.5)

            bag = _harvest(window)
            result = _promote_token(bag)

            if result:
                global _result
                _result = result
                _done.set()
                _LOG.info('Auth token harvested (%d keys)', len(result))
                window.destroy()
        except Exception as exc:
            _LOG.warning('Poll error: %s', exc)


# ── main ──────────────────────────────────────────────────────────────────────

def main():
    _LOG.info('Starting WebView2 login window')
    window = webview.create_window(
        'Sign in to Kick.com',
        'https://kick.com/login',
        width=520,
        height=720,
        resizable=True,
    )

    def on_start():
        t = threading.Thread(target=_poll, args=(window,), daemon=True)
        t.start()

    try:
        webview.start(on_start, gui='edgechromium')
    except Exception as exc:
        _LOG.warning('edgechromium start failed (%s), falling back to default gui', exc)
        webview.start(on_start)

    if _done.is_set() and _result:
        print(json.dumps(_result))
        sys.stdout.flush()
        sys.exit(0)
    else:
        _LOG.info('Login window closed without token')
        sys.exit(1)


if __name__ == '__main__':
    main()

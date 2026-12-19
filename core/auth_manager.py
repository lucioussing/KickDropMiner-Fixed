import json
import os
import threading
from core.logger import APP_DIR, get_logger

_SESSION_FILE = os.path.join(APP_DIR, 'session.json')
_LOCK = threading.RLock()
_LOG = get_logger('KickDropMiner.auth')

# Checked in order when looking for the auth bearer token
_TOKEN_KEYS = (
    'session_token',
    'kick_session',
    'laravel_session',
    'auth_token',
    'access_token',
    'token',
)


def save_session(cookies: dict):
    with _LOCK:
        tmp_path = _SESSION_FILE + '.tmp'
        try:
            with open(tmp_path, 'w', encoding='utf-8') as f:
                json.dump(cookies, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, _SESSION_FILE)
            _LOG.info('Saved session.json (%d keys)', len(cookies or {}))
        except Exception as exc:
            _LOG.exception('Failed to save session.json: %s', exc)
            raise


def load_session() -> dict | None:
    with _LOCK:
        if not os.path.exists(_SESSION_FILE):
            return None
        try:
            with open(_SESSION_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
            if not isinstance(data, dict):
                _LOG.warning('session.json root is not a JSON object (type=%s)', type(data).__name__)
                return None
            return data
        except Exception as exc:
            _LOG.error('Failed to read session.json: %s', exc)
            return None


def clear_session():
    with _LOCK:
        if os.path.exists(_SESSION_FILE):
            try:
                os.remove(_SESSION_FILE)
                _LOG.info('Cleared session.json')
            except Exception as exc:
                _LOG.error('Failed to remove session.json: %s', exc)


def get_session_token() -> str | None:
    """
    Return the best available auth token from the saved session,
    regardless of which key it was stored under.
    """
    data = load_session()
    if not data:
        return None

    # Named candidates first
    for key in _TOKEN_KEYS:
        val = data.get(key)
        if val and isinstance(val, str) and len(val) > 20:
            return val

    # localStorage / sessionStorage prefixed copies
    for prefix in ('__ls_', '__ss_'):
        for key in _TOKEN_KEYS:
            val = data.get(f'{prefix}{key}')
            if val and isinstance(val, str) and len(val) > 20:
                return val

    # Any JWT-shaped value
    for val in data.values():
        if isinstance(val, str) and val.startswith('eyJ') and len(val) > 50:
            return val

    return None


def is_logged_in() -> bool:
    return get_session_token() is not None

import asyncio
import os
import random
import time
import urllib.request
from curl_cffi import requests, AsyncSession, CurlHttpVersion
from core.logger import get_logger

_LOG = get_logger('KickDropMiner.api')

# Let curl_cffi's impersonate='chrome' provide matching User-Agent and Sec-Ch-Ua
_IMPERSONATE = 'chrome'
_HTTP_V1_1 = getattr(CurlHttpVersion, 'V1_1', getattr(CurlHttpVersion, 'v1_1', None))
_LAST_LOGGED_PROXY = object()

DEFAULT_HEADERS = {
    'Accept': 'application/json, text/plain, */*',
    'Accept-Language': 'en-US,en;q=0.9',
    'Referer': 'https://kick.com/',
    'Origin': 'https://kick.com',
    'DNT': '1',
    'Sec-Fetch-Dest': 'empty',
    'Sec-Fetch-Mode': 'cors',
    'Sec-Fetch-Site': 'same-origin',
}

_AUTH_HEADERS = {
    'Accept': 'application/json',
    'Accept-Language': 'en-US,en;q=0.9',
    'X-Client-Token': 'e1393935a959b4020a4491574f6490129f678acdaa92760471263db43487f823',
    'Referer': 'https://kick.com/',
    'Origin': 'https://kick.com',
    'Sec-Fetch-Dest': 'empty',
    'Sec-Fetch-Mode': 'cors',
    'Sec-Fetch-Site': 'same-site',
}

_WS_HEADERS = {
    'Origin': 'https://kick.com',
    'Referer': 'https://kick.com/',
    'Accept-Language': 'en-US,en;q=0.9',
}


def _resolve_proxy_url() -> str | None:
    """Resolve proxy from env vars first, then Windows/OS system proxy settings."""
    for key in ('HTTPS_PROXY', 'https_proxy', 'ALL_PROXY', 'all_proxy', 'HTTP_PROXY', 'http_proxy'):
        val = (os.environ.get(key) or '').strip()
        if val:
            return val if '://' in val else f'http://{val}'

    try:
        sys_proxies = urllib.request.getproxies() or {}
        # Prefer 'http' first: on Windows, getproxies() labels local HTTP proxies as
        # 'https://127.0.0.1:port' under 'https', which makes libcurl attempt TLS to the proxy.
        raw = (
            sys_proxies.get('http')
            or sys_proxies.get('https')
            or sys_proxies.get('all')
            or sys_proxies.get('socks')
        )
        if raw:
            raw = raw.strip()
            if '://' not in raw:
                raw = f'http://{raw}'
            low = raw.lower()
            if low.startswith('https://127.0.0.1') or low.startswith('https://localhost'):
                raw = 'http://' + raw[len('https://'):]
            return raw
    except Exception as exc:
        _LOG.warning('Failed to inspect system proxy: %s', exc)

    return None


def _get_proxies() -> dict | None:
    global _LAST_LOGGED_PROXY
    url = _resolve_proxy_url()
    if url != _LAST_LOGGED_PROXY:
        _LAST_LOGGED_PROXY = url
        if url:
            _LOG.info('Using proxy for Kick API: %s', url)
        else:
            _LOG.info('No system/env proxy detected; using direct connection')
    if not url:
        return None
    return {'http': url, 'https': url, 'all': url}


def _new_session() -> requests.Session:
    kwargs = {'impersonate': _IMPERSONATE}
    proxies = _get_proxies()
    if proxies:
        kwargs['proxies'] = proxies
    return requests.Session(**kwargs)


def _new_async_session() -> AsyncSession:
    kwargs = {'impersonate': _IMPERSONATE}
    proxies = _get_proxies()
    if proxies:
        kwargs['proxies'] = proxies
    return AsyncSession(**kwargs)


def _authed_session(session_token: str) -> requests.Session:
    s = _new_session()
    s.headers.update({**_AUTH_HEADERS, 'Authorization': f'Bearer {session_token}'})
    return s


def _preview(text: str, limit: int = 180) -> str:
    return (text or '').replace('\n', ' ').strip()[:limit]


# ── Public (no auth) ──────────────────────────────────────────────────────────

def get_all_campaigns() -> dict:
    url = 'https://web.kick.com/api/v1/drops/campaigns'
    last_exc = None

    for attempt in range(3):
        use_h1 = attempt > 0 and _HTTP_V1_1 is not None
        s = _new_session()
        t0 = time.time()
        try:
            req_kwargs = {'headers': DEFAULT_HEADERS, 'timeout': 45}
            if use_h1:
                req_kwargs['http_version'] = _HTTP_V1_1
            response = s.get(url, **req_kwargs)
            elapsed = time.time() - t0
            if response.status_code != 200:
                _LOG.warning(
                    'get_all_campaigns attempt %d (h1=%s) HTTP %s in %.2fs: %s',
                    attempt + 1, use_h1, response.status_code, elapsed, _preview(response.text),
                )
                last_exc = RuntimeError(f'Kick campaigns API returned HTTP {response.status_code}')
            else:
                _LOG.info(
                    'get_all_campaigns succeeded on attempt %d (h1=%s, %d bytes, %.2fs)',
                    attempt + 1, use_h1, len(response.content), elapsed,
                )
                return response.json()
        except Exception as exc:
            elapsed = time.time() - t0
            _LOG.warning(
                'get_all_campaigns attempt %d (h1=%s) failed in %.2fs: %s',
                attempt + 1, use_h1, elapsed, exc,
            )
            last_exc = exc
        finally:
            s.close()

        if attempt < 2:
            time.sleep(2)

    raise last_exc or RuntimeError('Failed to fetch Kick campaigns')


def get_random_stream_from_category(category_id: int, limit: int = 10) -> dict:
    url = (
        f'https://web.kick.com/api/v1/livestreams'
        f'?limit={limit}&sort=viewer_count_desc&category_id={category_id}'
    )
    result = {'username': None, 'channel_id': None}
    for attempt in range(2):
        s = _new_session()
        try:
            req_kwargs = {'headers': DEFAULT_HEADERS, 'timeout': 30}
            if attempt > 0 and _HTTP_V1_1 is not None:
                req_kwargs['http_version'] = _HTTP_V1_1
            response = s.get(url, **req_kwargs)
            if response.status_code != 200:
                _LOG.warning(
                    'get_random_stream_from_category(%s) HTTP %s: %s',
                    category_id, response.status_code, _preview(response.text),
                )
                continue
            data = response.json()
            if isinstance(data, dict) and isinstance(data.get('data'), dict):
                streams = data['data'].get('livestreams') or []
                if isinstance(streams, list) and streams:
                    max_idx = min(4, len(streams) - 1)
                    idx = random.randint(1, max_idx) if max_idx >= 1 else 0
                    item = streams[idx] if isinstance(streams[idx], dict) else {}
                    channel = item.get('channel') or {}
                    if isinstance(channel, dict):
                        result['username'] = channel.get('username')
                        result['channel_id'] = channel.get('id')
            return result
        except Exception as exc:
            _LOG.error(
                'get_random_stream_from_category(%s) attempt %d error: %s',
                category_id, attempt + 1, exc,
            )
        finally:
            s.close()
    return result


def get_channel_id(channel_name: str) -> int | None:
    for attempt in range(3):
        s = _new_session()
        try:
            s.headers.update(DEFAULT_HEADERS)
            req_kwargs = {'timeout': 25}
            if attempt > 0 and _HTTP_V1_1 is not None:
                req_kwargs['http_version'] = _HTTP_V1_1
            r = s.get(f'https://kick.com/api/v2/channels/{channel_name}', **req_kwargs)
            if r.status_code == 200:
                payload = r.json()
                if isinstance(payload, dict):
                    return payload.get('id')
            else:
                _LOG.warning(
                    'get_channel_id(%s) attempt %d HTTP %s: %s',
                    channel_name, attempt + 1, r.status_code, _preview(r.text),
                )
        except Exception as exc:
            _LOG.warning('get_channel_id(%s) attempt %d error: %s', channel_name, attempt + 1, exc)
        finally:
            s.close()
        time.sleep(2)
    return None


# ── Authenticated ─────────────────────────────────────────────────────────────

def get_drops_progress(session_token: str) -> dict | None:
    for attempt in range(3):
        s = _authed_session(session_token)
        try:
            req_kwargs = {'timeout': 30}
            if attempt > 0 and _HTTP_V1_1 is not None:
                req_kwargs['http_version'] = _HTTP_V1_1
            r = s.get('https://web.kick.com/api/v1/drops/progress', **req_kwargs)
            if r.status_code == 200:
                return r.json()
            _LOG.warning(
                'get_drops_progress attempt %d HTTP %s: %s',
                attempt + 1, r.status_code, _preview(r.text),
            )
            if r.status_code in (401, 403):
                return None
        except Exception as exc:
            _LOG.warning('get_drops_progress attempt %d error: %s', attempt + 1, exc)
        finally:
            s.close()
        if attempt < 2:
            time.sleep(2)
    return None


def claim_drop_reward(reward_id, campaign_id, session_token: str) -> dict | None:
    payload = {'reward_id': reward_id, 'campaign_id': campaign_id}
    for attempt in range(3):
        s = _authed_session(session_token)
        s.headers.update({
            'Content-Type': 'application/json',
            'x-app-platform': 'web',
        })
        try:
            req_kwargs = {'json': payload, 'timeout': 30}
            if attempt > 0 and _HTTP_V1_1 is not None:
                req_kwargs['http_version'] = _HTTP_V1_1
            r = s.post('https://web.kick.com/api/v1/drops/claim', **req_kwargs)
            if r.status_code == 200:
                return r.json()
            _LOG.warning(
                'claim_drop_reward(%s) attempt %d HTTP %s: %s',
                reward_id, attempt + 1, r.status_code, _preview(r.text),
            )
            if r.status_code in (401, 403):
                return None
        except Exception as exc:
            _LOG.warning('claim_drop_reward(%s) attempt %d error: %s', reward_id, attempt + 1, exc)
        finally:
            s.close()
        if attempt < 2:
            time.sleep(2)
    return None


def get_ws_token(session_token: str) -> str | None:
    """Exchange the session token for a short-lived websocket connection token."""
    for attempt in range(5):
        s = _authed_session(session_token)
        try:
            req_kwargs = {'timeout': 25}
            if attempt > 0 and _HTTP_V1_1 is not None:
                req_kwargs['http_version'] = _HTTP_V1_1
            r = s.get('https://websockets.kick.com/viewer/v1/token', **req_kwargs)
            if r.status_code == 200:
                payload = r.json()
                token = payload.get('data', {}).get('token') if isinstance(payload, dict) else None
                if token:
                    return token
            _LOG.warning(
                'get_ws_token attempt %d HTTP %s: %s',
                attempt + 1, r.status_code, _preview(r.text),
            )
            if r.status_code in (401, 403):
                return None
        except Exception as exc:
            _LOG.warning('get_ws_token attempt %d error: %s', attempt + 1, exc)
        finally:
            s.close()
        if attempt < 4:
            time.sleep(3 + attempt)
    return None


# ── Async ─────────────────────────────────────────────────────────────────────

async def get_stream_info(username: str) -> dict:
    url = f'https://kick.com/api/v2/channels/{username}/videos'
    result = {'is_live': False, 'game_id': None, 'game_name': None, 'live_stream_id': None}

    async with _new_async_session() as session:
        try:
            response = await session.get(url, headers=DEFAULT_HEADERS, timeout=25)
            if response.status_code != 200:
                _LOG.warning(
                    'get_stream_info(%s) HTTP %s: %s',
                    username, response.status_code, _preview(response.text),
                )
                return result
            data = response.json()
            if isinstance(data, list) and data and isinstance(data[0], dict):
                first = data[0]
                result['is_live'] = bool(first.get('is_live', False))
                result['live_stream_id'] = first.get('id')
                cats = first.get('categories') or []
                if isinstance(cats, list) and cats and isinstance(cats[0], dict):
                    result['game_id'] = cats[0].get('id')
                    result['game_name'] = cats[0].get('name')
        except Exception as exc:
            _LOG.warning('get_stream_info(%s) error: %s', username, exc)
    return result


async def connection_channel(
    channel_id: int,
    username: str,
    category: int,
    token: str,
    on_progress=None,
    on_log=None,
    stop_event: asyncio.Event = None,
) -> bool:
    """
    Watch a stream via websocket.
    Calls on_progress(seconds) every ~60 s and on_log(msg) for status.
    Returns True if stream ended naturally, False if stop_event fired.
    """

    def log(msg: str):
        if on_log:
            on_log(msg)

    last_report = time.time()
    max_retries = 5
    retries = 0

    while retries < max_retries:
        if stop_event and stop_event.is_set():
            return False

        try:
            current_info = await get_stream_info(username)
            if not current_info['is_live']:
                log(f'[{username}] Offline')
                return True

            async with _new_async_session() as session:
                ws = await session.ws_connect(
                    f'wss://websockets.kick.com/viewer/v1/connect?token={token}',
                    headers=_WS_HEADERS,
                    timeout=25,
                )
                try:
                    log(f'[{username}] Connected')
                    retries = 0
                    counter = 0

                    while True:
                        if stop_event and stop_event.is_set():
                            return False

                        counter += 1
                        try:
                            if counter % 2 == 0:
                                await ws.send_json({'type': 'ping'})
                            else:
                                await ws.send_json({
                                    'type': 'channel_handshake',
                                    'data': {'message': {'channelId': channel_id}},
                                })

                            try:
                                await ws.recv(timeout=1.0)
                            except (asyncio.TimeoutError, TimeoutError):
                                pass
                            except Exception as recv_exc:
                                emsg = str(recv_exc).lower()
                                etype = type(recv_exc).__name__.lower()
                                if 'timeout' not in etype and 'timed out' not in emsg and 'timeout' not in emsg:
                                    raise

                            now = time.time()
                            if now - last_report >= 60:
                                if current_info.get('live_stream_id'):
                                    await ws.send_json({
                                        'type': 'user_event',
                                        'data': {'message': {
                                            'name': 'tracking.user.watch.livestream',
                                            'channel_id': channel_id,
                                            'livestream_id': current_info['live_stream_id'],
                                        }},
                                    })
                                if on_progress:
                                    on_progress(60)
                                last_report = now

                            if random.randint(1, 3) == 2:
                                info = await get_stream_info(username)
                                if not info['is_live'] or info['game_id'] != category:
                                    log(f'[{username}] Stream ended or game changed')
                                    elapsed = int(now - last_report)
                                    if on_progress and elapsed > 0:
                                        on_progress(elapsed)
                                    return True

                            sleep_total = 11 + random.randint(2, 7)
                            end_sleep = time.time() + sleep_total
                            while time.time() < end_sleep:
                                if stop_event and stop_event.is_set():
                                    return False
                                await asyncio.sleep(min(0.5, end_sleep - time.time()))

                        except Exception as e:
                            _LOG.warning('[%s] WS loop error: %s', username, e)
                            log(f'[{username}] Send error: {e}')
                            break
                finally:
                    try:
                        await ws.close()
                    except Exception:
                        pass

        except Exception as e:
            retries += 1
            _LOG.warning('[%s] Connection error (%d/%d): %s', username, retries, max_retries, e)
            log(f'[{username}] Connection error ({retries}/{max_retries}): {e}')
            err_s = str(e)
            if '401' in err_s or '403' in err_s:
                log('[!] WebSocket auth rejected (401/403) — refreshing token / please check login')
                return True
            if retries < max_retries:
                await asyncio.sleep(random.randint(5, 10))

    return True

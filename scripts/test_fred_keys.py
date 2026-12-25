"""FRED key pool: collect numbered keys, round-robin, retry on throttle or a rejected key. No network."""
from io import BytesIO
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse

import pytest


def _isolate(monkeypatch, tmp_path, text):
    env_file = tmp_path / '.env'
    env_file.write_text(text)
    monkeypatch.setenv('MACRO_TERMINAL_NO_KEYCHAIN', '1')
    for name in list(__import__('os').environ):
        if name == 'FRED_API_KEY' or name.startswith('FRED_API_KEY'):
            monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr('secrets_store.keychain_get', lambda name: '')
    return env_file


def test_collects_primary_and_key2_from_env_file(monkeypatch, tmp_path):
    import fred_keys
    env_file = _isolate(monkeypatch, tmp_path, 'FRED_API_KEY=aaa111\nFRED_API_KEY2=bbb222\n')
    assert fred_keys.fred_keys(env_file) == ['aaa111', 'bbb222']
    assert fred_keys.has_fred_key(env_file) is True


def test_collects_underscore_numbered_key(monkeypatch, tmp_path):
    import fred_keys
    env_file = _isolate(monkeypatch, tmp_path, 'FRED_API_KEY=aaa111\nFRED_API_KEY_2=ccc333\n')
    assert fred_keys.fred_keys(env_file) == ['aaa111', 'ccc333']


def test_dedupes_identical_keys(monkeypatch, tmp_path):
    import fred_keys
    env_file = _isolate(monkeypatch, tmp_path, 'FRED_API_KEY=samekey\nFRED_API_KEY2=samekey\n')
    assert fred_keys.fred_keys(env_file) == ['samekey']


def test_round_robin_alternates_keys(monkeypatch, tmp_path):
    import fred_keys
    env_file = _isolate(monkeypatch, tmp_path, 'FRED_API_KEY=aaa111\nFRED_API_KEY2=bbb222\n')
    fred_keys.reset_fred_key_cursor()
    first = [fred_keys.next_fred_key(env_file) for _ in range(4)]
    assert first == ['aaa111', 'bbb222', 'aaa111', 'bbb222']


def test_retries_the_other_key_after_429(monkeypatch, tmp_path):
    import fred_keys
    env_file = _isolate(monkeypatch, tmp_path, 'FRED_API_KEY=aaa111\nFRED_API_KEY2=bbb222\n')
    fred_keys.reset_fred_key_cursor()
    seen = []

    def get(url):
        key = parse_qs(urlparse(url).query)['api_key'][0]
        seen.append(key)
        if key == 'aaa111':
            raise HTTPError(url, 429, 'Too Many Requests', {}, BytesIO(b'rate limited'))
        return '{"ok": true, "key": "%s"}' % key

    body = fred_keys.fred_get('https://api.stlouisfed.org/fred/series/observations', {'series_id': 'PAYEMS'}, get=get, env_file=env_file)
    assert seen == ['aaa111', 'bbb222']
    assert 'bbb222' in body
    assert 'aaa111' not in body


def test_retries_the_other_key_when_first_is_rejected(monkeypatch, tmp_path):
    import fred_keys
    env_file = _isolate(monkeypatch, tmp_path, 'FRED_API_KEY=badkey\nFRED_API_KEY2=goodkey\n')
    fred_keys.reset_fred_key_cursor()
    seen = []

    def get(url):
        key = parse_qs(urlparse(url).query)['api_key'][0]
        seen.append(key)
        if key == 'badkey':
            raise HTTPError(url, 400, 'Bad Request', {}, BytesIO(b'{"error_message":"The value for variable api_key is not registered."}'))
        return '{"observations":[]}'

    body = fred_keys.fred_get('https://api.stlouisfed.org/fred/series/observations', {'series_id': 'PAYEMS'}, get=get, env_file=env_file)
    assert seen == ['badkey', 'goodkey']
    assert body == '{"observations":[]}'


def test_does_not_rotate_on_too_many_vintages(monkeypatch, tmp_path):
    import fred_keys
    env_file = _isolate(monkeypatch, tmp_path, 'FRED_API_KEY=aaa111\nFRED_API_KEY2=bbb222\n')
    fred_keys.reset_fred_key_cursor()
    seen = []

    def get(url):
        seen.append(parse_qs(urlparse(url).query)['api_key'][0])
        raise HTTPError(url, 400, 'Bad Request', {}, BytesIO(b'{"error_message":"too many vintages"}'))

    with pytest.raises(HTTPError) as err:
        fred_keys.fred_get('https://api.stlouisfed.org/fred/series/observations', {'series_id': 'DFII10'}, get=get, env_file=env_file)
    assert err.value.code == 400
    assert seen == ['aaa111']


def test_error_text_never_includes_the_key(monkeypatch, tmp_path):
    import fred_keys
    env_file = _isolate(monkeypatch, tmp_path, 'FRED_API_KEY=secretkeyvalue\n')
    fred_keys.reset_fred_key_cursor()

    def get(url):
        raise HTTPError(url, 500, 'Server Error', {}, BytesIO(b'boom'))

    with pytest.raises(HTTPError) as err:
        fred_keys.fred_get('https://api.stlouisfed.org/fred/series/observations', {'series_id': 'PAYEMS'}, get=get, env_file=env_file)
    assert 'secretkeyvalue' not in str(err.value)
    assert 'secretkeyvalue' not in repr(err.value)


def test_alfred_status_is_available_with_only_key2(monkeypatch, tmp_path):
    import alfred
    import fred_keys
    _isolate(monkeypatch, tmp_path, 'FRED_API_KEY2=bbb222\n')
    monkeypatch.setattr(fred_keys, 'fred_keys', lambda env_file=None: ['bbb222'])
    assert alfred.status()['available'] is True


def test_live_data_uses_rotated_keys(monkeypatch, tmp_path):
    import live_data
    import fred_keys
    _isolate(monkeypatch, tmp_path, 'FRED_API_KEY=aaa111\nFRED_API_KEY2=bbb222\n')
    fred_keys.reset_fred_key_cursor()
    seen = []
    observations = [{'date': f'2024-{m:02d}-01', 'value': str(100 + m)} for m in range(1, 13)]

    def fake_get(url, timeout=20, **_kwargs):
        key = parse_qs(urlparse(url).query)['api_key'][0]
        seen.append(key)
        import json
        return json.dumps({'observations': observations})

    monkeypatch.setattr(fred_keys, 'fred_keys', lambda env_file=None: ['aaa111', 'bbb222'])
    monkeypatch.setattr('http_util.http_get', fake_get)
    monkeypatch.setattr(live_data, 'fetch_fred_csv', lambda *a, **k: (_ for _ in ()).throw(AssertionError('CSV fallback should not run')))
    live_data.fetch_fred_api('PAYEMS')
    live_data.fetch_fred_api('CPIAUCSL')
    assert seen == ['aaa111', 'bbb222']

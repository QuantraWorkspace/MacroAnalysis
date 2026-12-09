"""Unit tests for multi-provider LLM key discovery, quota failover, cooldown persistence, and /v1/models fallback."""
import io
import json
from unittest.mock import patch
from urllib.error import HTTPError, URLError

import pytest

import economic_calendar as ec
import forecast
import gemini
import llm_client
import technical_analysis as ta


class _JsonResponse:
    def __init__(self, payload):
        self._body = json.dumps(payload).encode('utf-8')

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def read(self):
        return self._body


def _http_err(code, body='', headers=None):
    fp = io.BytesIO(body.encode('utf-8')) if body else None
    return HTTPError('https://example.test', code, f'HTTP {code}', headers or {}, fp)


def _gemini_ok(text):
    return _JsonResponse({'candidates': [{'finishReason': 'STOP', 'content': {'parts': [{'text': text}]}}]})


def _openai_ok(text):
    return _JsonResponse({'choices': [{'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': text}}]})


def _auth_key(req):
    auth = req.get_header('Authorization')
    if auth and auth.startswith('Bearer '):
        return auth.split(' ', 1)[1]
    return req.get_header('X-goog-api-key') or req.get_header('x-goog-api-key') or ''


def test_load_config_reads_all_providers_numeric_order_and_deduplicates(tmp_path, monkeypatch):
    env = tmp_path / '.env'
    env.write_text(
        '\n'.join([
            'GEMINI_API_KEY=g-key-1',
            'GEMINI_API_KEY=g-key-2',
            'GEMINI_API_KEY_3=g-key-3',
            'GEMINI_MODEL=gemini-custom',
            'COARENA_API_KEY_10=coa-10',
            'COARENA_API_KEY_2=coa-2',
            'COARENA_API_KEY_1=coa-1',
            'COARENA_MODEL=claude-haiku-5.5',
            'NVIDIA_API_KEY_1=nv-1',
            'NVIDIA_API_KEY_2=nv-2',
            'SEALION_API_KEY1=sea-1',
            'SEALION_API_KEY2=sea-2',
            'SEALION_API_KEY3=sea-1',   # duplicate of key 1
            'SEALION_API_KEY10=sea-10',
            'FRED_API_KEY=ignored-here',
        ]) + '\n',
        encoding='utf-8',
    )
    monkeypatch.setattr('secrets_store.keychain_get', lambda name: '')
    # Simulate Electron dotenv having pre-loaded only the first GEMINI_API_KEY into os.environ.
    monkeypatch.delenv('INTELLIGENT_ENGINE_API_KEY', raising=False)
    monkeypatch.delenv('GOOGLE_API_KEY', raising=False)
    with patch.dict('os.environ', {'GEMINI_API_KEY': 'g-key-1'}, clear=True):
        cfg = llm_client.load_config(env_file=env)

    by_name = {p['name']: p for p in cfg['providers']}
    assert [p['name'] for p in cfg['providers']] == ['gemini', 'coarena', 'nvidia', 'sealion']
    assert by_name['gemini']['keys'] == ['g-key-1', 'g-key-2', 'g-key-3']
    assert by_name['gemini']['model'] == 'gemini-custom'
    assert by_name['coarena']['keys'] == ['coa-1', 'coa-2', 'coa-10']
    assert by_name['coarena']['model'] == 'claude-haiku-5.5'
    assert by_name['nvidia']['keys'] == ['nv-1', 'nv-2']
    assert by_name['sealion']['keys'] == ['sea-1', 'sea-2', 'sea-10']
    assert cfg['key'] == 'g-key-1'


def test_only_non_gemini_keys_enables_ai_features(tmp_path, monkeypatch):
    env = tmp_path / '.env'
    env.write_text('SEALION_API_KEY1=sea-only-key\n', encoding='utf-8')
    monkeypatch.setattr('secrets_store.keychain_get', lambda name: '')
    state_file = tmp_path / 'state.json'
    models_cache = tmp_path / 'models.json'
    calls = []

    def fake_open(req, timeout=None):
        calls.append((req.full_url, _auth_key(req)))
        return _openai_ok('Macro summary from SEA-LION.')

    with patch.dict('os.environ', {}, clear=True), \
            patch.object(forecast, 'ENV_FILE', env), \
            patch.object(llm_client._cfg, 'LLM_STATE_FILE', state_file), \
            patch.object(llm_client._cfg, 'LLM_MODELS_CACHE_FILE', models_cache):
        assert gemini.has_key() is True
        text = gemini.generate_text('Summarize macro data.', opener=fake_open)

    assert text == 'Macro summary from SEA-LION.'
    assert calls == [('https://api.sea-lion.ai/v1/chat/completions', 'sea-only-key')]


def test_four_provider_failover_chain_and_cooldown_persistence(tmp_path):
    state_file = tmp_path / 'llm_key_state.json'
    models_cache = tmp_path / 'llm_models_cache.json'
    settings = {
        'key': 'g1',
        'keys': ['g1', 'g2'],
        'model': 'gemini-test',
        'providers': [
            {'name': 'gemini', 'kind': 'gemini', 'base_url': None, 'keys': ['g1', 'g2'], 'model': 'gemini-test', 'models': ['gemini-test']},
            {'name': 'coarena', 'kind': 'openai', 'base_url': 'https://coarena.ai/api/v1', 'keys': ['c1', 'c2'], 'model': 'coa-m1', 'models': ['coa-m1']},
            {'name': 'nvidia', 'kind': 'openai', 'base_url': 'https://integrate.api.nvidia.com/v1', 'keys': ['n1'], 'model': 'nv-m1', 'models': ['nv-m1']},
            {'name': 'sealion', 'kind': 'openai', 'base_url': 'https://api.sea-lion.ai/v1', 'keys': ['s1', 's2'], 'model': 'sea-m1', 'models': ['sea-m1']},
        ],
    }

    seen = []

    def fake_open(req, timeout=None):
        key = _auth_key(req)
        seen.append((req.full_url, key))
        if key in ('g1', 'g2'):
            raise _http_err(429, '{"error":{"message":"Quota exceeded for daily limit"}}')
        if key == 'c1':
            raise _http_err(402, '{"error":{"message":"Insufficient credits"}}')
        if key == 'c2':
            raise _http_err(429, '{"error":{"message":"Rate limit exceeded"}}')
        if key == 'n1':
            raise _http_err(429, '{"error":{"message":"Too many requests"}}')
        if key == 's1':
            raise _http_err(429, '{"error":{"message":"Rate limit reached"}}')
        if key == 's2':
            return _openai_ok('Recovered on SEA-LION key 2.')
        raise AssertionError(f'Unexpected key: {key}')

    t0 = 1_700_000_000.0
    raw, model, search_used, search_unavail = llm_client.generate_content(
        contents=[{'role': 'user', 'parts': [{'text': 'Hello'}]}],
        settings=settings,
        opener=fake_open,
        state_file=state_file,
        models_cache_file=models_cache,
        now=t0,
    )
    assert model == 'sealion:sea-m1'
    assert search_used is False
    assert search_unavail is None
    assert raw['candidates'][0]['content']['parts'][0]['text'] == 'Recovered on SEA-LION key 2.'
    assert [k for _, k in seen] == ['g1', 'g2', 'c1', 'c2', 'n1', 's1', 's2']

    # Persisted state must NEVER store raw API keys.
    state_text = state_file.read_text(encoding='utf-8')
    for secret in ('g1', 'g2', 'c1', 'c2', 'n1', 's1', 's2'):
        assert f'"{secret}"' not in state_text

    # Second call 30 seconds later must skip all 6 cooled-down keys and go straight to s2.
    seen.clear()
    raw2, model2, _, _ = llm_client.generate_content(
        contents=[{'role': 'user', 'parts': [{'text': 'Second call'}]}],
        settings=settings,
        opener=fake_open,
        state_file=state_file,
        models_cache_file=models_cache,
        now=t0 + 30.0,
    )
    assert model2 == 'sealion:sea-m1'
    assert [k for _, k in seen] == ['s2']
    assert raw2['candidates'][0]['content']['parts'][0]['text'] == 'Recovered on SEA-LION key 2.'

    # After cooldown expires (2 hours later), Gemini key 1 is tried first again.
    seen.clear()

    def gemini_recovered(req, timeout=None):
        seen.append(_auth_key(req))
        return _gemini_ok('Gemini is back!')

    raw3, model3, _, _ = llm_client.generate_content(
        contents=[{'role': 'user', 'parts': [{'text': 'Third call'}]}],
        settings=settings,
        opener=gemini_recovered,
        state_file=state_file,
        models_cache_file=models_cache,
        now=t0 + 7200.0,
    )
    assert model3 == 'gemini-test'
    assert seen == ['g1']
    assert raw3['candidates'][0]['content']['parts'][0]['text'] == 'Gemini is back!'


def test_recovery_probe_succeeds_even_when_all_keys_cooled_down(tmp_path):
    state_file = tmp_path / 'llm_key_state.json'
    models_cache = tmp_path / 'llm_models_cache.json'
    settings = {
        'key': 'c1',
        'keys': ['c1', 'c2'],
        'providers': [
            {'name': 'coarena', 'kind': 'openai', 'base_url': 'https://coarena.ai/api/v1', 'keys': ['c1', 'c2'], 'model': 'm1', 'models': ['m1']},
        ],
    }
    t0 = 1_700_000_000.0

    def all_429(req, timeout=None):
        raise _http_err(429, 'rate limit', headers={'Retry-After': '60' if _auth_key(req) == 'c2' else '600'})

    with pytest.raises(ValueError, match='quota or rate limit'):
        llm_client.generate_content(
            contents=[{'role': 'user', 'parts': [{'text': 'hi'}]}],
            settings=settings,
            opener=all_429,
            state_file=state_file,
            models_cache_file=models_cache,
            now=t0,
        )

    # 20s later both keys are still in cooldown, but Phase 2 probes the soonest-expiring key (c2) first.
    probed = []

    def recovered(req, timeout=None):
        probed.append(_auth_key(req))
        return _openai_ok('Back online!')

    raw, _, _, _ = llm_client.generate_content(
        contents=[{'role': 'user', 'parts': [{'text': 'hi again'}]}],
        settings=settings,
        opener=recovered,
        state_file=state_file,
        models_cache_file=models_cache,
        now=t0 + 20.0,
    )
    assert probed == ['c2']
    assert raw['candidates'][0]['content']['parts'][0]['text'] == 'Back online!'


def test_openai_auto_discovers_models_on_404_and_caches_preferred(tmp_path):
    state_file = tmp_path / 'state.json'
    models_cache = tmp_path / 'models.json'
    settings = {
        'key': 'c1',
        'keys': ['c1'],
        'providers': [
            {
                'name': 'coarena',
                'kind': 'openai',
                'base_url': 'https://coarena.ai/api/v1',
                'keys': ['c1'],
                'model': 'retired-model',
                'models': ['retired-model'],
                'explicit_model': False,
            },
        ],
    }
    requests_seen = []

    def fake_open(req, timeout=None):
        requests_seen.append((req.get_method(), req.full_url, json.loads(req.data) if req.data else None))
        if req.full_url.endswith('/models'):
            return _JsonResponse({
                'data': [
                    {'id': 'text-embedding-3-large'},
                    {'id': 'whisper-large-v3'},
                    {'id': 'live-flash-model'},
                ],
            })
        body = json.loads(req.data)
        if body['model'] == 'retired-model':
            raise _http_err(404, '{"error":{"message":"Model retired-model not found"}}')
        assert body['model'] == 'live-flash-model'
        return _openai_ok('Answered via auto-discovered model.')

    t0 = 1_700_000_000.0
    raw, model, _, _ = llm_client.generate_content(
        contents=[{'role': 'user', 'parts': [{'text': 'Test'}]}],
        settings=settings,
        opener=fake_open,
        state_file=state_file,
        models_cache_file=models_cache,
        now=t0,
    )
    assert model == 'coarena:live-flash-model'
    assert raw['candidates'][0]['content']['parts'][0]['text'] == 'Answered via auto-discovered model.'
    assert any(method == 'GET' and url.endswith('/models') for method, url, _ in requests_seen)

    # Next call should use cached preferredModel ('live-flash-model') immediately on request #1.
    requests_seen.clear()
    raw2, model2, _, _ = llm_client.generate_content(
        contents=[{'role': 'user', 'parts': [{'text': 'Test 2'}]}],
        settings=settings,
        opener=fake_open,
        state_file=state_file,
        models_cache_file=models_cache,
        now=t0 + 60.0,
    )
    assert model2 == 'coarena:live-flash-model'
    assert len(requests_seen) == 1
    assert requests_seen[0][2]['model'] == 'live-flash-model'
    assert raw2['candidates'][0]['content']['parts'][0]['text'] == 'Answered via auto-discovered model.'


def test_openai_json_schema_think_fence_cleanup_and_param_compat(tmp_path):
    state_file = tmp_path / 'state.json'
    models_cache = tmp_path / 'models.json'
    settings = {
        'key': 'n1',
        'keys': ['n1'],
        'providers': [
            {
                'name': 'nvidia',
                'kind': 'openai',
                'base_url': 'https://integrate.api.nvidia.com/v1',
                'keys': ['n1'],
                'model': 'nv-reasoner',
                'models': ['nv-reasoner'],
                'explicit_model': True,
            },
        ],
    }
    payloads = []

    def fake_open(req, timeout=None):
        body = json.loads(req.data)
        payloads.append(body)
        if 'response_format' in body:
            raise _http_err(400, '{"error":{"message":"response_format json_object is not supported"}}')
        if 'max_tokens' in body:
            raise _http_err(400, '{"error":{"message":"Use max_completion_tokens instead of max_tokens"}}')
        return _openai_ok('<think>reasoning steps</think>\n```json\n{"outlook": "Steady.", "value": 42}\n```')

    raw, _, _, _ = llm_client.generate_content(
        contents=[{'role': 'user', 'parts': [{'text': 'Forecast JSON'}]}],
        settings=settings,
        generation_config={
            'responseMimeType': 'application/json',
            'responseSchema': {'type': 'object', 'properties': {'outlook': {'type': 'string'}}},
            'maxOutputTokens': 12000,
        },
        opener=fake_open,
        state_file=state_file,
        models_cache_file=models_cache,
    )
    assert len(payloads) == 3
    assert 'responseSchema' not in payloads[0]
    assert '"outlook"' in payloads[0]['messages'][0]['content']
    assert 'max_completion_tokens' in payloads[2]
    parsed = json.loads(raw['candidates'][0]['content']['parts'][0]['text'])
    assert parsed == {'outlook': 'Steady.', 'value': 42}


def test_calendar_search_quota_falls_back_to_coarena(tmp_path):
    state_file = tmp_path / 'state.json'
    models_cache = tmp_path / 'models.json'
    settings = {
        'key': 'g1',
        'keys': ['g1'],
        'model': 'gemini-test',
        'providers': [
            {'name': 'gemini', 'kind': 'gemini', 'base_url': None, 'keys': ['g1'], 'model': 'gemini-test', 'models': ['gemini-test']},
            {'name': 'coarena', 'kind': 'openai', 'base_url': 'https://coarena.ai/api/v1', 'keys': ['c1'], 'model': 'coa-m1', 'models': ['coa-m1']},
        ],
    }

    def fake_open(req, timeout=None):
        if 'generativelanguage.googleapis.com' in req.full_url:
            raise _http_err(429, 'quota exceeded')
        return _openai_ok('## Analysis\nClosed-book fallback from CoArena.')

    with patch.object(ec, 'open_url', side_effect=fake_open), \
            patch.object(llm_client._cfg, 'LLM_STATE_FILE', state_file), \
            patch.object(llm_client._cfg, 'LLM_MODELS_CACHE_FILE', models_cache):
        raw, model, search_used, search_unavail = ec.generate_report(
            'System prompt',
            [{'role': 'user', 'parts': [{'text': 'Event payload'}]}],
            settings,
            timeout=30,
            search=True,
        )

    assert model == 'coarena:coa-m1'
    assert search_used is False
    assert search_unavail == 'quota'
    assert 'CoArena' in raw['candidates'][0]['content']['parts'][0]['text']


def test_technical_analysis_rotates_on_gemini_quota_to_coarena(tmp_path):
    from datetime import datetime, timedelta, timezone

    state_file = tmp_path / 'state.json'
    models_cache = tmp_path / 'models.json'
    start = datetime(2025, 10, 1, tzinfo=timezone.utc)
    data = {
        'timeframe': '1h',
        'candles': [dict(time=(start + timedelta(hours=i)).isoformat(), open=2600, high=2610, low=2590, close=2605) for i in range(30)],
    }
    data['candles'][10]['low'] = 2580
    struct = ta.calculate(data['candles'], '1h')
    cand = struct['candidates'][0]
    ta_reply = {
        'bias': 'bullish',
        'summary': 'Confirmed support.',
        'zones': [dict(candidateId=cand['id'], label='Support', confidence='medium', reason='Confirmed pivot; close below boundary invalidates it.')],
    }
    settings = {
        'key': 'g1',
        'keys': ['g1'],
        'model': 'gemini-test',
        'providers': [
            {'name': 'gemini', 'kind': 'gemini', 'base_url': None, 'keys': ['g1'], 'model': 'gemini-test', 'models': ['gemini-test']},
            {'name': 'coarena', 'kind': 'openai', 'base_url': 'https://coarena.ai/api/v1', 'keys': ['c1'], 'model': 'coa-m1', 'models': ['coa-m1']},
        ],
    }

    def fake_open(req, timeout=None):
        if 'generativelanguage.googleapis.com' in req.full_url:
            raise _http_err(429, 'quota exceeded')
        return _openai_ok(json.dumps(ta_reply))

    with patch('app_accuracy.LEDGER', tmp_path / 'outcomes.json'), \
            patch.object(ta, 'config', return_value=settings), \
            patch.object(ta, 'open_url', side_effect=fake_open), \
            patch('gold_market_data.fetch_gold', side_effect=ValueError('offline')), \
            patch.object(llm_client._cfg, 'LLM_STATE_FILE', state_file), \
            patch.object(llm_client._cfg, 'LLM_MODELS_CACHE_FILE', models_cache):
        res = ta.analyze(data)

    assert res['bias'] == 'bullish'
    assert res['zones'][0]['id'] == cand['id']


def test_network_error_moves_to_next_provider(tmp_path):
    state_file = tmp_path / 'state.json'
    models_cache = tmp_path / 'models.json'
    settings = {
        'key': 'g1',
        'keys': ['g1'],
        'providers': [
            {'name': 'gemini', 'kind': 'gemini', 'base_url': None, 'keys': ['g1'], 'model': 'gemini-test', 'models': ['gemini-test']},
            {'name': 'coarena', 'kind': 'openai', 'base_url': 'https://coarena.ai/api/v1', 'keys': ['c1', 'c2'], 'model': 'coa-m1', 'models': ['coa-m1']},
            {'name': 'sealion', 'kind': 'openai', 'base_url': 'https://api.sea-lion.ai/v1', 'keys': ['s1'], 'model': 'sea-m1', 'models': ['sea-m1']},
        ],
    }
    seen_urls = []

    def fake_open(req, timeout=None):
        seen_urls.append(req.full_url)
        if 'generativelanguage.googleapis.com' in req.full_url:
            raise URLError('dns failed')
        if 'coarena.ai' in req.full_url:
            raise TimeoutError('timed out')
        return _openai_ok('SEA-LION succeeded after upstream outages.')

    raw, model, _, _ = llm_client.generate_content(
        contents=[{'role': 'user', 'parts': [{'text': 'Hello'}]}],
        settings=settings,
        opener=fake_open,
        state_file=state_file,
        models_cache_file=models_cache,
    )
    assert model == 'sealion:sea-m1'
    assert len(seen_urls) == 3   # did NOT retry c2 after network timeout on coarena
    assert 'SEA-LION' in raw['candidates'][0]['content']['parts'][0]['text']


def test_forecast_call_gemini_fails_over_to_coarena_with_schema(tmp_path):
    state_file = tmp_path / 'state.json'
    models_cache = tmp_path / 'models.json'
    ctx = {
        'generated_on': '2026-10-30',
        'data_retrieved_at': '2026-10-30T00:00:00+00:00',
        'targets': [{
            'id': 'cpi', 'name': 'CPI', 'unit': '%', 'target_date': '2026-10-01',
            'last_date': '2026-09-01', 'last_value': 2.5, 'persistence_baseline': 2.5,
            'baseline_recent_mae': 0.1, 'baseline_test_count': 12,
            'observations': [['2026-09-01', 2.5]], 'gaps_before': [], 'definition': 'YoY CPI',
        }],
        'excluded': [],
    }
    valid_payload = {
        'outlook': 'Inflation remains steady near recent readings.',
        'predictions': [{
            'id': 'cpi', 'target_date': '2026-10-01', 'estimate': 2.5, 'low': 2.3, 'high': 2.7,
            'reason': 'Recent observations average 2.5%.', 'risk': 'Energy volatility.',
        }],
    }
    settings = {
        'key': 'g1', 'keys': ['g1'], 'model': 'gemini-test',
        'providers': [
            {'name': 'gemini', 'kind': 'gemini', 'base_url': None, 'keys': ['g1'], 'model': 'gemini-test', 'models': ['gemini-test']},
            {'name': 'coarena', 'kind': 'openai', 'base_url': 'https://coarena.ai/api/v1', 'keys': ['c1'], 'model': 'coa-m1', 'models': ['coa-m1']},
        ],
    }

    def fake_open(req, timeout=None):
        if 'generativelanguage.googleapis.com' in req.full_url:
            raise _http_err(429, 'quota exceeded')
        body = json.loads(req.data)
        # Ensure forecast schema was injected into OpenAI system message.
        assert 'predictions' in body['messages'][0]['content']
        return _openai_ok(json.dumps(valid_payload))

    with patch.object(forecast, 'open_url', side_effect=fake_open), \
            patch.object(llm_client._cfg, 'LLM_STATE_FILE', state_file), \
            patch.object(llm_client._cfg, 'LLM_MODELS_CACHE_FILE', models_cache):
        res = forecast.call_gemini(ctx, settings)

    assert res['outlook'] == valid_payload['outlook']
    assert res['predictions'][0]['estimate'] == 2.5
    assert settings['model'] == 'coarena:coa-m1'


def test_log_mask_redacts_bearer_tokens():
    import logging
    import log_util

    record = logging.LogRecord('test', logging.INFO, __file__, 1, 'header Authorization: Bearer sk-secret-12345 failed', (), None)
    log_util._Mask().filter(record)
    assert 'sk-secret-12345' not in record.msg
    assert 'Bearer ***' in record.msg


def test_gemini_http_400_with_search_falls_back_to_no_search_on_same_model(tmp_path):
    state_file = tmp_path / 'state.json'
    models_cache = tmp_path / 'models.json'
    settings = {
        'key': 'g1',
        'keys': ['g1'],
        'model': 'gemini-2.5-flash',
        'providers': [
            {'name': 'gemini', 'kind': 'gemini', 'base_url': None, 'keys': ['g1'], 'model': 'gemini-2.5-flash', 'models': ['gemini-2.5-flash']},
        ],
    }
    seen = []

    def fake_open(req, timeout=None):
        body = json.loads(req.data)
        seen.append((req.full_url, 'tools' in body, body.get('generationConfig')))
        if 'tools' in body:
            raise _http_err(400, '{"error":{"message":"Tool use with response_mime_type: application/json is unsupported"}}')
        return _gemini_ok('{"abstain": false, "predictedValue": "0.3%"}')

    raw, model, search_used, search_unavail = llm_client.generate_content(
        contents=[{'role': 'user', 'parts': [{'text': 'Forecast'}]}],
        settings=settings,
        generation_config={'responseMimeType': 'application/json', 'responseSchema': {'type': 'object'}},
        search=True,
        opener=fake_open,
        state_file=state_file,
        models_cache_file=models_cache,
    )
    assert len(seen) == 2
    assert 'gemini-2.5-flash' in seen[0][0] and seen[0][1] is True
    assert 'gemini-2.5-flash' in seen[1][0] and seen[1][1] is False
    assert model == 'gemini-2.5-flash'
    assert search_used is False
    assert search_unavail == 'rejected'
    assert json.loads(raw['candidates'][0]['content']['parts'][0]['text'])['predictedValue'] == '0.3%'

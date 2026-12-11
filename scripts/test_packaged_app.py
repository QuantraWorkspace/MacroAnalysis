"""Behaviour the installed app relies on: no keychain on Windows and no renderer sources in the install."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.fixture
def no_keychain(monkeypatch, tmp_path):
    import secrets_store as s
    env = tmp_path / '.env'
    monkeypatch.setattr(s, 'available', lambda: False)
    monkeypatch.setattr(s, 'ENV_FILE', env)
    monkeypatch.delenv('FRED_API_KEY', raising=False)
    return s, env


def test_key_is_saved_to_env_file_keeping_other_lines(no_keychain):
    s, env = no_keychain
    env.write_text('GEMINI_MODEL=flash\nFRED_API_KEY=\n')
    s.save_key('FRED_API_KEY', 'abc123')
    assert env.read_text() == 'GEMINI_MODEL=flash\nFRED_API_KEY=abc123\n'
    s.save_key('FRED_API_KEY', 'def456')
    assert env.read_text() == 'GEMINI_MODEL=flash\nFRED_API_KEY=def456\n'


def test_saved_value_reads_back_even_with_shell_characters(no_keychain):
    import env_util
    s, env = no_keychain
    s.save_key('FRED_API_KEY', 'a#b c')
    assert env_util.env_file_value('FRED_API_KEY', env) == 'a#b c'


def test_remove_key_clears_only_that_line(no_keychain):
    s, env = no_keychain
    env.write_text('GEMINI_MODEL=flash\nFRED_API_KEY=abc123\n')
    s.remove_key('FRED_API_KEY')
    assert env.read_text() == 'GEMINI_MODEL=flash\n'


def test_key_rules_also_apply_to_the_env_file(no_keychain):
    s, env = no_keychain
    with pytest.raises(ValueError):
        s.save_key('NOT_A_KEY', 'x')
    with pytest.raises(ValueError):
        s.save_key('FRED_API_KEY', 'a\nb')
    assert not env.exists()


def test_mac_still_saves_to_the_keychain(monkeypatch, tmp_path):
    import secrets_store as s
    saved = []
    env = tmp_path / '.env'
    monkeypatch.setattr(s, 'available', lambda: True)
    monkeypatch.setattr(s, 'ENV_FILE', env)
    monkeypatch.setattr(s, 'keychain_set', lambda name, value: saved.append((name, value)))
    s.save_key('FRED_API_KEY', 'abc123')
    assert saved == [('FRED_API_KEY', 'abc123')] and not env.exists()


def paths_with_data_dir(tmp_path):
    code = ('import json, config, database, model_cards\n'
            'print(json.dumps(dict(local=str(config.LOCAL_DIR), env=str(config.ENV_FILE), db=str(database.DB_PATH),'
            ' ui=str(config.UI_DIR))))')
    env = {**os.environ, 'MACRO_TERMINAL_DATA_DIR': str(tmp_path)}
    env.pop('QUANTRA_DB_PATH', None)
    out = subprocess.run([sys.executable, '-c', code], cwd=Path(__file__).parent, env=env,
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out.splitlines()[-1])


def test_user_data_survives_updates_by_living_outside_the_install(tmp_path):
    paths = paths_with_data_dir(tmp_path)
    assert paths['local'] == str(tmp_path / '.local')
    assert paths['env'] == str(tmp_path / '.env')
    assert paths['db'] == str(tmp_path / 'data' / 'quantra.db')
    assert not paths['ui'].startswith(str(tmp_path))


def test_no_script_builds_the_local_folder_from_the_install_root():
    here = Path(__file__).resolve().parent
    scripts = [*here.glob('*.py'), *(here.parent / 'py' / 'macro_terminal').rglob('*.py')]   # scripts/ shims + moved modules
    offenders = [p.name for p in scripts if not p.name.startswith('test_') and p.name != 'analysis_export.py'
                 and "ROOT / '.local'" in p.read_text()]
    assert offenders == []


def test_saving_a_key_creates_the_data_folder(no_keychain):
    s, env = no_keychain
    nested = env.parent / 'new' / '.env'
    s.ENV_FILE = nested
    s.save_key('FRED_API_KEY', 'abc123')
    assert nested.read_text() == 'FRED_API_KEY=abc123\n'


def test_renderer_check_accepts_an_install_without_sources(monkeypatch, tmp_path):
    import build_dashboard as b
    ui = tmp_path / 'electron' / 'ui'
    (ui / 'dist').mkdir(parents=True)
    bundle = ui / 'dist' / 'renderer.js'
    bundle.write_text('x')
    os.utime(bundle, (1, 1))
    monkeypatch.setattr(b, 'OUT', ui)
    monkeypatch.setattr(b, 'ROOT', tmp_path)
    assert b.ensure_renderer_bundle() == bundle


def test_seed_env_fallback_and_env_precedence(monkeypatch, tmp_path):
    import config
    import env_util
    import forecast
    import llm_client
    import secrets_store as s
    from macro_terminal.core import env_file

    env = tmp_path / 'userdata' / '.env'
    seed = tmp_path / 'bundle' / 'seed.env'
    seed.parent.mkdir(parents=True)
    seed.write_text(
        'FRED_API_KEY=seed-fred-val\n'
        'GEMINI_API_KEY=seed-g-1\n'
        'GEMINI_API_KEY=seed-g-2\n'
        'COARENA_API_KEY_1=seed-c-1\n',
        encoding='utf-8',
    )

    monkeypatch.setattr(config, 'ENV_FILE', env)
    monkeypatch.setattr(config, 'SEED_ENV_FILE', seed)
    monkeypatch.setattr(s, 'available', lambda: False)
    monkeypatch.setattr(s, 'ENV_FILE', env)
    monkeypatch.setattr(s, 'SEED_ENV_FILE', seed)
    monkeypatch.setattr(forecast, 'ENV_FILE', env)
    monkeypatch.setattr(forecast, 'SEED_ENV_FILE', seed)
    for key in ('FRED_API_KEY', 'GEMINI_API_KEY', 'INTELLIGENT_ENGINE_API_KEY', 'GOOGLE_API_KEY', 'COARENA_API_KEY_1'):
        monkeypatch.delenv(key, raising=False)

    assert env_file.env_file_value('FRED_API_KEY') == 'seed-fred-val'
    assert env_util.env_value('FRED_API_KEY') == 'seed-fred-val'
    st = {row['name']: row for row in s.status()['keys']}
    assert st['FRED_API_KEY']['set'] is True and st['FRED_API_KEY']['source'] == '.env'
    assert st['GEMINI_API_KEY']['set'] is True and st['GEMINI_API_KEY']['source'] == '.env'

    cfg = llm_client.load_config()
    by_name = {p['name']: p for p in cfg['providers']}
    assert by_name['gemini']['keys'] == ['seed-g-1', 'seed-g-2']
    assert by_name['coarena']['keys'] == ['seed-c-1']
    assert forecast.config()['providers'][0]['keys'] == ['seed-g-1', 'seed-g-2']

    # Once user .env exists, it overrides seed.env and absent keys stay absent (respecting deletions).
    env.parent.mkdir(parents=True, exist_ok=True)
    env.write_text('FRED_API_KEY=user-fred-val\n', encoding='utf-8')
    assert env_file.env_file_value('FRED_API_KEY') == 'user-fred-val'
    st_after = {row['name']: row for row in s.status()['keys']}
    assert st_after['FRED_API_KEY']['set'] is True
    assert st_after['GEMINI_API_KEY']['set'] is False
    assert llm_client.load_config()['providers'] == []
    assert forecast.config()['providers'] == []


def test_live_model_paths_prefers_writable_over_bundled(monkeypatch, tmp_path):
    import app_accuracy as a
    import config
    import model_cards as mc

    bundle = tmp_path / 'bundle'
    (bundle / 'data').mkdir(parents=True)
    (bundle / 'data' / 'gold_bias_model.json').write_text(json.dumps({'drivers': [], 'thresholds': {'direction': 1.0}}))
    (bundle / 'data' / 'gold_bias_live.json').write_text(json.dumps({'live': 'v1', 'v2Model': 'MOM_LF'}))
    write_path = tmp_path / 'userdata' / 'data' / 'gold_bias_live.json'

    monkeypatch.setattr(config, 'ROOT', bundle)
    monkeypatch.setattr(config, 'GOLD_LIVE_MODEL_WRITE_PATH', write_path)
    monkeypatch.setattr(mc, 'ROOT', bundle)
    monkeypatch.setattr(mc, 'CACHE_DIR', tmp_path / 'cache')

    assert a.live_model() == 'v1'
    assert 'MOM_LF' in mc.cards()[1]['name']

    write_path.parent.mkdir(parents=True, exist_ok=True)
    write_path.write_text(json.dumps({'live': 'v2', 'v2Model': 'TREND_or_RYUSD_LF'}))
    assert a.live_model() == 'v2'
    assert 'TREND_or_RYUSD_LF' in mc.cards()[1]['name']
    assert mc.cards()[1]['status'] == 'live'


def test_readonly_out_does_not_crash_forecast_or_live_data(monkeypatch, tmp_path):
    from datetime import date
    import app_accuracy
    import forecast
    import live_data

    local_dir = tmp_path / 'local'
    out_dir = tmp_path / 'readonly_out'
    sample_points = [[f'2025-{m:02d}-01', 2.0 + m * 0.1, 'FRED', 2.0 + m * 0.1, None] for m in range(1, 13)]
    data = {
        'mode': 'current',
        'refreshedAt': '2026-01-10T00:00:00+00:00',
        'series': [
            {'id': 'cpi', 'name': 'CPI', 'unit': '%', 'decimals': 2, 'step': 1, 'note': 'CPI', 'points': sample_points},
            {'id': 'jobs', 'name': 'Payrolls change', 'unit': 'k', 'decimals': 0, 'step': 1, 'note': 'Jobs', 'points': sample_points},
            {'id': 'payrolls', 'name': 'Payrolls', 'unit': 'm', 'decimals': 3, 'step': 1, 'note': 'Payrolls', 'points': sample_points},
        ],
    }
    monkeypatch.setattr(forecast, 'LOCAL', local_dir)
    monkeypatch.setattr(forecast, 'OUT', out_dir)
    monkeypatch.setattr(forecast, 'config', lambda: {'key': 'k', 'keys': ['k'], 'model': 'gemini-test', 'providers': [{'name': 'gemini', 'kind': 'gemini', 'keys': ['k'], 'model': 'gemini-test'}]})
    monkeypatch.setattr(forecast, 'call_gemini', lambda ctx, _s: {
        'outlook': 'Steady.',
        'predictions': [
            {'id': t['id'], 'target_date': t['target_date'], 'estimate': t['last_value'], 'low': t['last_value'] - 0.1, 'high': t['last_value'] + 0.1, 'reason': 'Trend.', 'risk': 'Data.'}
            for t in ctx['targets']
        ],
    })
    monkeypatch.setattr(app_accuracy, 'freeze_forecast', lambda *_args, **_kwargs: None)
    orig_atomic = forecast.atomic_json

    def fail_out(path, payload):
        if Path(path).parent == out_dir:
            raise PermissionError('read-only bundle')
        return orig_atomic(path, payload)

    monkeypatch.setattr(forecast, 'atomic_json', fail_out)
    res = forecast.generate(data, today=date(2026, 1, 10))
    assert len(res['predictions']) == 3
    assert len(list((local_dir / 'forecasts').glob('*.json'))) == 1

    # live_data.refresh() should survive PermissionError from render(payload).
    bundle_root = tmp_path / 'bundle'
    (bundle_root / 'data').mkdir(parents=True)
    (bundle_root / 'data' / 'ism_verified.json').write_text(json.dumps({'verified_on': '2026-08-01', 'series': {}}))
    archive = {
        'mode': 'archive',
        'series': [{'id': 'cpi', 'name': 'CPI', 'unit': '%', 'decimals': 2, 'step': 1, 'note': 'CPI', 'points': sample_points}],
    }
    import database
    monkeypatch.setattr(database, 'save_macro_snapshot', lambda *_args, **_kwargs: None)
    monkeypatch.setattr(database, 'get_macro_snapshot', lambda *_args, **_kwargs: None)
    monkeypatch.setattr(database, 'checkpoint_db', lambda *_args, **_kwargs: None)
    monkeypatch.setattr(live_data, 'ROOT', bundle_root)
    monkeypatch.setattr(live_data, 'OUT', out_dir)
    monkeypatch.setattr(live_data, 'build_archive', lambda: archive)
    monkeypatch.setattr(live_data, 'FRED', {'cpi': ('CPIAUCSL', 'level')})
    monkeypatch.setattr(live_data, 'SUPPLEMENTAL', {})
    monkeypatch.setattr(live_data, 'fetch_fred', lambda sid: {'rows': [(f'2025-{m:02d}-01', 2.0 + m * 0.1) for m in range(1, 13)], 'url': 'https://example.test', 'retrievedAt': '2026-01-10T00:00:00+00:00'})
    import market_context
    monkeypatch.setattr(market_context, 'MARKET_SERIES', {})
    monkeypatch.setattr(market_context, 'build_market_context', lambda *_args: {})
    monkeypatch.setattr(market_context, 'release_status', lambda *_args: {})

    def fail_render(_payload):
        raise PermissionError('read-only bundle')

    monkeypatch.setattr(live_data, 'render', fail_render)
    refreshed = live_data.refresh()
    assert refreshed['mode'] == 'current' and refreshed['series'][0]['id'] == 'cpi'


def test_fred_csv_requests_omit_accept_header(monkeypatch):
    import io
    from datetime import date
    import config
    import http_util
    import leading_indicators
    import live_data

    csv_body = ('observation_date,CPIAUCSL\n' + '\n'.join(f'2025-{m:02d}-01,{300 + m}.0' for m in range(1, 13)) + '\n').encode('utf-8')
    seen = []

    class FakeResp:
        def __init__(self, body):
            self._buf = io.BytesIO(body)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, n=-1):
            return self._buf.read(n)

    def fake_open(req, timeout=None):
        seen.append(req)
        return FakeResp(csv_body)

    monkeypatch.setattr(live_data, 'open_url', fake_open)
    monkeypatch.setattr(http_util, 'urlopen', fake_open)

    live_res = live_data.fetch_fred('CPIAUCSL')
    assert len(live_res['rows']) == 12

    lead_res = leading_indicators.download('CPIAUCSL', date(2026, 1, 15))
    assert len(lead_res) == 12

    assert len(seen) == 2
    for req in seen:
        assert req.full_url.startswith('https://fred.stlouisfed.org/graph/fredgraph.csv')
        header_names = {k.lower() for k, _ in req.header_items()}
        assert 'accept' not in header_names
        assert req.get_header('User-agent') == config.UA_FRED_CSV

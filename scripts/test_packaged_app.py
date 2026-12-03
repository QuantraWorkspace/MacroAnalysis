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

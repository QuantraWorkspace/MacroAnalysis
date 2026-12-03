"""The app was renamed from "Kairos Macro Terminal": keys and settings saved under the old names must keep working."""
import os
import subprocess
import sys
import types
from pathlib import Path

import secrets_store

ROOT = Path(__file__).resolve().parents[1]


def _fake_keychain(monkeypatch, items):
    def run(args, check=False):
        service, name = args[args.index('-s') + 1], args[args.index('-a') + 1]
        if args[0] == 'find-generic-password':
            value = items.get((service, name))
            return types.SimpleNamespace(returncode=0 if value else 44, stdout=value or '')
        if args[0] == 'add-generic-password':
            items[(service, name)] = args[args.index('-w') + 1]
            return types.SimpleNamespace(returncode=0, stdout='')
        return types.SimpleNamespace(returncode=0 if items.pop((service, name), None) else 44, stdout='')
    monkeypatch.setattr(secrets_store, '_run', run)
    monkeypatch.setattr(secrets_store, 'available', lambda: True)


def test_key_saved_under_old_keychain_service_is_found_and_copied(monkeypatch):
    items = {('kairos-macro-terminal', 'FRED_API_KEY'): 'old-secret'}
    _fake_keychain(monkeypatch, items)
    assert secrets_store.keychain_get('FRED_API_KEY') == 'old-secret'
    assert items[('macro-terminal', 'FRED_API_KEY')] == 'old-secret'


def test_delete_removes_old_and_new_copies(monkeypatch):
    items = {('kairos-macro-terminal', 'FRED_API_KEY'): 'a', ('macro-terminal', 'FRED_API_KEY'): 'b'}
    _fake_keychain(monkeypatch, items)
    secrets_store.keychain_delete('FRED_API_KEY')
    assert items == {}


def test_old_environment_variable_names_still_apply():
    code = "import os, sys; sys.path.insert(0, 'py'); import macro_terminal; print(os.environ.get('MACRO_TERMINAL_LOG_LEVEL'))"
    env = {**{k: v for k, v in os.environ.items() if not k.startswith(('KAIROS_', 'MACRO_TERMINAL_'))}, 'KAIROS_LOG_LEVEL': 'DEBUG'}
    out = subprocess.run([sys.executable, '-c', code], cwd=ROOT, env=env, capture_output=True, text=True, check=True).stdout
    assert out.strip() == 'DEBUG'

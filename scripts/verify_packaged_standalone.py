"""Black-box standalone acceptance verification for packaged macOS (.dmg) and Windows (.exe) builds.

Validates:
1. Mounting dist/Macro Terminal-*.dmg, copying Macro Terminal.app outside the repo, and unmounting cleanly.
2. Bundle layout, relative macro-terminal-project.json, seed.env presence/key parity (never printing secrets),
   and absence of checkout paths or test/TypeScript/database artifacts.
3. Bundled python3.12 execution in a stripped environment with read-only bundle permissions:
   - Required imports (numpy, openpyxl, reportlab, sqlite3, ssl, zoneinfo)
   - heartbeat.py, secrets_store.py status, llm_client.load_config() (all 4 providers), env_util.env_value()
   - database.py, economic_calendar.py calendar, workspace.py, app_accuracy.py
   - Real network AI execution (gemini.generate_text, morning_brief.py, forecast_cli.py) both via
     seed.env fallback (before DATA_HOME/.env exists) and with seeded DATA_HOME/.env
4. Launching Macro Terminal.app in an isolated HOME/TMPDIR with stripped env and read-only bundle,
   polling Application Support for .env, current_macro_data.json, data/quantra.db, and clean app.log,
   and terminating cleanly.
5. Inspecting Windows installer and unpacked resources (dist/MacroTerminal-Setup-*.exe and
   dist/win-unpacked/resources/).
"""
from __future__ import annotations

import json
import os
import plistlib
import shutil
import signal
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DIST_DIR = REPO_ROOT / 'dist'

SENSITIVE_ENV_VARS = (
    'GEMINI_API_KEY',
    'INTELLIGENT_ENGINE_API_KEY',
    'GOOGLE_API_KEY',
    'GEMINI_MODEL',
    'INTELLIGENT_ENGINE_MODEL',
    'COARENA_API_KEY',
    'COARENA_MODEL',
    'COARENA_BASE_URL',
    'NVIDIA_API_KEY',
    'NVIDIA_NIM_API_KEY',
    'NVIDIA_MODEL',
    'NVIDIA_NIM_MODEL',
    'NVIDIA_BASE_URL',
    'SEALION_API_KEY',
    'SEA_LION_API_KEY',
    'SEALION_MODEL',
    'SEA_LION_MODEL',
    'SEALION_BASE_URL',
    'FRED_API_KEY',
    'ESTAT_APP_ID',
    'TELEGRAM_BOT_TOKEN',
    'TELEGRAM_CHAT_ID',
    'MACRO_TERMINAL_PROJECT_DIR',
    'MACRO_TERMINAL_PYTHON',
    'MACRO_TERMINAL_DATA_DIR',
    'MACRO_TERMINAL_BUNDLE_ENV',
    'KAIROS_PROJECT_DIR',
    'KAIROS_PYTHON',
    'KAIROS_DATA_DIR',
    'KAIROS_BUNDLE_ENV',
    'QUANTRA_DB_PATH',
)

SENSITIVE_PREFIXES = (
    'GEMINI_API_KEY',
    'INTELLIGENT_ENGINE_API_KEY',
    'GOOGLE_API_KEY',
    'COARENA_API_KEY',
    'NVIDIA_API_KEY',
    'NVIDIA_NIM_API_KEY',
    'SEALION_API_KEY',
    'SEA_LION_API_KEY',
    'MACRO_TERMINAL_',
    'KAIROS_',
)

EXPECTED_PROVIDERS = {'gemini', 'coarena', 'nvidia', 'sealion'}


def fail(message: str) -> None:
    raise AssertionError(message)


def step(label: str) -> None:
    print(f'[verify-standalone] {label}', flush=True)


def parse_env_key_names(path: Path) -> list[str]:
    """Return ordered list of env key names from a .env/seed.env file without reading or exposing values."""
    if not path.is_file():
        fail(f'Missing env file: {path}')
    keys: list[str] = []
    for raw_line in path.read_text(encoding='utf-8').splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith('#'):
            continue
        name, sep, _ = stripped.removeprefix('export ').partition('=')
        name = name.strip()
        if sep and name:
            keys.append(name)
    if not keys:
        fail(f'Env file has no key entries: {path}')
    return keys


def assert_no_forbidden_bundle_files(macro_dir: Path, label: str) -> None:
    forbidden: list[str] = []
    for p in macro_dir.rglob('*'):
        if p.is_dir():
            continue
        name = p.name
        if (
            name.endswith('.ts')
            or name.startswith('test_') and name.endswith('.py')
            or name == 'conftest.py'
            or name.startswith('quantra.db')
        ):
            forbidden.append(str(p.relative_to(macro_dir)))
    if forbidden:
        sample = ', '.join(sorted(forbidden)[:10])
        fail(f'{label} contains forbidden files ({len(forbidden)}): {sample}')


def set_tree_writable(root: Path, writable: bool) -> None:
    """Toggle write bits on a directory tree safely (bottom-up when locking, top-down when unlocking)."""
    if writable:
        for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
            dp = Path(dirpath)
            if not dp.is_symlink():
                os.chmod(dp, dp.stat().st_mode | stat.S_IWUSR)
            for name in filenames:
                fp = dp / name
                if not fp.is_symlink():
                    os.chmod(fp, fp.stat().st_mode | stat.S_IWUSR)
            for dname in dirnames:
                sub = dp / dname
                if not sub.is_symlink():
                    os.chmod(sub, sub.stat().st_mode | stat.S_IWUSR)
    else:
        for dirpath, dirnames, filenames in os.walk(root, topdown=False, followlinks=False):
            dp = Path(dirpath)
            for name in filenames:
                fp = dp / name
                if not fp.is_symlink():
                    os.chmod(fp, fp.stat().st_mode & ~0o222)
            for dname in dirnames:
                sub = dp / dname
                if not sub.is_symlink():
                    os.chmod(sub, sub.stat().st_mode & ~0o222)
            if not dp.is_symlink():
                os.chmod(dp, dp.stat().st_mode & ~0o222)


def make_clean_env(
    *,
    home_dir: Path,
    tmp_dir: Path,
    data_dir: Path | None = None,
    include_python_vars: bool = True,
) -> dict[str, str]:
    env: dict[str, str] = {
        'PATH': '/usr/bin:/bin:/usr/sbin:/sbin',
        'HOME': str(home_dir),
        'TMPDIR': str(tmp_dir),
        'LANG': os.environ.get('LANG', 'en_US.UTF-8'),
        'LC_ALL': os.environ.get('LC_ALL', 'en_US.UTF-8'),
        'MACRO_TERMINAL_NO_KEYCHAIN': '1',
    }
    if include_python_vars:
        env['PYTHONNOUSERSITE'] = '1'
        env['PYTHONPATH'] = ''
    if data_dir is not None:
        env['MACRO_TERMINAL_DATA_DIR'] = str(data_dir)
    for k in list(env):
        if k in ('HOME', 'TMPDIR', 'PATH', 'LANG', 'LC_ALL', 'PYTHONNOUSERSITE', 'PYTHONPATH',
                 'MACRO_TERMINAL_NO_KEYCHAIN', 'MACRO_TERMINAL_DATA_DIR'):
            continue
        if k in SENSITIVE_ENV_VARS or k.startswith(SENSITIVE_PREFIXES):
            env.pop(k, None)
    return env


def run_bundled_py(
    python_bin: Path,
    args: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    stdin_text: str | None = None,
    timeout: int = 90,
) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        [str(python_bin), *args],
        cwd=str(cwd),
        env=env,
        input=stdin_text,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if proc.returncode != 0:
        fail(
            f'Bundled python command failed (exit {proc.returncode}): {args}\n'
            f'stdout={proc.stdout[-1500:]}\nstderr={proc.stderr[-1500:]}'
        )
    return proc


def verify_python_checks(
    *,
    python_bin: Path,
    macro_dir: Path,
    work_dir: Path,
    data_dir: Path,
    expected_seed_keys: list[str],
    expect_env_file_source: bool,
) -> None:
    scripts_dir = macro_dir / 'scripts'
    py_dir = macro_dir / 'py'
    home_dir = work_dir / 'py_home'
    tmp_dir = work_dir / 'py_tmp'
    home_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    env = make_clean_env(home_dir=home_dir, tmp_dir=tmp_dir, data_dir=data_dir, include_python_vars=True)

    mode_label = 'seeded DATA_HOME/.env' if expect_env_file_source else 'seed.env fallback'
    step(f'Running bundled python checks ({mode_label})')

    # 1. Required imports
    run_bundled_py(
        python_bin,
        ['-c', 'import numpy, openpyxl, reportlab, sqlite3, ssl, zoneinfo; print("IMPORTS_OK")'],
        cwd=work_dir,
        env=env,
    )

    # 2. heartbeat.py
    hb_proc = run_bundled_py(python_bin, [str(scripts_dir / 'heartbeat.py')], cwd=work_dir, env=env)
    hb = json.loads(hb_proc.stdout.strip().splitlines()[-1])
    if not hb.get('ok') or not hb.get('checks', {}).get('dataDir') or not hb.get('checks', {}).get('imports'):
        fail(f'heartbeat.py failed ({mode_label}): {hb}')
    if not Path(hb['python']).resolve().is_relative_to(macro_dir.parent.resolve()):
        fail(f'heartbeat.py did not run from copied .app bundle: {hb["python"]}')

    # 3. secrets_store.py status
    ss_proc = run_bundled_py(python_bin, [str(scripts_dir / 'secrets_store.py'), 'status'], cwd=work_dir, env=env)
    ss = json.loads(ss_proc.stdout.strip())
    if ss.get('keychain') is not False:
        fail(f'Expected keychain=False with MACRO_TERMINAL_NO_KEYCHAIN=1, got {ss.get("keychain")}')
    by_name = {row['name']: row for row in ss.get('keys', [])}
    for key_name in ('GEMINI_API_KEY', 'FRED_API_KEY'):
        row = by_name.get(key_name)
        if not row or not row.get('set'):
            fail(f'secrets_store.py reported {key_name} unset ({mode_label}): {row}')
        if expect_env_file_source and row.get('source') != '.env':
            fail(f'Expected {key_name} source==".env" when seeded, got {row}')

    # 4. llm_client.load_config(), env_util.env_value('FRED_API_KEY'), config paths
    probe_code = f"""
import json, sys
sys.path[:0] = [{str(scripts_dir)!r}, {str(py_dir)!r}]
import config, env_util, llm_client
cfg = llm_client.load_config()
providers = {{p['name']: p['keyCount'] for p in cfg.get('providerSummary', [])}}
fred_val = env_util.env_value('FRED_API_KEY')
gold_write_path = getattr(config, 'GOLD_LIVE_MODEL_WRITE_PATH', None)
if gold_write_path is None and hasattr(config, 'live_model_paths'):
    gold_write_path = config.live_model_paths()[0]
print(json.dumps({{
    'providers': providers,
    'has_any': llm_client.has_any_key(cfg),
    'fred_set': bool(fred_val and fred_val.strip()),
    'data_home': str(config.DATA_HOME),
    'root': str(config.ROOT),
    'seed_exists': config.SEED_ENV_FILE.exists(),
    'env_exists': config.ENV_FILE.exists(),
    'gold_write_path': str(gold_write_path or ''),
}}))
"""
    probe_proc = run_bundled_py(python_bin, ['-c', probe_code], cwd=work_dir, env=env)
    probe = json.loads(probe_proc.stdout.strip().splitlines()[-1])
    if not probe.get('has_any'):
        fail(f'llm_client.has_any_key() was False ({mode_label}): {probe}')
    loaded_providers = set(probe.get('providers', {}).keys())
    if not EXPECTED_PROVIDERS.issubset(loaded_providers):
        fail(f'Expected all 4 LLM providers {sorted(EXPECTED_PROVIDERS)}, got {probe.get("providers")}')
    for pname, count in probe['providers'].items():
        if count < 1:
            fail(f'Provider {pname} reported keyCount={count}')
    if not probe.get('fred_set'):
        fail(f'env_util.env_value("FRED_API_KEY") returned empty ({mode_label})')
    if Path(probe['data_home']).resolve() != data_dir.resolve():
        fail(f'DATA_HOME mismatch: {probe["data_home"]} != {data_dir}')
    if Path(probe['root']).resolve() != macro_dir.resolve():
        fail(f'ROOT mismatch: {probe["root"]} != {macro_dir}')
    if not probe.get('seed_exists'):
        fail('config.SEED_ENV_FILE not found in bundle')
    if expect_env_file_source and not probe.get('env_exists'):
        fail('Expected DATA_HOME/.env to exist in seeded mode')
    if not expect_env_file_source and probe.get('env_exists'):
        fail('Expected DATA_HOME/.env not to exist yet in fallback mode')
    gold_write = probe.get('gold_write_path') or ''
    if gold_write and not Path(gold_write).resolve().is_relative_to(data_dir.resolve()):
        fail(f'GOLD_LIVE_MODEL_WRITE_PATH must live under DATA_HOME, got {gold_write}')

    # 5. database.py, workspace.py, app_accuracy.py, economic_calendar.py calendar
    db_proc = run_bundled_py(python_bin, [str(scripts_dir / 'database.py'), 'migrate'], cwd=work_dir, env=env)
    db_stats = json.loads(db_proc.stdout.strip().splitlines()[-1])
    if not isinstance(db_stats, dict) or 'observations' not in db_stats:
        fail(f'Unexpected database.py migrate output: {db_proc.stdout}')
    db_file = data_dir / 'data' / 'quantra.db'
    if not db_file.is_file() or db_file.stat().st_size == 0:
        fail(f'Expected quantra.db created at {db_file}')

    ws_proc = run_bundled_py(python_bin, [str(scripts_dir / 'workspace.py')], cwd=work_dir, env=env)
    ws = json.loads(ws_proc.stdout.strip().splitlines()[-1])
    if 'preferences' not in ws or 'trades' not in ws or 'summary' not in ws:
        fail(f'Unexpected workspace.py output: {ws}')

    acc_proc = run_bundled_py(python_bin, [str(scripts_dir / 'app_accuracy.py')], cwd=work_dir, env=env)
    acc = json.loads(acc_proc.stdout.strip().splitlines()[-1])
    for required_key in ('calendar', 'indicators', 'technical', 'goldBias'):
        if required_key not in acc:
            fail(f'app_accuracy.py missing {required_key}: {acc}')

    cal_proc = run_bundled_py(python_bin, [str(scripts_dir / 'economic_calendar.py'), 'calendar'], cwd=work_dir, env=env, timeout=120)
    cal = json.loads(cal_proc.stdout.strip().splitlines()[-1])
    if not isinstance(cal, dict) or ('events' not in cal and 'error' not in cal):
        fail(f'Unexpected economic_calendar.py calendar output: {cal_proc.stdout[:500]}')
    if 'error' in cal and any(tok in cal['error'] for tok in ('PermissionError', 'ModuleNotFoundError', 'No module named')):
        fail(f'economic_calendar.py calendar hit internal error: {cal["error"]}')

    # 6. Read-only bundle resilience for live_data.render & forecast / gold_bias_v2 paths
    ro_code = f"""
import json, sys
sys.path[:0] = [{str(scripts_dir)!r}, {str(py_dir)!r}]
import app_accuracy, config, live_data
assert config.ENV_FILE.exists() == {expect_env_file_source!r}
assert not (config.ROOT / 'data' / 'quantra.db').exists()
snap = json.loads((config.UI_DIR / 'current.json').read_text(encoding='utf-8'))
assert snap.get('series'), 'empty current.json'
# Verify app_accuracy reads bundled gold_bias_live.json cleanly even when bundle is read-only
res = app_accuracy.report(snap)
assert 'goldBias' in res
print(json.dumps({{'ok': True, 'seriesCount': len(snap['series'])}}))
"""
    run_bundled_py(python_bin, ['-c', ro_code], cwd=work_dir, env=env)

    # 7. Real AI execution over network (no mocks!) via gemini.generate_text() and morning_brief.py
    step(f'Running live AI verification ({mode_label})')
    ai_code = f"""
import json, sys
sys.path[:0] = [{str(scripts_dir)!r}, {str(py_dir)!r}]
import gemini
text = gemini.generate_text('Reply with one word: READY', max_tokens=24)
assert isinstance(text, str) and len(text.strip()) > 0, 'Empty AI response'
print(json.dumps({{'ok': True, 'len': len(text.strip())}}))
"""
    ai_proc = run_bundled_py(python_bin, ['-c', ai_code], cwd=work_dir, env=env, timeout=120)
    ai_res = json.loads(ai_proc.stdout.strip().splitlines()[-1])
    if not ai_res.get('ok') or ai_res.get('len', 0) <= 0:
        fail(f'gemini.generate_text() failed ({mode_label}): {ai_res}')

    brief_ctx = json.dumps({'usdScore': 12.5, 'usdStance': 'modestly bullish', 'regime': 'disinflationary growth'})
    brief_proc = run_bundled_py(
        python_bin,
        [str(scripts_dir / 'morning_brief.py'), '--refresh'],
        cwd=work_dir,
        env=env,
        stdin_text=brief_ctx,
        timeout=120,
    )
    brief = json.loads(brief_proc.stdout.strip().splitlines()[-1])
    if brief.get('mode') != 'ai' or not (brief.get('text') or '').strip():
        fail(f'morning_brief.py did not produce live AI brief ({mode_label}): {brief}')

    # 8. On fallback pass, also verify live_data.refresh() and forecast_cli.py succeed while bundle UI_DIR is read-only
    if not expect_env_file_source:
        refreshed_path = work_dir / 'refreshed_current.json'
        refresh_code = f"""
import json, sys
from pathlib import Path
sys.path[:0] = [{str(scripts_dir)!r}, {str(py_dir)!r}]
import live_data
payload = live_data.refresh()
assert payload.get('mode') == 'current', f"Expected mode=='current', got {{payload.get('mode')}}"
assert payload.get('series'), 'live_data.refresh() returned empty series'
Path({str(refreshed_path)!r}).write_text(json.dumps(payload), encoding='utf-8')
print(json.dumps({{'ok': True, 'mode': payload['mode'], 'seriesCount': len(payload['series'])}}))
"""
        refresh_proc = run_bundled_py(python_bin, ['-c', refresh_code], cwd=work_dir, env=env, timeout=180)
        refresh_res = json.loads(refresh_proc.stdout.strip().splitlines()[-1])
        if not refresh_res.get('ok') or refresh_res.get('mode') != 'current':
            fail(f'live_data.refresh() check failed: {refresh_res}')

        fc_proc = run_bundled_py(
            python_bin,
            [str(scripts_dir / 'forecast_cli.py'), str(refreshed_path)],
            cwd=work_dir,
            env=env,
            timeout=180,
        )
        marker = '__MACRO_TERMINAL_JSON__'
        marked_lines = [ln for ln in fc_proc.stdout.splitlines() if ln.startswith(marker)]
        if not marked_lines:
            fail(f'forecast_cli.py emitted no {marker} line: {fc_proc.stdout[-1000:]}')
        fc = json.loads(marked_lines[-1][len(marker):])
        if not fc.get('predictions'):
            fail(f'forecast_cli.py returned no predictions: {fc}')

    # Verify seed.env key names didn't get exposed or mutated
    if expected_seed_keys != parse_env_key_names(macro_dir / 'seed.env'):
        fail('seed.env keys changed unexpectedly during execution')


def verify_macos_gui_launch(
    *,
    app_copy: Path,
    work_dir: Path,
    expected_seed_keys: list[str],
) -> None:
    step('Launching isolated Macro Terminal.app GUI process')
    exe = app_copy / 'Contents' / 'MacOS' / 'Macro Terminal'
    if not exe.is_file():
        fail(f'Missing macOS executable: {exe}')

    iso_home = work_dir / 'gui_home'
    iso_tmp = work_dir / 'gui_tmp'
    iso_home.mkdir(parents=True, exist_ok=True)
    iso_tmp.mkdir(parents=True, exist_ok=True)
    stdout_log = iso_tmp / 'gui_stdout.log'
    stderr_log = iso_tmp / 'gui_stderr.log'

    env = make_clean_env(home_dir=iso_home, tmp_dir=iso_tmp, data_dir=None, include_python_vars=False)
    app_support = iso_home / 'Library' / 'Application Support' / 'Macro Terminal'

    with stdout_log.open('w', encoding='utf-8') as out_f, stderr_log.open('w', encoding='utf-8') as err_f:
        proc = subprocess.Popen(
            [str(exe), f'--user-data-dir={app_support}'],
            cwd=str(iso_tmp),
            env=env,
            stdout=out_f,
            stderr=err_f,
        )
        try:
            deadline = time.monotonic() + 45.0
            ready = False
            last_status = ''
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    out_tail = stdout_log.read_text(encoding='utf-8', errors='replace')[-1500:]
                    err_tail = stderr_log.read_text(encoding='utf-8', errors='replace')[-1500:]
                    fail(
                        f'Macro Terminal.app exited prematurely with code {proc.returncode}\n'
                        f'stdout={out_tail}\nstderr={err_tail}'
                    )
                env_file = app_support / '.env'
                snap_file = app_support / 'current_macro_data.json'
                db_file = app_support / 'data' / 'quantra.db'
                app_log = app_support / '.local' / 'logs' / 'app.log'

                has_env = env_file.is_file() and env_file.stat().st_size > 0
                has_snap = snap_file.is_file() and snap_file.stat().st_size > 0
                has_db = db_file.is_file() and db_file.stat().st_size > 0
                has_log = False
                if app_log.is_file():
                    log_text = app_log.read_text(encoding='utf-8', errors='replace')
                    has_log = '"scope":"app"' in log_text

                last_status = f'env={has_env} snap={has_snap} db={has_db} log={has_log}'
                if has_env and has_snap and has_db and has_log:
                    ready = True
                    break
                time.sleep(0.5)

            if not ready:
                log_tail = ''
                app_log = app_support / '.local' / 'logs' / 'app.log'
                if app_log.is_file():
                    log_tail = app_log.read_text(encoding='utf-8', errors='replace')[-1500:]
                fail(f'Timed out waiting 45s for packaged app artifacts ({last_status}). app.log:\n{log_tail}')

            # Verify process is still running at verification time
            if proc.poll() is not None:
                fail(f'Macro Terminal.app exited before final alive check (code {proc.returncode})')

            # Verify .env key parity (never print values!)
            seeded_keys = parse_env_key_names(app_support / '.env')
            if sorted(seeded_keys) != sorted(expected_seed_keys):
                fail(f'Seeded .env key names mismatch seed.env: {sorted(seeded_keys)} vs {sorted(expected_seed_keys)}')

            # Verify current_macro_data.json is valid JSON with series
            snap_data = json.loads((app_support / 'current_macro_data.json').read_text(encoding='utf-8'))
            if not isinstance(snap_data, dict) or not snap_data.get('series'):
                fail('Seeded current_macro_data.json is invalid or missing series')

            # Verify quantra.db is a valid SQLite database
            with sqlite3.connect(str(app_support / 'data' / 'quantra.db')) as conn:
                tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                if 'macro_snapshots' not in tables:
                    fail(f'quantra.db missing expected tables: {sorted(tables)}')

            # Verify app.log contents and zero fatal crash/uncaught errors
            app_log_text = (app_support / '.local' / 'logs' / 'app.log').read_text(encoding='utf-8', errors='replace')
            if '"scope":"app"' not in app_log_text:
                fail('app.log missing "scope":"app" startup record')
            bad_entries: list[str] = []
            for raw_ln in app_log_text.splitlines():
                if not raw_ln.strip():
                    continue
                try:
                    entry = json.loads(raw_ln)
                except ValueError:
                    continue
                scope = str(entry.get('scope') or '')
                msg = str(entry.get('msg') or '')
                if (
                    scope in {'main.uncaught', 'main.unhandledRejection', 'renderer.gone', 'child.gone', 'crash'}
                    or 'render-process-gone' in raw_ln
                    or ('crash' in scope.lower() and entry.get('level') == 'error')
                    or ('crash' in msg.lower() and entry.get('level') == 'error')
                ):
                    bad_entries.append(raw_ln)
            if bad_entries:
                fail('app.log recorded fatal/crash errors:\n' + '\n'.join(bad_entries[:5]))
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.SIGTERM)
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)


def verify_macos_dmg(repo_env_keys: list[str] | None) -> None:
    dmgs = sorted(DIST_DIR.glob('Macro Terminal-*.dmg'))
    if not dmgs:
        fail(f'No macOS .dmg found under {DIST_DIR}')
    dmg_path = dmgs[-1]
    if dmg_path.stat().st_size == 0:
        fail(f'macOS .dmg is empty: {dmg_path}')
    step(f'Attaching macOS DMG: {dmg_path.name}')

    attach = subprocess.run(
        ['hdiutil', 'attach', str(dmg_path), '-nobrowse', '-readonly', '-plist'],
        capture_output=True,
        check=False,
    )
    if attach.returncode != 0:
        fail(f'hdiutil attach failed: {attach.stderr.decode(errors="replace")}')

    plist_data = plistlib.loads(attach.stdout)
    mount_points = [
        Path(ent['mount-point'])
        for ent in plist_data.get('system-entities', [])
        if ent.get('mount-point')
    ]
    if not mount_points:
        fail('hdiutil attach succeeded but returned no mount-point')
    mount_point = mount_points[0]
    detached = False

    def detach_dmg() -> None:
        nonlocal detached
        if detached:
            return
        detached = True
        step(f'Detaching DMG: {mount_point}')
        detach = subprocess.run(['hdiutil', 'detach', str(mount_point)], capture_output=True, text=True)
        if detach.returncode != 0:
            subprocess.run(['hdiutil', 'detach', '-force', str(mount_point)], capture_output=True, check=False)

    try:
        with tempfile.TemporaryDirectory(prefix='mt-standalone-') as tmp_root_str:
            tmp_root = Path(tmp_root_str)
            if tmp_root.resolve().is_relative_to(REPO_ROOT.resolve()):
                fail(f'Temporary directory must be outside repo root: {tmp_root}')

            app_copy = tmp_root / 'Macro Terminal.app'
            try:
                src_app = mount_point / 'Macro Terminal.app'
                if not src_app.is_dir():
                    apps = sorted(mount_point.glob('*.app'))
                    if not apps:
                        fail(f'No .app found inside mounted DMG at {mount_point}')
                    src_app = apps[0]
                step(f'Copying {src_app.name} to isolated dir {tmp_root}')
                shutil.copytree(src_app, app_copy, symlinks=True)
            finally:
                detach_dmg()

            resources_dir = app_copy / 'Contents' / 'Resources'
            project_json_path = resources_dir / 'macro-terminal-project.json'
            if not project_json_path.is_file():
                fail(f'Missing {project_json_path}')
            project_json_raw = project_json_path.read_text(encoding='utf-8')
            if str(REPO_ROOT) in project_json_raw:
                fail(f'macro-terminal-project.json contains local checkout path: {project_json_raw}')
            project_cfg = json.loads(project_json_raw)
            if project_cfg.get('projectDir') != 'macro-terminal':
                fail(f'Expected projectDir=="macro-terminal", got {project_cfg}')
            if project_cfg.get('python') != 'python/bin/python3.12':
                fail(f'Expected python=="python/bin/python3.12", got {project_cfg}')
            if project_cfg.get('userData') is not True:
                fail(f'Expected userData==True, got {project_cfg}')
            for k, v in project_cfg.items():
                if isinstance(v, str) and (v.startswith('/') or str(REPO_ROOT) in v):
                    fail(f'Absolute or checkout path in macro-terminal-project.json[{k}]: {v}')

            macro_dir = resources_dir / 'macro-terminal'
            python_bin = resources_dir / 'python' / 'bin' / 'python3.12'
            if not macro_dir.is_dir():
                fail(f'Missing bundled macro-terminal dir: {macro_dir}')
            if not python_bin.is_file() or not os.access(python_bin, os.X_OK):
                fail(f'Missing or non-executable bundled python3.12: {python_bin}')

            seed_env = macro_dir / 'seed.env'
            seed_keys = parse_env_key_names(seed_env)
            if repo_env_keys is not None and sorted(seed_keys) != sorted(repo_env_keys):
                fail(f'macOS seed.env key names mismatch repo .env: {sorted(seed_keys)} vs {sorted(repo_env_keys)}')

            assert_no_forbidden_bundle_files(macro_dir, 'macOS Contents/Resources/macro-terminal')

            for rel in ('electron/ui/index.html', 'electron/ui/current.json', 'electron/ui/dist/renderer.js'):
                target = macro_dir / rel
                if not target.is_file() or target.stat().st_size == 0:
                    fail(f'Missing or empty macOS UI artifact: {target}')
            if str(REPO_ROOT) in (macro_dir / 'electron/ui/current.json').read_text(encoding='utf-8', errors='replace'):
                fail('macOS electron/ui/current.json contains local checkout path')

            # Make Contents/Resources/macro-terminal read-only during Python & GUI execution to verify read-only resilience
            step('Locking Contents/Resources/macro-terminal read-only for standalone tests')
            set_tree_writable(macro_dir, writable=False)
            try:
                # Phase A: clean data dir WITHOUT .env (tests SEED_ENV_FILE fallback)
                data_dir_fallback = tmp_root / 'data_fallback'
                data_dir_fallback.mkdir(parents=True, exist_ok=True)
                verify_python_checks(
                    python_bin=python_bin,
                    macro_dir=macro_dir,
                    work_dir=tmp_root,
                    data_dir=data_dir_fallback,
                    expected_seed_keys=seed_keys,
                    expect_env_file_source=False,
                )

                # Phase B: fresh data dir WITH seeded .env
                data_dir_seeded = tmp_root / 'data_seeded'
                data_dir_seeded.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(seed_env, data_dir_seeded / '.env')
                os.chmod(data_dir_seeded / '.env', 0o600)
                verify_python_checks(
                    python_bin=python_bin,
                    macro_dir=macro_dir,
                    work_dir=tmp_root,
                    data_dir=data_dir_seeded,
                    expected_seed_keys=seed_keys,
                    expect_env_file_source=True,
                )

                # Phase C: full GUI launch in isolated HOME/TMPDIR
                verify_macos_gui_launch(
                    app_copy=app_copy,
                    work_dir=tmp_root,
                    expected_seed_keys=seed_keys,
                )
            finally:
                set_tree_writable(macro_dir, writable=True)
    finally:
        detach_dmg()


def verify_windows_artifacts(repo_env_keys: list[str] | None) -> None:
    step('Inspecting Windows packaging artifacts')
    exes = [p for p in sorted(DIST_DIR.glob('MacroTerminal-Setup-*.exe')) if not p.name.endswith('-private.exe')]
    if not exes:
        exes = sorted(DIST_DIR.glob('MacroTerminal-Setup-*.exe'))
    if not exes:
        fail(f'No Windows installer found under {DIST_DIR}')
    exe_path = exes[-1]
    if exe_path.stat().st_size == 0:
        fail(f'Windows installer is empty: {exe_path}')

    win_res = DIST_DIR / 'win-unpacked' / 'resources'
    if not win_res.is_dir():
        fail(f'Missing Windows unpacked resources dir: {win_res}')

    proj_json = win_res / 'macro-terminal-project.json'
    if not proj_json.is_file():
        fail(f'Missing {proj_json}')
    proj_raw = proj_json.read_text(encoding='utf-8')
    if str(REPO_ROOT) in proj_raw:
        fail(f'Windows macro-terminal-project.json contains checkout path: {proj_raw}')
    proj_cfg = json.loads(proj_raw)
    if proj_cfg.get('projectDir') != 'macro-terminal':
        fail(f'Expected Windows projectDir=="macro-terminal", got {proj_cfg}')
    if proj_cfg.get('python') != 'python/python.exe':
        fail(f'Expected Windows python=="python/python.exe", got {proj_cfg}')
    if proj_cfg.get('userData') is not True:
        fail(f'Expected Windows userData==True, got {proj_cfg}')
    for k, v in proj_cfg.items():
        if isinstance(v, str) and (v.startswith('/') or str(REPO_ROOT) in v):
            fail(f'Absolute or checkout path in Windows macro-terminal-project.json[{k}]: {v}')

    win_macro = win_res / 'macro-terminal'
    win_seed = win_macro / 'seed.env'
    win_seed_keys = parse_env_key_names(win_seed)
    if repo_env_keys is not None and sorted(win_seed_keys) != sorted(repo_env_keys):
        fail(f'Windows seed.env key names mismatch repo .env: {sorted(win_seed_keys)} vs {sorted(repo_env_keys)}')

    win_py = win_res / 'python' / 'python.exe'
    if not win_py.is_file() or win_py.stat().st_size == 0:
        fail(f'Missing or empty Windows python.exe: {win_py}')

    site_packages = win_res / 'python' / 'Lib' / 'site-packages'
    for pkg in ('numpy', 'openpyxl', 'reportlab', 'tzdata'):
        if not (site_packages / pkg).is_dir():
            fail(f'Missing Windows site-packages/{pkg} under {site_packages}')

    for rel in ('electron/ui/index.html', 'electron/ui/current.json', 'electron/ui/dist/renderer.js'):
        target = win_macro / rel
        if not target.is_file() or target.stat().st_size == 0:
            fail(f'Missing or empty Windows UI artifact: {target}')
    if str(REPO_ROOT) in (win_macro / 'electron/ui/current.json').read_text(encoding='utf-8', errors='replace'):
        fail('Windows electron/ui/current.json contains local checkout path')

    assert_no_forbidden_bundle_files(win_macro, 'Windows win-unpacked/resources/macro-terminal')


def main() -> int:
    repo_env = REPO_ROOT / '.env'
    repo_env_keys = parse_env_key_names(repo_env) if repo_env.is_file() else None

    verify_macos_dmg(repo_env_keys)
    verify_windows_artifacts(repo_env_keys)
    step('ALL STANDALONE PACKAGING VERIFICATIONS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())

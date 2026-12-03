"""Checks that only mean something on real Windows. Run with the installer's own Python against the installed scripts."""
import glob
import importlib
import os
import sys
import tempfile
from pathlib import Path
from urllib.request import urlopen
from zoneinfo import ZoneInfo

scripts = Path(sys.argv[1]) / 'scripts'
data = Path(tempfile.mkdtemp())
os.environ['MACRO_TERMINAL_DATA_DIR'] = str(data)
os.chdir(scripts)
sys.path.insert(0, str(scripts))

assert sys.platform == 'win32'
assert sys.flags.utf8_mode, 'PYTHONUTF8 is not active'
assert ZoneInfo('America/New_York').key == 'America/New_York'

failed = []
modules = sorted(Path(f).stem for f in glob.glob('*.py'))
for name in modules:
    try:
        importlib.import_module(name)
    except SystemExit:
        pass
    except BaseException as error:
        failed.append(f'{name}: {type(error).__name__}: {error}')
assert not failed, 'imports failed:\n' + '\n'.join(failed)

import numpy, openpyxl, reportlab  # noqa: E401, E402, F401
import file_lock  # noqa: E402
import secrets_store  # noqa: E402
import workspace  # noqa: E402

path = data / 'x.lock'
with path.open('a') as first, path.open('a') as second:
    file_lock.lock_exclusive(first)
    try:
        file_lock.lock_exclusive(second, blocking=False)
        raise AssertionError('a second holder got the lock')
    except BlockingIOError:
        pass
with path.open('a') as third:
    file_lock.lock_exclusive(third, blocking=False)

with workspace.locked() as store:
    store['preferences']['smoke'] = 'é€ – ok'
with workspace.locked() as store:
    assert store['preferences']['smoke'] == 'é€ – ok'

secrets_store.save_key('FRED_API_KEY', 'smoke-value')
row = next(k for k in secrets_store.status()['keys'] if k['name'] == 'FRED_API_KEY')
assert row['source'] == '.env', row
secrets_store.remove_key('FRED_API_KEY')

with urlopen('https://api.github.com/zen', timeout=20) as response:   # the bundled Python must trust real certificates
    assert response.status == 200

print(f'windows smoke passed: {len(modules)} modules imported')

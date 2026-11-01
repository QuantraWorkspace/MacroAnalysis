"""v16: python logging (rotation, masking, excepthook), heartbeat, data source parsers (fixtures, no network)."""
import json
import logging
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def test_rotating_log_masks_secrets_and_rotates(tmp_path):
    import log_util
    log_util._installed = False
    root = log_util.logger()
    old = list(root.handlers)
    try:
        log_util.install(log_file=tmp_path / 'p.log', level='INFO', max_bytes=300, backups=2)
        for i in range(30):
            root.info('fetch https://x?api_key=SECRET%d&a=1', i)
        for h in root.handlers:
            h.flush()
        text = ''.join(p.read_text() for p in tmp_path.glob('p.log*'))
        assert 'SECRET' not in text and 'api_key=***' in text
        assert (tmp_path / 'p.log.1').exists() and not (tmp_path / 'p.log.3').exists()
    finally:
        for h in root.handlers[:]:
            if h not in old:
                root.removeHandler(h)
        log_util._installed = False


def test_excepthook_logs_uncaught(tmp_path):
    code = ('import sys; sys.path.insert(0, %r); import log_util, pathlib; '
            'log_util.install(log_file=pathlib.Path(%r)); raise RuntimeError("kaboom")') % (str(HERE), str(tmp_path / 'x.log'))
    r = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, env={'KAIROS_NO_FILE_LOG': '1', 'PATH': '/usr/bin:/bin'})
    assert r.returncode == 1 and 'kaboom' in r.stderr                       # default hook still prints
    log = (tmp_path / 'x.log').read_text()
    assert 'CRITICAL' in log and 'uncaught RuntimeError' in log and 'kaboom' in log


def test_heartbeat_reports_ok():
    r = subprocess.run([sys.executable, str(HERE / 'heartbeat.py')], capture_output=True, text=True, cwd=HERE)
    d = json.loads(r.stdout.strip().splitlines()[-1])
    assert r.returncode == 0 and d['ok'] is True and d['checks'] == {'dataDir': True, 'imports': True}

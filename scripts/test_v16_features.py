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


def test_parse_eurostat_minr_fixture():
    import fx_scorecards as fx
    doc = {'dimension': {'time': {'category': {'index': {'2026-08': 0, '2026-09': 1}}}}, 'value': {'0': 3.2, '1': 3.8}}
    rows = fx.parse_eurostat(json.dumps(doc))
    assert rows[-1][1] == 3.8 and rows[-1][0].startswith('2026-09')


def test_hicp_check_core_and_crosscheck():
    import fx_scorecards as fx
    h = [('2026-09-01', 3.8)]
    out = fx.hicp_check(h, [('2026-09-01', 2.5)], [('2026-09-01', 3.8)])
    assert out['core']['value'] == 2.5 and out['crossCheck']['agrees'] is True
    out = fx.hicp_check(h, None, [('2026-09-01', 3.0)])
    assert out['crossCheck']['agrees'] is False


def test_sonia_3m_from_index():
    from datetime import date, timedelta
    import fx_scorecards as fx
    d0 = date(2026, 7, 1)
    rows = [((d0 + timedelta(days=i)).isoformat(), 100 * (1 + 0.04 / 365) ** i) for i in range(0, 120)]
    out = fx.sonia_3m(rows)
    assert out and abs(out[-1][1] - 4.0) < 0.05
    assert fx.parse_boe('29 Oct 2026,121.82470849\n') == [('2026-10-29', 121.82470849)]


def test_jp_cpi_from_ff_maps_release_to_prior_month():
    import fx_scorecards as fx
    assert fx.ff_reference_month('2026-10-22T08:30:00+09:00') == '2026-09-01'
    ev = [{'currency': 'JPY', 'title': fx.JP_CPI_FF_TITLE, 'date': '2026-10-22', 'actual': '2.1%'},
          {'currency': 'JPY', 'title': 'Tokyo Core CPI y/y', 'date': '2026-10-29', 'actual': '2.6%'}]
    assert fx.jp_cpi_from_ff(ev) == [('2026-09-01', 2.1)]

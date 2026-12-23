from datetime import date

import ism

MFG = '''
<h3>THE LAST 12 MONTHS</h3>
<table>
<tr><th scope="row">Nov 2026</th><td class="text-center">55.4</td></tr>
<tr><th scope="row">Oct 2026</th><td class="text-center">55.5</td></tr>
<tr><th scope="row">Sep 2026</th><td class="text-center">54.5</td></tr>
<tr><th scope="row">Aug 2026</th><td class="text-center">54.6</td></tr>
<tr><th scope="row">Jul 2026</th><td class="text-center">55.6</td></tr>
<tr><th scope="row">Jun 2026</th><td class="text-center">53.3</td></tr>
<tr><th scope="row">May 2026</th><td class="text-center">54.0</td></tr>
<tr><th scope="row">Apr 2026</th><td class="text-center">52.7</td></tr>
<tr><th scope="row">Mar 2026</th><td class="text-center">52.7</td></tr>
<tr><th scope="row">Feb 2026</th><td class="text-center">52.4</td></tr>
<tr><th scope="row">Jan 2026</th><td class="text-center">52.6</td></tr>
<tr><th scope="row">Dec 2025</th><td class="text-center">47.9</td></tr>
</table>
'''

SVC = '''
<h3>SERVICES PMI HISTORY</h3>
<table>
<tr><td class="text-center">Nov 2026</td><td class="text-center">55.8</td></tr>
<tr><td class="text-center">Oct 2026</td><td class="text-center">54.5</td></tr>
<tr><td class="text-center">Sep 2026</td><td class="text-center">54.9</td></tr>
<tr><td class="text-center">Aug 2026</td><td class="text-center">55.4</td></tr>
<tr><td class="text-center">Jul 2026</td><td class="text-center">54.1</td></tr>
<tr><td class="text-center">Jun 2026</td><td class="text-center">54.0</td></tr>
<tr><td class="text-center">May 2026</td><td class="text-center">54.5</td></tr>
<tr><td class="text-center">Apr 2026</td><td class="text-center">53.6</td></tr>
<tr><td class="text-center">Mar 2026</td><td class="text-center">54.0</td></tr>
<tr><td class="text-center">Feb 2026</td><td class="text-center">56.1</td></tr>
<tr><td class="text-center">Jan 2026</td><td class="text-center">53.8</td></tr>
<tr><td class="text-center">Dec 2025</td><td class="text-center">53.8</td></tr>
</table>
'''


def test_parse_official_history_tables():
    mfg = ism.parse_history(MFG, 'ism')
    svc = ism.parse_history(SVC, 'services')
    assert mfg[0] == ('2025-12-01', 47.9) and mfg[-1] == ('2026-11-01', 55.4)
    assert svc[0] == ('2025-12-01', 53.8) and svc[-1] == ('2026-11-01', 55.8)
    assert len(mfg) == 12 and len(svc) == 12


def test_gated_page_is_rejected():
    try:
        ism.parse_history('<form name="captcha_form" action="/captcha_resp">', 'ism')
    except ValueError as error:
        assert 'gated' in str(error)
    else:
        raise AssertionError('gated page should fail')


def test_refresh_keeps_verified_snapshot_when_download_fails(tmp_path):
    path = tmp_path / 'ism_verified.json'
    path.write_text(
        '{"verified_on":"2026-12-19","series":{"ism":{"url":"https://example.test/ism",'
        '"values":[["2026-10-01",55.5],["2026-11-01",55.4]]}}}'
    )
    out = ism.refresh_series('ism', today=date(2026, 12, 19), get=lambda url: (_ for _ in ()).throw(OSError('offline')), path=path)
    assert out['live'] is False
    assert out['values'][-1] == ('2026-11-01', 55.4)


def test_refresh_persists_newer_live_history(tmp_path):
    path = tmp_path / 'ism_verified.json'
    path.write_text(
        '{"verified_on":"2026-09-27","series":{"ism":{"url":"old","values":[["2026-08-01",54.6]]}}}'
    )
    pages = {
        ism.report_url('ism', 2026, 12): '<form name="captcha_form">',
        ism.report_url('ism', 2026, 11): MFG,
    }

    def getter(url):
        if url not in pages:
            raise OSError('missing')
        return pages[url]

    out = ism.refresh_series('ism', today=date(2026, 12, 19), get=getter, path=path)
    assert out['live'] is True and out['values'][-1] == ('2026-11-01', 55.4)
    saved = path.read_text()
    assert '55.4' in saved and '2026-11-01' in saved

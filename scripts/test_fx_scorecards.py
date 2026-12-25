from datetime import date
from unittest.mock import patch
import fx_scorecards as fx

FRED = "observation_date,X\n2025-01-01,4.0\n2025-08-01,4.2\n2025-09-01,.\n2026-08-01,4.1\n"
ECB = "KEY,FREQ,TIME_PERIOD,OBS_VALUE\nA,M,2026-08,2.1\nA,M,2026-09,2.3\n"


def test_parsers():
    assert fx.parse_fred_csv(FRED)[-1] == ('2026-08-01', 4.1)
    assert fx.parse_ecb_csv(ECB) == [('2026-08-01', 2.1), ('2026-09-01', 2.3)]
    ons = '{"months":[{"date":"2026 AUG","value":"3.8"},{"date":"2026 SEP","value":"3.5"}],"quarters":[{"date":"2026 Q2","value":"1.4"}]}'
    assert fx.parse_ons(ons, 'M')[-1] == ('2026-09-01', 3.5)
    assert fx.parse_ons(ons, 'Q') == [('2026-04-01', 1.4)]
    assert fx.parse_boe('DATE,IUDBEDR\n28 Oct 2026,3.75\n29 Oct 2026,3.75\n')[-1] == ('2026-10-29', 3.75)
    assert fx.parse_valet('{"observations":[{"d":"2026-10-29","V1":{"v":"2.50"}}]}', 'V1') == [('2026-10-29', 2.5)]
    assert fx.parse_snb('"Date";"D0";"Value"\n"2026-10-22";"ZIGBL";"0"\n"2026-10-22";"ZIG";"-0.25"\n', 'ZIGBL') == [('2026-10-22', 0.0)]
    warehouse = '"Date";"LAUFZEIT";"Value"\n"2026-12-16";"J10M0";"0.448"\n"2026-12-17";"J10M0";"0.51"\n'
    assert fx.parse_snb_warehouse(warehouse)[-1] == ('2026-12-17', 0.51)
    bis = 'TIME_PERIOD,OBS_VALUE\n2026-12-14,1.25\n2026-12-15,1.25\n'
    assert fx.parse_bis_cbpol(bis)[-1] == ('2026-12-15', 1.25)
    mof = 'Date,1Y,10Y\n2026/12/16,1.7,2.70\n2026/12/17,1.75,2.701\n'
    assert fx.parse_mof_jgb(mof)[-1] == ('2026-12-17', 2.701)
    jp = '2025年基準 消費者物価指数 全国 2026年（令和8年）11月分（2026年12月18日公表） 生鮮食品を除く総合指数は103.7 前年同月比は2.6％の上昇'
    assert fx.parse_jp_cpi_page(jp) == [('2026-11-01', 2.6)]
    boj = fx.apply_boj_guideline([('2026-12-15', 1.25)], 'The Bank will encourage the uncollateralized overnight call rate to remain at around 1.5 percent.')
    assert boj[-1][1] == 1.5
    es = '{"dimension":{"time":{"category":{"index":{"2026-Q1":0,"2026-Q2":1}}}},"value":{"0":1.1,"1":1.3}}'
    assert fx.parse_eurostat(es) == [('2026-01-01', 1.1), ('2026-04-01', 1.3)]


def test_meeting_parsers():
    ecb = '<p>16/12/2026 Governing Council of the ECB: monetary policy meeting in Frankfurt (Day 1)</p><p>17/12/2026 Governing Council of the ECB: monetary policy meeting in Frankfurt (Day 2), followed by press conference</p><p>26/11/2026 Governing Council of the ECB: non-monetary policy meeting</p>'
    assert fx.parse_ecb_meetings(ecb) == ['2026-12-17']
    boe = '2026 confirmed dates Thursday 5 November November MPC Thursday 17 December December MPC Current Bank Rate 3.75% 2027 confirmed dates Thursday 4 February Feb'
    assert fx.parse_boe_meetings(boe) == ['2026-11-05', '2026-12-17', '2027-02-04']
    boj = 'Table : 2026 Date of MPM Release Oct. 29 (Thurs.), 30 (Fri.) [PDF] Oct. 30 (Fri.) Dec. 17 (Thurs.), 18 (Fri.) - Dec. 28 (Mon.)'
    assert fx.parse_boj_meetings(boj) == ['2026-10-30', '2026-12-18']
    snb = '10.12.2026 09:30 Monetary policy assessment of 10 December 2026 18.03.2027 09:30 Monetary policy assessment'
    assert fx.parse_snb_meetings(snb) == ['2026-12-10', '2027-03-18']


def test_derived():
    assert round(fx.yoy_from_qoq([('a', 0.5)] * 4)[1], 3) == 2.015
    rows = [('2025-08-01', 4.0), ('2026-02-01', 4.1), ('2026-08-01', 4.5)]
    assert round(fx.change_over(rows)[1], 3) == 0.5
    rate = [('2025-01-01', 3.0), ('2025-12-01', 2.75), ('2026-06-01', 2.5), ('2026-09-01', 2.5)]
    assert fx.last_change(rate) == dict(date='2026-06-01', change=-0.25, previous=2.75)
    assert fx.stance_trend(rate, date(2026, 10, 31)).startswith('Easing (2 cuts')
    assert fx.stance_trend([('2024-01-01', 1.0)], date(2026, 10, 31)).startswith('On hold')
    assert 'hikes' in fx.proxy_read(3.0, 2.5)['read'] and 'hold' in fx.proxy_read(2.55, 2.5)['read']


def test_score_mirrors_usd_formula_and_partial():
    ins = dict(gdp=dict(available=True, value=2.5), cpi=dict(available=False), policy=dict(available=True, value=4.25),
               y10=dict(available=True, value=20.0))
    sc = fx.score_currency(ins, -0.4)
    assert sc['inputScores'] == dict(gdp=2.0, unemployment=2.0, policy=4.4, y10=10.0)   # y10 clamped
    assert sc['missingPillars'] == ['inflation'] and sc['partial']
    expect = (2.0 * 0.25 + 2.0 * 0.20 + 7.2 * 0.20) / 0.65 * 10
    assert sc['score'] == round(expect, 2)


def test_build_marks_unavailable_and_meetings():
    fetched = {}
    for ccy, cfg in fx.CURRENCIES.items():
        for f, spec in cfg['inputs'].items():
            fetched[(ccy, f)] = 'X: Source unavailable.'
    fetched[('EUR', 'policy')] = ([('2026-06-01', 2.25), ('2026-09-16', 2.5)], None)
    fetched[('EUR', 'proxy')] = ([('2026-01-01', 3.0)], None)
    fetched[('USD', 'policy')] = ([('2026-09-17', 4.0)], dict(offline=True, cachedAt='t', offlineReason='r'))
    meetings = dict(ECB=dict(available=True, dates=['2026-10-01', '2026-12-17']))
    out = fx.build(fetched, meetings, today=date(2026, 10, 31))
    assert out['currencies']['JPY']['inputs']['cpi']['available'] is False
    assert out['currencies']['JPY']['score'] is None
    ecb = next(b for b in out['banks'] if b['bank'] == 'ECB')
    assert ecb['nextMeeting'] == '2026-12-17' and ecb['lastChange']['change'] == 0.25
    assert 'stale' in ecb['proxyRead']['read']
    fed = out['banks'][0]
    assert fed['bank'] == 'Fed' and fed['policy']['offline'] is True
    boj = next(b for b in out['banks'] if b['bank'] == 'BoJ')
    assert boj['nextMeeting'] is None


def test_official_source_timeout_covers_slow_ecb_downloads():
    """ECB series can take ~20s; a 20s cap marked live prints as cached last-good."""
    captured = {}

    def fake_get(url, timeout=20, browser=False, limit=None, headers=None):
        captured['timeout'] = timeout
        return 'ok'

    with patch.object(fx, 'http_get', fake_get):
        fx._get('https://data-api.ecb.europa.eu/service/data/LFSI/M.I9.S.UNEHRT.TOTAL0.15_74.T')
    assert captured['timeout'] >= 45


def test_official_policy_infers_last_change():
    entry = fx.bank_entry('BoJ', 'JPY', fx.CURRENCIES['JPY']['inputs']['policy'], [('2026-09-24', 1.25), ('2026-12-19', 1.5)],
                          {}, dict(available=False), {}, date(2026, 12, 19))
    assert entry['lastChange']['change'] == 0.25
    assert fx.CURRENCIES['CHF']['inputs']['policy']['code'] == 'ZIGBL'
    assert fx.CURRENCIES['GBP']['inputs']['gdp']['fetch'].endswith('/pn2/data')
    assert fx.CURRENCIES['AUD']['inputs']['cpi']['id'] == 'CPI 3.10001.10.50.M'
    assert 'USD' in fx.CURRENCIES

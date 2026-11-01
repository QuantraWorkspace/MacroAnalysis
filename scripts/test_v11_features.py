"""Tests for the v11 data archive and missing-data sources."""
from datetime import datetime, timedelta, timezone
import json

import feed_cache
import ff_archive
import fx_scorecards
import surprise_index

NOW = datetime(2026, 11, 1, 6, 0, tzinfo=timezone.utc)


def test_parse_abs_csv_quarters_and_yoy():
    text = 'TIME_PERIOD,OBS_VALUE\n2025-Q3,100.0\n2025-Q4,101.0\n2026-Q1,101.5\n2026-Q2,102.0\n2026-Q3,103.9\n'
    rows = fx_scorecards.parse_abs_csv(text)
    assert rows[0] == ('2025-07-01', 100.0) and rows[-1] == ('2026-07-01', 103.9)
    d, v = fx_scorecards.yoy_from_index(rows, 4)
    assert d == '2026-07-01' and abs(v - 3.9) < 1e-9
    assert fx_scorecards.yoy_from_index(rows[:4], 4) is None


def test_aud_cpi_and_chf_unemployment_now_have_sources():
    assert fx_scorecards.CURRENCIES['AUD']['inputs']['cpi']['kind'] == 'abs'
    assert fx_scorecards.CURRENCIES['CHF']['inputs']['unemployment']['id'] == 'LRHUTTTTCHQ156S'
    assert fx_scorecards.CURRENCIES['JPY']['inputs']['cpi']['kind'] == 'jp_cpi'   # FF archive interim (or e-Stat with ESTAT_APP_ID)


def test_normalize_week_keeps_all_configured_currencies():
    rows = [dict(title='CPI y/y', country='EUR', date='2026-11-03T05:00:00-05:00', impact='High', forecast='2.1%', previous='2.0%'),
            dict(title='Holiday', country='XXX', date='2026-11-03T00:00:00-05:00')]
    out = ff_archive.normalize_week(rows)
    assert len(out) == 1 and next(iter(out.values()))['currency'] == 'EUR'


def test_merge_keeps_actual_once_seen_and_fills_from_page():
    when = '2026-11-03T10:00:00+00:00'
    eid = ff_archive.event_id('CPI y/y', when)
    archive = dict(events={eid: dict(title='CPI y/y', currency='EUR', date=when, impact='High', consensus='2.1%', previous='2.0%', actual='2.3%')})
    schedule = {eid: dict(title='CPI y/y', currency='EUR', date=when, impact='High', consensus='2.1%', previous='2.0%', actual='')}
    merged = ff_archive.merge(archive, schedule, [])
    assert merged[eid]['actual'] == '2.3%'
    page = [dict(title='GDP q/q', currency='JPY', date=when, actual='0.4%', consensus='0.2%', previous='0.1%', impact='Medium')]
    merged = ff_archive.merge({}, {}, page)
    row = next(iter(merged.values()))
    assert row['consensus'] == '0.2%' and row['impact'] == 'Medium' and row['actual'] == '0.4%'


def test_backfill_writes_one_file_per_week(tmp_path):
    calls = []
    def fake(week, now):
        calls.append(week)
        return [dict(title='CPI', currency='CAD', date=f'{week}T13:30:00+00:00', actual='2.0%', consensus='1.9%')]
    out = ff_archive.backfill(3, now=NOW, actuals_fn=fake, archive_dir=tmp_path)
    assert [o['week'] for o in out] == ['2026-10-25', '2026-10-18', '2026-10-11'] == calls
    events = ff_archive.all_events(tmp_path)
    assert len(events) == 3 and all(e['currency'] == 'CAD' for e in events)


def test_refresh_snapshots_raw_only_on_change(tmp_path):
    feed = json.dumps([dict(title='Retail Sales', country='GBP', date='2026-11-02T07:00:00+00:00', impact='High', forecast='0.3%', previous='0.1%')])
    get = lambda url, browser=False: feed
    ff_archive.refresh(now=NOW, get=get, actuals_fn=lambda w, n: [], archive_dir=tmp_path)
    ff_archive.refresh(now=NOW + timedelta(hours=1), get=get, actuals_fn=lambda w, n: [], archive_dir=tmp_path)
    assert len(list((tmp_path / 'raw').glob('*.json'))) == 1
    assert (tmp_path / '2026-11-01.json').exists()


def test_decay_index_weights_recent_high_impact():
    rows = [dict(date=(NOW - timedelta(days=1)).isoformat(), impact='High', z=2.0),
            dict(date=(NOW - timedelta(days=90)).isoformat(), impact='High', z=-2.0),
            dict(date=(NOW - timedelta(days=1)).isoformat(), impact='Holiday', z=-2.0)]
    d = surprise_index.decayed(rows, NOW)
    assert d['n'] == 2 and d['index'] > 50


def test_series_snapshot_dedupes(tmp_path):
    assert feed_cache.snapshot('fx-test', {'a': 1}, NOW, tmp_path) is not None
    assert feed_cache.snapshot('fx-test', {'a': 1}, NOW + timedelta(hours=1), tmp_path) is None
    assert feed_cache.snapshot('fx-test', {'a': 2}, NOW + timedelta(hours=2), tmp_path) is not None
    assert len(list((tmp_path / 'fx-test').glob('*.json'))) == 2


def test_copper_gold_ratio_and_yahoo_parse():
    import cross_asset
    text = json.dumps({'chart': {'result': [{'timestamp': [1793000000, 1793086400], 'indicators': {'quote': [{'close': [5.0, None]}]}}]}})
    assert cross_asset.parse_yahoo_chart(text) == [(datetime.fromtimestamp(1793000000, timezone.utc).date().isoformat(), 5.0)]
    days = [(datetime(2026, 1, 1) + timedelta(days=i)).date().isoformat() for i in range(60)]
    series = {'copper': [(d, 5.0 + i * 0.01) for i, d in enumerate(days)], 'gold': [(d, 4000.0) for d in days]}
    r = cross_asset.ratio(dict(id='cg', name='x', num='copper', den='gold', scale=1000), series)
    assert r['available'] and r['percentile'] == 100 and abs(r['value'] - 5.59 / 4) < 1e-6
    assert not cross_asset.ratio(dict(id='cg', name='x', num='copper', den='gold', scale=1000), {'copper': series['copper'][:5], 'gold': series['gold']})['available']


def test_news_error_reasons_are_specific():
    import news
    from urllib.error import HTTPError, URLError
    assert '429' in news.feed_error(HTTPError('u', 429, 'x', {}, None))
    assert 'blocked' in news.feed_error(URLError('refused'))


# ---- S items -------------------------------------------------------------
from datetime import datetime, timezone, timedelta, date


def test_cot_build_percentile_and_flags():
    import cot
    from config import COT_MARKETS
    code = COT_MARKETS['EUR']
    rows = [{'cftc_contract_market_code': code, 'report_date_as_yyyy_mm_dd': (date(2025, 1, 7) + timedelta(weeks=i)).isoformat() + 'T00:00:00.000',
             'noncomm_positions_long_all': str(1000 - i * 10), 'noncomm_positions_short_all': '500', 'open_interest_all': '10000',
             'market_and_exchange_names': 'EURO FX - CME'} for i in range(40)]
    out = cot.build(rows)
    eur = next(m for m in out['markets'] if m['asset'] == 'EUR')
    assert eur['available'] and eur['flag'] == 'crowded short' and eur['percentile'] <= 10 and eur['change1w'] == -10
    other = next(m for m in out['markets'] if m['asset'] != 'EUR')
    assert other['available'] is False and 'Fewer' in other['reason']


def test_net_liquidity_units_and_change():
    import liquidity
    net = liquidity.net_liquidity([('2026-01-07', 7_000_000), ('2026-01-14', 7_100_000)], [('2026-01-06', 800_000)], [('2026-01-07', 100.0)])
    assert net == [('2026-01-07', 6100.0), ('2026-01-14', 6200.0)]
    assert liquidity.change(net, 7) == 100.0


def test_gold_fair_value_fit():
    import gold_drivers
    days = [(date(2025, 1, 1) + timedelta(days=i)).isoformat() for i in range(120)]
    real = [(d, 2.0 + i * 0.01) for i, d in enumerate(days)]
    gold = [(d, 3000 - 100 * r) for d, r in real]
    gold[-1] = (gold[-1][0], gold[-1][1] + 50)
    fv = gold_drivers.fair_value(gold, real)
    assert fv['available'] and fv['slope'] < 0 and fv['gap'] > 0 and fv['r2'] > 0.9
    assert gold_drivers.fair_value(gold[:10], real)['available'] is False


def test_heatmap_grid_and_cb_detection():
    import risk_heatmap
    wk = {'week': '2026-11-01', 'updatedAt': 'x', 'events': {
        'a': {'currency': 'GBP', 'date': '2026-11-05T12:00:00+00:00', 'impact': 'High', 'title': 'Official Bank Rate'},
        'b': {'currency': 'USD', 'date': '2026-11-03T15:00:00+00:00', 'impact': 'Medium', 'title': 'JOLTS'},
        'c': {'currency': 'USD', 'date': '2026-11-03T16:00:00+00:00', 'impact': 'Holiday', 'title': 'Bank holiday'}}}
    out = risk_heatmap.build(wk)
    assert out['grid']['GBP']['2026-11-05']['cb'] == 'Official Bank Rate' and out['grid']['GBP']['2026-11-05']['score'] == 3
    assert out['grid']['USD']['2026-11-03']['count'] == 1 and out['grid']['USD']['2026-11-03']['score'] == 2


def test_gold_reaction_and_rule_line():
    import event_summary
    t0 = datetime(2026, 10, 30, 12, 30, tzinfo=timezone.utc)
    candles = [{'time': (datetime(2026, 10, 30, 10, tzinfo=timezone.utc) + timedelta(hours=h)).isoformat(), 'close': c} for h, c in enumerate([100, 101, 102, 99])]
    assert event_summary.gold_reaction(candles, t0) == round((99 / 101 - 1) * 100, 3)
    f = dict(currency='USD', title='CPI', actual='0.4%', consensus='0.3%', z=1.2, goldReaction=-0.5)
    assert 'beat' in event_summary.rule_line(f) and '-0.50%' in event_summary.rule_line(f)
    assert 'no comparable' in event_summary.rule_line({**f, 'z': None})


def test_why_gold_citations_numbered():
    import why_gold
    decomp = dict(available=True, date='2026-10-23', goldMove=-1.3, unexplained=-1.2, r2=0.3,
                  drivers=[dict(name='10y real yield', change=0.02, unit='pp', contribution=-0.1, beta=-0.3, url='u')])
    cites = why_gold.inputs(decomp, [dict(title='Gold slides', source='Reuters', published='2026-10-23T10:00', link='l')], [], '2026-10-23')
    assert [c['n'] for c in cites] == [1, 2, 3] and cites[2]['kind'] == 'headline'
    txt = why_gold.rule_text(decomp, cites)
    assert '[1]' in txt and 'unexplained' in txt
    assert 'unavailable' in why_gold.rule_text({'available': False}, [])

"""v14: point-in-time accuracy, trial-counted deflated Sharpe, costs per side, gold month-end series, v2 candidates."""
import json

import pytest


# ---- backtest primitives ------------------------------------------------------------
def test_cost_is_per_side_and_train_window_has_no_entry_cost():
    import backtest_wf as b
    rows = [dict(month='2020-01', net=3, ret=1.0), dict(month='2020-02', net=3, ret=1.0), dict(month='2020-03', net=-3, ret=-1.0)]
    r = b.returns_for(rows, 1.0, cost_bps=10)
    assert r[0] == pytest.approx(1.0)                 # already positioned: no entry cost
    assert r[2] == pytest.approx(1.0 - 2 * 0.10)      # flip = 2 sides
    fixed = b.fixed_positions([dict(month='2020-01', pos=1, ret=1.0)], cost_bps=10)
    assert fixed[0]['ret'] == pytest.approx(0.9)      # a live rule pays its entry


def test_deflated_sharpe_needs_ten_trials_and_counts_all_trials():
    import backtest_wf as b
    few = b.deflated_sharpe(0.2, 120, 0.0, 3.0, [0.1, 0.0, None, 0.2], 4)
    assert few[0] is None and 'at least 10' in few[2]
    t = [0.01 * i for i in range(-5, 6)]
    lo, _, _ = b.deflated_sharpe(0.15, 120, 0.0, 3.0, t, 34)
    hi, _, _ = b.deflated_sharpe(0.15, 120, 0.0, 3.0, t, 11)
    assert lo < hi


def test_sample_moments_and_compounded_drawdown():
    import backtest_wf as b
    sk, ku = b.moments([1.0, 2.0, 3.0, 4.0, 10.0])
    assert sk > 0 and ku > 3
    s = b.stats([-50.0, 100.0, -10.0])
    assert s['maxDrawdownPct'] == -50.0 and s['totalPct'] == pytest.approx(-10.0)


def test_dev_trials_exclude_buy_and_hold():
    import backtest_wf as b
    d = b.dev_trials()
    assert len(d) == 23 and 'BUYHOLD' not in d and all(abs(v) < 0.5 for v in d.values())


# ---- gold series and v2 candidates -------------------------------------------------
def test_gold_series_only_returns_for_contiguous_months():
    import gold_series as g
    rows = [('2020-01-31', 100.0), ('2020-02-28', 110.0), ('2020-04-30', 121.0), ('2020-05-29', 133.1), ('2020-06-03', 140.0)]
    r = g.monthly_returns(rows, '2020-06')
    assert r == {'2020-02': 10.0, '2020-05': 10.0}     # no March gap return, in-progress June dropped


def _ends(closes, start=(2019, 1)):
    y, m = start
    out = {}
    for c in closes:
        out[f'{y}-{m:02d}'] = (f'{y}-{m:02d}-28', c)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def test_momentum_and_trend_rules_use_last_month_end_only():
    import gold_bias_v2 as v
    ends = _ends([100.0] * 12 + [120.0, 90.0])       # 2019-01..2020-02
    pos = v.rule_positions(['2020-02', '2020-03'], ends, {})
    assert pos['MOM_LF']['2020-02'] == 1               # 2020-01 close 120 > 2019-01 close 100
    assert pos['MOM_LF']['2020-03'] == 0               # 2020-02 close 90 < 2019-02 close 100
    assert pos['TREND_or_RYUSD_LF']['2020-03'] == 0    # below its 10-month average, no rates/dollar data


def test_trend_or_rule_goes_long_when_real_yield_and_dollar_fall():
    import gold_bias_v2 as v
    ends = _ends([100.0] * 12 + [120.0, 90.0])
    data = {'DFII10': [('2020-01-15', 1.0), ('2020-02-27', 0.8)], 'DTWEXBGS': [('2020-01-20', 120.0), ('2020-02-20', 118.0)]}
    assert v.rule_positions(['2020-03'], ends, data)['TREND_or_RYUSD_LF']['2020-03'] == 1


def test_ship_decision_rule():
    import gold_bias_v2 as v
    mk = lambda d, s, dd, bs=0.5, bdd=-42.0: dict(deflated=dict(probability=d), strategy=dict(sharpeAnn=s, maxDrawdownPct=dd), buyHold=dict(sharpeAnn=bs, maxDrawdownPct=bdd))  # noqa: E731
    yes = v.ship_decision(mk(0.03, 0.0, -15), mk(0.47, 0.48, -31))
    assert yes['ship'] and yes['live'] == 'v2' and not yes['beatsBuyHoldSharpe'] and yes['framing'] and yes['caveat']
    no = v.ship_decision(mk(0.5, 0.0, -15), mk(0.47, 0.6, -31))
    assert not no['ship'] and no['live'] == 'v1'
    none = v.ship_decision(mk(None, 0.0, -15), mk(0.47, 0.6, -31))
    assert not none['ship']


def test_deflate_withholds_when_not_point_in_time():
    import gold_bias_v2 as v
    m = {'x': v.summarise([dict(month=f'2020-{i:02d}', pos=1, ret=float(i % 3 - 1), gold=1.0) for i in range(1, 13)])}
    v.deflate(m, [0.01 * i for i in range(12)], 34, False)
    assert m['x']['deflated']['probability'] is None and 'point-in-time' in m['x']['deflated']['reason']


def test_composite_z_never_sees_its_own_month():
    import gold_bias_v2 as v
    f = [dict(id='a', series='s', kind='level', sign=1, lagDays=0)]
    months = [f'{2000 + i // 12}-{i % 12 + 1:02d}' for i in range(40)]
    rows = [(f'{2000 + i // 12}-{i % 12 + 1:02d}-15', float(i)) for i in range(40)]
    out = v.signals(months, {'s': rows}, f)
    assert all(o['net'] is None for o in out[:37])     # 36 prior values needed before scoring
    assert out[38]['net'] is not None


# ---- point-in-time accuracy and data plumbing --------------------------------------
def test_latest_pair_respects_release_dates():
    from gold_bias import latest_pair
    s = dict(points=[['2020-01-01', 1.0, '2020-02-05'], ['2020-02-01', 2.0, '2020-03-05']])
    assert latest_pair(s, '2020-02')[0] == 1.0         # Feb data released in March is not visible at Feb cutoff


def test_monthly_collisions_and_yoy_gaps():
    import signal_history as sh
    gaps = {}
    mk = lambda d, v, r: dict(date=d, value=v, released=r)  # noqa: E731
    rows = [mk(f'2019-{m:02d}-01', 100.0, f'2019-{m:02d}-20') for m in (1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12)]
    rows += [mk('2020-01-01', 110.0, '2020-02-10'), mk('2020-02-01', 111.0, '2020-03-10'), mk('2020-03-01', 112.0, '2020-04-10'),
             mk('2020-03-15', 113.0, '2020-04-12')]       # two observations in one reference month: the later one wins
    out = sh._monthly(rows, 'yoy', gaps)
    by = {r[0][:7]: r for r in out}
    assert '2020-02' not in by and by['2020-01'][1] == 10.0     # Feb 2019 missing -> no YoY, not a silent wrong value
    assert by['2020-03'][1] == 13.0 and by['2020-03'][2] == '2020-04-12'
    assert gaps['yoyMissing'] == 1


def test_auth_errors_are_raised_not_swallowed(monkeypatch):
    import signal_history as sh
    import io
    from urllib.error import HTTPError
    def boom(url):
        raise HTTPError(url, 400, 'Bad Request', {}, io.BytesIO(b'{"error_message":"Bad Request.  The value for variable api_key is not registered."}'))
    with pytest.raises(sh.AlfredAuthError) as e:
        sh.fetch_first_release('DFII10', get=boom)
    assert 'api_key=' not in str(e.value)


def test_error_payloads_are_not_cached(tmp_path, monkeypatch):
    import feed_cache
    monkeypatch.setattr(feed_cache, 'CACHE_DIR', tmp_path, raising=False)
    feed_cache.cached_or_fetch('t-err', lambda: dict(error='down'), 1, force=True)
    assert not (tmp_path / 't-err.json').exists()


def test_app_accuracy_uses_point_in_time_series(monkeypatch, tmp_path):
    import app_accuracy as a
    import signal_history as sh
    monkeypatch.setattr(a, 'BACKTEST_CACHE', tmp_path / 'c.json')
    called = {}
    def pit():
        called['pit'] = True
        return [], dict(source='ALFRED')
    monkeypatch.setattr(sh, 'alfred_series', pit)
    monkeypatch.setattr(a, 'gold_month_end_points', lambda: [[f'2020-{m:02d}-01', 100.0 + m] for m in range(1, 13)])
    r = a.historical_gold_backtest([dict(id='tips', points=[['2019-12-01', 9.0]])])
    assert called['pit'] and r['pointInTime'] is True and r['dataNote'].startswith('Point-in-time')
    assert 'allHitRate' in r


def test_median_even_count():
    from model_cards import median
    assert median([1, 3, 2, 4]) == 2.5 and median([3, 1, 2]) == 2 and median([]) is None


def test_feeds_register_v2():
    from config import ROOT
    feeds = json.loads((ROOT / 'scripts' / 'feeds.json').read_text())
    assert feeds['gold-bias-v2']['script'] == 'gold_bias_v2.py'


# ---- v15: v2 is the single live gold bias -------------------------------------------
def _v2_cache(tmp_path, monkeypatch, pos=1, month='2026-11'):
    import feed_cache
    import app_accuracy as a
    monkeypatch.setattr(a, 'LEDGER', tmp_path / 'outcomes.json')
    monkeypatch.setattr(a, 'live_model', lambda: 'v2')
    monkeypatch.setattr(a, 'calendar_month', lambda: month)
    payload = dict(available=True, month=month, decision=dict(live='v2', v2Model='TREND_or_RYUSD_LF'),
                   current={'TREND_or_RYUSD_LF': dict(pos=pos, asOf='2026-10', reason='Gold above its 10-month average.')})
    monkeypatch.setattr(feed_cache, 'load', lambda key, cache_dir=None: dict(payload=payload) if key == 'gold-bias-v2' else None)
    return a


def test_v2_freeze_uses_server_payload_and_first_wins(tmp_path, monkeypatch):
    a = _v2_cache(tmp_path, monkeypatch, pos=1)
    row = a.freeze_gold_bias(payload=dict(model='v2', month='2026-11', bias='cash'))     # renderer value is ignored
    assert row['model'] == 'v2' and row['bias'] == 'long' and row['reason'].startswith('Gold above')
    _v2_cache(tmp_path, monkeypatch, pos=0)
    assert a.freeze_gold_bias(payload=dict(model='v2'))['bias'] == 'long'                # first freeze wins


def test_v1_payloads_not_frozen_while_v2_live(tmp_path, monkeypatch):
    a = _v2_cache(tmp_path, monkeypatch)
    primary = [dict(id='tips', name='10Y TIPS', value=0.5, change=-0.3, score=3.2)]
    assert a.freeze_gold_bias(payload=dict(month='2026-11', bias='bullish', label='BULLISH', net=3.2, strength='medium', items=primary)) is None
    assert not a.LEDGER.exists()


def test_v2_outcomes_and_report_keep_v1_history(tmp_path, monkeypatch):
    import json as _j
    a = _v2_cache(tmp_path, monkeypatch, pos=0, month='2026-11')
    assert a.v2_outcome('long', 1.2) == ('up', True) and a.v2_outcome('cash', -0.5) == ('down', True) and a.v2_outcome('cash', 0.4) == ('up', False)
    a.LEDGER.write_text(_j.dumps(dict(indicators={}, technical={}, goldBias={
        '2026-09': dict(month='2026-09', bias='bullish', label='BULLISH', net=3.0, actualBias='bullish', hit=True),
        'v2:2026-10': dict(month='2026-10', model='v2', bias='cash', label='CASH', net=None, actualBias=None, hit=None)})))
    monkeypatch.setattr(a, 'calendar_month', lambda: '2026-11')
    market = dict(timeframe='1d', stale=False, closedCandles=[dict(time='2026-09-30T00:00:00+00:00', close=2000), dict(time='2026-10-01T00:00:00+00:00', close=2000), dict(time='2026-10-30T00:00:00+00:00', close=1900)])
    a.observe_gold_bias(market)
    rep = a.gold_bias_report(list(_j.loads(a.LEDGER.read_text())['goldBias'].values()))
    assert rep['liveModel'] == 'v2' and rep['scored'] == 1 and rep['hitRate'] == 1.0
    assert rep['v1']['scored'] == 1 and {e['model'] for e in rep['events']} == {'v1', 'v2'}

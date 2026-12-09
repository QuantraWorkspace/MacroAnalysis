"""v12 pro layer: data health, key storage, model accuracy, walk-forward backtest, risk, broker import, why-gold wording."""
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path

import pytest

FIX = Path(__file__).parent / 'fixtures'


# ---- data health -----------------------------------------------------------
def test_cadence_gaps_and_outlier():
    import data_health as h
    days = [(date(2025, 1, 1) + timedelta(days=i)).isoformat() for i in range(400)]
    pts = [[d, 1.0 + (i % 5) * 0.01] for i, d in enumerate(days) if not (100 <= i < 130)]
    assert h.cadence(pts) == ('daily', 1)
    assert len(h.gaps(pts, 1, date(2026, 2, 10))) == 1
    pts[-1][1] = 50.0
    assert h.outlier(pts)['z'] > 5
    monthly = [[f'20{y:02d}-{m:02d}-01', 1.0] for y in (24, 25) for m in range(1, 13)]
    assert h.cadence(monthly)[0] == 'monthly'


def test_series_state_uses_cadence_and_grace(tmp_path):
    import data_health as h
    pts = [[(date(2026, 1, 1) + timedelta(days=i)).isoformat(), float(i)] for i in range(60)]
    last = date(2026, 1, 1) + timedelta(days=59)
    assert h.series_health('x', pts, None, last + timedelta(days=2))['state'] == 'fresh'
    assert h.series_health('x', pts, None, last + timedelta(days=30))['state'] == 'stale'


def test_build_reads_cache_dir(tmp_path, monkeypatch):
    import data_health as h
    (tmp_path / 's.json').write_text(json.dumps(dict(savedAt='2026-11-01T00:00:00+00:00', payload=[['2026-10-30', 1], ['2026-10-31', 2]] * 1)))
    (tmp_path / 'f.json').write_text(json.dumps(dict(savedAt='2026-11-01T00:00:00+00:00', payload={'error': 'down'})))
    monkeypatch.setattr('secrets_store.keychain_get', lambda name: '')
    out = h.build(cache_dir=tmp_path, now=datetime(2026, 11, 1, 1, tzinfo=timezone.utc))
    assert {r['key'] for r in out['series']} == {'s'} and out['feeds'][0]['state'] == 'error'
    assert all('value' not in k for k in out['keys'])


# ---- keys --------------------------------------------------------------------
def test_keychain_rejects_unknown_and_bad_values():
    import secrets_store as s
    with pytest.raises(ValueError):
        s.keychain_set('NOT_A_KEY', 'x')
    with pytest.raises(ValueError):
        s.keychain_set('FRED_API_KEY', 'a\nb')
    assert s.keychain_get('NOT_A_KEY') == ''


def test_env_value_prefers_keychain(monkeypatch, tmp_path):
    import env_util
    monkeypatch.setattr('secrets_store.keychain_get', lambda name: 'from-keychain' if name == 'FRED_API_KEY' else '')
    monkeypatch.setenv('FRED_API_KEY', 'from-env')
    assert env_util.env_value('FRED_API_KEY') == 'from-keychain'
    monkeypatch.setattr('secrets_store.keychain_get', lambda name: '')
    assert env_util.env_value('FRED_API_KEY') == 'from-env'
    f = tmp_path / '.env'
    f.write_text('FRED_API_KEY=from-file\n')
    monkeypatch.delenv('FRED_API_KEY')
    assert env_util.env_value('FRED_API_KEY', f) == 'from-file'


def test_status_never_contains_values(monkeypatch):
    import secrets_store as s
    monkeypatch.setattr(s, 'keychain_get', lambda name: 'SECRET123' if name == 'GEMINI_API_KEY' else '')
    out = json.dumps(s.status())
    assert 'SECRET123' not in out and '"source": "keychain"' in out


# ---- accuracy and backtest ---------------------------------------------------
def test_gold_bias_accuracy_vs_benchmarks():
    from model_cards import gold_bias_accuracy
    rows = [dict(month=f'2020-{i + 1:02d}', bias='bullish', ret=2.0) for i in range(6)]
    a = gold_bias_accuracy(rows)
    assert a['n'] == 5 and a['hitRate'] == 100.0 and a['persistence'] == 100.0 and a['brier'] is None


def test_walk_forward_uses_only_past_and_charges_costs():
    import backtest_wf as b
    rows = [dict(month=f'{2000 + i // 12}-{i % 12 + 1:02d}', net=3.0 if i % 2 else -3.0, ret=1.0 if i % 2 else -1.0) for i in range(96)]
    oos, folds = b.walk_forward(rows, grid=(1.0, 5.0), train=60, test=12, cost_bps=10)
    assert len(oos) == 36 and all(f['threshold'] == 1.0 for f in folds)
    assert folds[0]['trainTo'] < folds[0]['testFrom']
    assert oos[1]['ret'] == pytest.approx(1.0 - 2 * 0.1)       # flip short->long costs 2 units


def test_deflated_sharpe_penalises_many_trials():
    import backtest_wf as b
    trials = [0.2, -0.2, 0.15, -0.1, 0.05, 0.1, -0.15, 0.0, 0.12, -0.05]
    p1, _, _ = b.deflated_sharpe(0.2, 120, 0.0, 3.0, trials, 10)
    p2, sr0, _ = b.deflated_sharpe(0.2, 120, 0.0, 3.0, trials, 100)
    assert sr0 > 0 and p2 < p1 <= 1


# ---- risk ----------------------------------------------------------------------
def test_exposures_var_and_stress():
    import risk
    trades = [dict(symbol='XAUUSD', direction='long', lots=1, entry=4000), dict(symbol='EURUSD', direction='short', lots=1, entry=1.2)]
    spot = {'XAU': 4000.0, 'EUR': 1.2, 'USD': 1.0}
    exp = risk.exposures(trades, spot, lambda s: 100.0 if s == 'XAUUSD' else 100000.0)
    assert exp == {'XAU': 400000.0, 'USD': -400000.0 + 120000.0, 'EUR': -120000.0}
    pnl = [(-1) ** i * i for i in range(100)]
    assert risk.var(pnl, 95) > 0 and risk.var(pnl[:10], 95) is None
    st = {s['id']: s for s in risk.stress(exp, (-1.0, 0.0))}
    assert st['gold_down']['pnl'] == -20000.0 and st['usd_up']['pnl'] == pytest.approx(2400.0)
    assert st['real_up']['moves'] == {'XAU': -0.5}


# ---- broker import -------------------------------------------------------------
def test_parse_mt4_statement():
    import mt_import
    r = mt_import.parse((FIX / 'mt4_statement.htm').read_text(), 'statement.htm')
    assert r['platform'] == 'MT4' and len(r['trades']) == 5 and r['skipped'] == 1
    gold = r['trades'][0]
    assert gold['symbol'] == 'XAUUSD' and gold['exit'] == 4010.4 and gold['openedAt'] == '2026-10-01T09:15:00' and gold['brokerProfit'] == 3015.0
    assert r['trades'][2]['symbol'] == 'XAUUSD' and 'exit' not in r['trades'][2]           # GOLD alias, open trade


def test_parse_mt5_positions_only():
    import mt_import
    r = mt_import.parse((FIX / 'mt5_report.html').read_text(), 'report.html')
    assert r['platform'] == 'MT5' and [t['ticket'] for t in r['trades']] == ['5551']


def test_parse_csv():
    import mt_import
    csv = 'Ticket,Open Time,Type,Size,Item,Price,S / L,T / P,Close Time,Price,Commission,Swap,Profit\n7,2026.10.01 10:00,sell,0.1,usdjpy,150.1,,,2026.10.02 10:00,149.5,0,0,40\n'
    r = mt_import.parse(csv, 'x.csv')
    assert r['trades'][0]['direction'] == 'short' and r['trades'][0]['exit'] == 149.5


def test_import_dedupes(tmp_path):
    import mt_import
    db = tmp_path / 'j.db'
    body = dict(content=(FIX / 'mt4_statement.htm').read_text(), filename='s.htm')
    assert mt_import.run('preview', body, db)['imported'] == 0
    assert mt_import.run('import', body, db)['imported'] == 5
    again = mt_import.run('import', body, db)
    assert again['imported'] == 0 and again['duplicates'] == 5


# ---- why gold wording ------------------------------------------------------------
def test_why_gold_no_double_negative():
    import why_gold
    assert why_gold.move_words(-1.293) == 'fell 1.29%' and why_gold.move_words(0.5) == 'rose 0.50%'
    assert why_gold.clean_signs('Gold moved down by -1.293% today') == 'Gold moved down by 1.293% today'
    decomp = dict(available=True, date='2026-10-23', goldMove=-1.293, unexplained=-1.2, r2=0.3,
                  drivers=[dict(name='VIX', change=0.4, unit='pt', contribution=-0.04, beta=-0.1, url=None)])
    assert 'fell 1.29%' in why_gold.rule_text(decomp, []) and '-1.29' not in why_gold.rule_text(decomp, [])


# ---- v13 point-in-time ALFRED ---------------------------------------------------
def test_monthly_dates_values_by_publication_month():
    import signal_history as s
    rows = [dict(date='2025-09-01', value=100.0, released='2025-10-15'), dict(date='2026-09-01', value=103.0, released='2026-10-15')]
    assert s._monthly(rows, 'yoy') == [['2026-09-01', 3.0, '2026-10-15']]   # reference-dated; release carried for availability
    assert s._monthly([dict(date='2026-10-30', value=2.6, released='2026-10-31')], 'level') == [['2026-10-01', 2.6, '2026-10-31']]


def test_first_release_chunks_when_too_many_vintages(monkeypatch):
    import alfred as s    # fetch_first_release lives in alfred.py (re-exported by signal_history)
    from datetime import date
    calls = []

    def fake(params, get):
        calls.append(params)
        if 'observation_end' not in params:
            raise ValueError('too many vintage dates')
        return [dict(date=params['observation_start'], value=1.0, released=params['observation_start'])]
    monkeypatch.setattr(s, '_alfred_obs', fake)
    out = s.fetch_first_release('X', start='2018-01-01', today=date(2026, 11, 1))
    assert [c['observation_start'] for c in calls[1:]] == ['2018-01-01', '2022-01-01', '2026-01-01'] and len(out) == 3
    assert calls[-1]['realtime_end'] == '9999-12-31'       # FRED rejects a realtime_end after its own (US) today


def test_first_release_chunks_never_send_a_dated_realtime_end_at_or_after_today(monkeypatch):
    # Local date can be a day ahead of FRED's US date; only the open-ended max date is accepted for the present.
    import alfred as s
    from datetime import date
    calls = []

    def fake(params, get):
        calls.append(params)
        if 'observation_end' not in params:
            raise ValueError('too many vintage dates')
        return []
    monkeypatch.setattr(s, '_alfred_obs', fake)
    s.fetch_first_release('X', start='2019-01-01', today=date(2027, 2, 10))    # 2023-2026 chunk's window would end 2027-03-31
    ends = [c['realtime_end'] for c in calls[1:]]
    assert ends == ['2023-03-31', '9999-12-31', '9999-12-31']

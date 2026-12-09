import json


def test_expected_shortfall_is_worst_tail_average():
    import risk

    pnl = list(range(-100, 0))
    assert risk.var(pnl, 95) == 95
    assert risk.expected_shortfall(pnl, 95) == 98
    assert risk.expected_shortfall(pnl[:49], 95) is None


def test_stop_risk_flags_missing_and_wrong_side_stops():
    import risk

    trades = [
        dict(id='a', symbol='XAUUSD', direction='long', lots=1, entry=4000, stop=3950, status='open'),
        dict(id='b', symbol='EURUSD', direction='short', lots=2, entry=1.1, stop=1.11, status='open'),
        dict(id='c', symbol='XAUUSD', direction='long', lots=1, entry=4000, stop=4050, status='open'),
        dict(id='d', symbol='XAUUSD', direction='long', lots=1, entry=4000, status='open'),
    ]
    out = risk.stop_risk(trades, lambda symbol: 100 if symbol == 'XAUUSD' else 100000)
    assert out['totalUsd'] == 5000.0 + 2000.0
    assert out['missing'] == ['XAUUSD']
    assert out['invalid'] == ['XAUUSD']
    assert out['missingRates'] == []


def test_stop_risk_converts_non_usd_quote_currency():
    import risk

    out = risk.stop_risk([
        dict(symbol='USDJPY', direction='short', lots=1, entry=150, stop=151, status='open')
    ], lambda symbol: 100000, {'JPY': 0.0067, 'USD': 1.0})
    assert out['totalUsd'] == 670.0
    assert out['trades'][0]['lossQuote'] == 100000.0


def test_research_snapshot_is_auditable_and_budget_aware(monkeypatch):
    import journal
    import research_risk
    import risk

    monkeypatch.setattr(journal, 'list_trades', lambda: {'trades': [
        dict(id='a', symbol='XAUUSD', direction='long', lots=1, entry=4000, stop=3950, status='open')
    ]})
    monkeypatch.setattr(research_risk, '_signal', lambda: dict(available=True, model='MOM_LF', bias='long', reason='test'))
    monkeypatch.setattr(risk, 'build', lambda trades: dict(
        available=True, trades=len(trades), grossUsd=400000, var={'95': 1000, '99': 2000},
        expectedShortfall={'95': 1500, '99': 2500}, stopRisk={'totalUsd': 5000, 'missing': [], 'invalid': []},
        concentration=[dict(ccy='XAU', sharePct=100.0, usd=400000)], days=100, flags=[],
        exposures=[], stress=[], unsupported=[], missing=[], note='fixture'))
    out = research_risk.build({'equity': 100000, 'riskBudgetPct': 1})
    assert out['status'] == 'review'
    assert out['riskBudget']['riskBudgetUsd'] == 1000
    assert out['flags'] == ['Recorded stop risk exceeds the supplied portfolio risk budget.']
    assert len(out['audit']['inputFingerprint']) == 64
    assert out['audit']['deterministic'] is True and out['audit']['aiDecisionRequired'] is False
    json.dumps(out, allow_nan=False)


def test_feed_registry_exposes_research_risk():
    from pathlib import Path

    feeds = json.loads((Path(__file__).parent / 'feeds.json').read_text())
    assert feeds['research-risk']['script'] == 'research_risk.py'

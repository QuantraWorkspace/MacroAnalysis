"""Auditable research and portfolio-risk snapshot.

This module intentionally does not create trade instructions. It combines the
current deterministic model signal with journal risk, stop-loss risk and a
user-supplied risk budget so an AI or human can review one stable record.
"""
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
import sys


ENGINE_VERSION = 'research-risk-v1'


def _finite(value):
    return type(value) in (int, float) and not isinstance(value, bool) and math.isfinite(value)


def _signal():
    try:
        from feed_cache import load
        cached = load('gold-bias-v2')
        payload = cached.get('payload') if isinstance(cached, dict) else None
        if not isinstance(payload, dict):
            return dict(available=False, reason='No cached gold bias v2 result.')
        decision = payload.get('decision') or {}
        model = decision.get('v2Model') or decision.get('live') or 'v2'
        current = (payload.get('current') or {}).get(model) or {}
        pos = current.get('pos')
        return dict(available=True, model=model, live=decision.get('live'), position=pos,
                    bias='long' if pos == 1 else 'cash' if pos == 0 else 'unavailable',
                    month=current.get('month') or payload.get('month'), asOf=current.get('asOf'),
                    reason=current.get('reason') or decision.get('caveat') or 'No model explanation supplied.',
                    pointInTime=payload.get('pointInTime'), source='gold-bias-v2 cache')
    except Exception as error:  # noqa: BLE001
        return dict(available=False, reason=f'Gold bias context unavailable ({type(error).__name__}).')


def _fingerprint(value):
    encoded = json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    return sha256(encoded).hexdigest()


def build(payload=None):
    payload = payload if isinstance(payload, dict) else {}
    from journal import list_trades
    import risk

    journal = list_trades() if payload.get('trades') is None else dict(trades=payload.get('trades') or [])
    trades = [t for t in journal.get('trades', []) if t.get('status', 'open') == 'open']
    portfolio = risk.build(trades)
    equity = payload.get('equity')
    budget_pct = payload.get('riskBudgetPct', 0.5)
    budget = None
    if _finite(equity) and equity > 0 and _finite(budget_pct) and budget_pct > 0:
        budget = dict(equity=round(equity, 2), riskBudgetPct=round(budget_pct, 3), riskBudgetUsd=round(equity * budget_pct / 100, 2))

    flags = list(portfolio.get('flags') or [])
    if budget:
        stop_total = portfolio.get('stopRisk', {}).get('totalUsd')
        if stop_total is not None and stop_total > budget['riskBudgetUsd']:
            flags.append('Recorded stop risk exceeds the supplied portfolio risk budget.')
    signal = _signal()
    if not signal.get('available'):
        flags.append('No current deterministic gold signal is available.')

    status = 'review' if flags else 'within_review_limits'
    if not trades:
        status = 'no_open_trades'
    audit_input = dict(engine=ENGINE_VERSION, trades=trades, equity=budget,
                       signal=signal, portfolio=portfolio)
    next_actions = []
    if portfolio.get('stopRisk', {}).get('missing'):
        next_actions.append('Add a valid stop to every open trade before treating risk as bounded.')
    if portfolio.get('expectedShortfall', {}).get('95') is None:
        next_actions.append('Collect at least 50 common daily observations before using tail-risk estimates.')
    if budget is None:
        next_actions.append('Supply account equity and a risk budget percentage for portfolio-budget checks.')
    if not next_actions:
        next_actions.append('Review signal, concentration and stress results before accepting any trade.')

    return dict(available=True, engine=ENGINE_VERSION, generatedAt=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                status=status, signal=signal, portfolio=portfolio, riskBudget=budget,
                flags=flags, nextActions=next_actions, audit=dict(inputFingerprint=_fingerprint(audit_input),
                sources=['trade_journal', 'risk model', 'gold-bias-v2 cache'],
                deterministic=True, aiDecisionRequired=False),
                note='Research context and risk controls only. No order, entry, target or sizing instruction is generated.')


if __name__ == '__main__':
    try:
        body = sys.stdin.read()
        print(json.dumps(build(json.loads(body) if body.strip() else {}), allow_nan=False))
    except Exception as error:  # noqa: BLE001
        print(json.dumps({'error': f'Research-risk engine unavailable ({type(error).__name__}).'}))

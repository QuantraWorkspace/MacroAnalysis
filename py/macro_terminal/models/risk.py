"""Portfolio risk from the journal's open trades: per-currency exposure, historical VaR and stress scenarios.

Exposure: a long BASEQUOTE position holds +lots*contract of BASE and -lots*contract*price of QUOTE, valued in USD.
Daily P&L history = sum over currencies of USD exposure x that currency's daily % change vs USD (FRED H.10, XAUS gold),
over the last RISK_LOOKBACK_DAYS. VaR = loss not exceeded on 95% / 99% of those days (historical simulation).
"""
from datetime import date, timedelta
import json
import math
import sys

from config import RISK_FX_SERIES, RISK_LOOKBACK_DAYS, RISK_STRESS, RISK_VAR_LEVELS

CCY = ('USD', 'EUR', 'GBP', 'JPY', 'CHF', 'AUD', 'NZD', 'CAD', 'XAU')


def split(symbol):
    s = symbol.upper().replace('/', '')
    b, q = s[:3], s[3:6]
    return (b, q) if b in CCY and q in CCY else (None, None)


def usd_levels():
    """{ccy: [(date, USD per 1 unit)]}, plus reasons for any missing currency."""
    from series_util import fred_rows, gold_daily
    out, missing = {'USD': None}, {}
    cutoff = (date.today() - timedelta(days=RISK_LOOKBACK_DAYS * 1.5)).isoformat()
    for c, (sid, conv) in RISK_FX_SERIES.items():
        try:
            rows, _ = fred_rows(sid)
        except Exception as e:  # noqa: BLE001
            missing[c] = f'FRED {sid} unavailable ({type(e).__name__})'
            continue
        out[c] = [(d, v if conv == 'usd_per' else 1 / v) for d, v in rows if d >= cutoff and v]
    try:
        g, _ = gold_daily()
        out['XAU'] = [(d, v) for d, v in g if d >= cutoff]
    except Exception as e:  # noqa: BLE001
        missing['XAU'] = f'Gold daily unavailable ({type(e).__name__})'
    return out, missing


def exposures(trades, spot, contract_size):
    exp = {}
    for t in trades:
        b, q = split(t['symbol'])
        if not b:
            continue
        sign = 1 if t['direction'] == 'long' else -1
        units = sign * t['lots'] * contract_size(t['symbol'])
        exp[b] = exp.get(b, 0.0) + units * spot.get(b, 0)
        exp[q] = exp.get(q, 0.0) - units * t['entry'] * spot.get(q, 0)
    return {c: round(v, 2) for c, v in exp.items()}


def daily_returns(levels):
    rets = {}
    for c, rows in levels.items():
        if not rows:
            continue
        rows = rows[-(RISK_LOOKBACK_DAYS + 1):]
        rets[c] = {b[0]: b[1] / a[1] - 1 for a, b in zip(rows, rows[1:])}
    return rets


def hist_pnl(exp, rets):
    days = None
    for c in exp:
        if c == 'USD':
            continue
        ds = set(rets.get(c, {}))
        days = ds if days is None else days & ds
    days = sorted(days or [])
    return [sum(v * rets[c][d] for c, v in exp.items() if c != 'USD') for d in days], days


def var(pnl, level):
    if len(pnl) < 50:
        return None
    s = sorted(pnl)
    return round(-s[int(len(s) * (1 - level / 100))], 2)


def expected_shortfall(pnl, level):
    """Average loss in the worst tail; withheld until the history is useful."""
    if len(pnl) < 50:
        return None
    # Subtract a tiny epsilon so 95% of 100 observations produces exactly the
    # five-observation tail instead of six because of binary float rounding.
    tail_n = max(1, math.ceil(len(pnl) * (100 - level) / 100 - 1e-12))
    worst = sorted(pnl)[:tail_n]
    return round(-sum(worst) / len(worst), 2)


def stop_risk(trades, contract_size, usd_per_currency=None):
    """Per-trade loss to the recorded stop, converted to USD when rates exist."""
    usd_per_currency = usd_per_currency or {'USD': 1.0}
    rows, total, missing, invalid, missing_rates = [], 0.0, [], [], []
    for trade in trades:
        if trade.get('status', 'open') != 'open':
            continue
        symbol = str(trade.get('symbol') or '').upper()
        stop, entry = trade.get('stop'), trade.get('entry')
        if stop is None:
            missing.append(symbol or 'unknown')
            continue
        try:
            entry, stop = float(entry), float(stop)
            lots = float(trade.get('lots', 0))
            distance = entry - stop if trade.get('direction') == 'long' else stop - entry
            _, quote = split(symbol)
            quote_usd = usd_per_currency.get(quote) if quote else None
            if not quote_usd or quote_usd <= 0:
                missing_rates.append(symbol or 'unknown')
                continue
            loss_quote = distance * lots * contract_size(symbol)
            loss = loss_quote * quote_usd
        except (TypeError, ValueError, KeyError):
            invalid.append(symbol or 'unknown')
            continue
        if not math.isfinite(loss) or loss <= 0:
            invalid.append(symbol or 'unknown')
            continue
        loss = round(loss, 2)
        total += loss
        rows.append(dict(id=trade.get('id'), symbol=symbol, direction=trade.get('direction'), lossUsd=loss,
                         quote=quote, lossQuote=round(loss_quote, 2)))
    return dict(totalUsd=round(total, 2), trades=rows, missing=sorted(set(missing)),
                invalid=sorted(set(invalid)), missingRates=sorted(set(missing_rates)))


def concentration(exposures):
    """Absolute non-USD exposure share by currency."""
    rows = [e for e in exposures if e[0] != 'USD']
    gross = sum(abs(v) for _, v in rows)
    if not gross:
        return []
    return [dict(ccy=c, sharePct=round(abs(v) / gross * 100, 1), usd=round(v, 2))
            for c, v in sorted(rows, key=lambda x: -abs(x[1]))]


def stress(exp, beta):
    real_beta_pct_per_pp, r2 = beta if beta else (None, None)
    out = []
    for sc in RISK_STRESS:
        moves = {}
        for c in exp:
            if c == 'USD':
                continue
            m = 0.0
            if 'usd' in sc and c != 'XAU':
                m += -sc['usd']
            if 'gold' in sc and c == 'XAU':
                m += sc['gold']
            if 'realBp' in sc and c == 'XAU' and real_beta_pct_per_pp is not None:
                m += real_beta_pct_per_pp * sc['realBp'] / 100
            m += (sc.get('havens') or {}).get(c, 0.0)
            moves[c] = m
        pnl = sum(exp[c] * moves[c] / 100 for c in moves)
        note = f'Gold via the 2y gold/real-yield slope ({real_beta_pct_per_pp:+.2f}% per +1pp, fit R² {r2:.2f}: weak link).' if real_beta_pct_per_pp is not None and 'realBp' in sc else ''
        if 'realBp' in sc and real_beta_pct_per_pp is None:
            note = 'Unavailable: no gold/real-rate slope.'
        out.append(dict(id=sc['id'], label=sc['label'], pnl=round(pnl, 2), moves={k: round(v, 2) for k, v in moves.items() if v}, note=note))
    return out


def real_rate_beta():
    try:
        from feed_cache import load
        fv = load('gold-drivers')['payload']['fairValue']
        return (fv['slope'] / fv['fair'] * 100, fv['r2']) if fv.get('available') else None   # % gold per +1pp real yield, fit R2
    except (TypeError, KeyError, ZeroDivisionError):
        return None


def build(trades=None):
    from journal import contract_size, list_trades
    trades = trades if trades is not None else [t for t in list_trades()['trades'] if t['status'] == 'open']
    if not trades:
        return dict(available=False, reason='No open trades in the journal. Add or import trades to see exposure, VaR and stress.')
    levels, missing = usd_levels()
    spot = {c: (rows[-1][1] if rows else 0) for c, rows in levels.items() if c != 'USD'}
    spot['USD'] = 1.0
    unknown = sorted({t['symbol'] for t in trades if not split(t['symbol'])[0]})
    exp = exposures(trades, spot, contract_size)
    lacking = [c for c in exp if c != 'USD' and not spot.get(c)]
    rets = daily_returns({c: v for c, v in levels.items() if c != 'USD'})
    pnl, days = hist_pnl({c: v for c, v in exp.items() if c not in lacking}, rets)
    beta = real_rate_beta()
    gross = sum(abs(v) for c, v in exp.items() if c != 'USD')
    stops = stop_risk(trades, contract_size, spot)
    flags = []
    if stops['missing']:
        flags.append('Open trades without a stop are not bounded by the journal.')
    if stops['invalid']:
        flags.append('Some stops are on the wrong side of entry and were excluded.')
    if stops['missingRates']:
        flags.append('Some stop risks lack a current quote-currency-to-USD conversion.')
    if len(pnl) < 50:
        flags.append('Tail risk is withheld until at least 50 common daily observations exist.')
    return dict(available=True, trades=len(trades), exposures=[dict(ccy=c, usd=v) for c, v in sorted(exp.items(), key=lambda kv: -abs(kv[1]))],
                grossUsd=round(gross, 2), var={str(lv): var(pnl, lv) for lv in RISK_VAR_LEVELS},
                expectedShortfall={str(lv): expected_shortfall(pnl, lv) for lv in RISK_VAR_LEVELS},
                stopRisk=stops, concentration=concentration(list(exp.items())), days=len(pnl),
                window=dict(start=days[0], end=days[-1]) if days else None, stress=stress(exp, beta),
                unsupported=unknown, missing={c: missing.get(c, 'no USD rate') for c in lacking},
                flags=flags,
                note='One-day historical-simulation VaR and expected shortfall on current exposures. FX from FRED H.10 (about a week behind), gold from XAUS.')


if __name__ == '__main__':
    body = sys.stdin.read() if not sys.stdin.isatty() else ''
    trades = (json.loads(body).get('trades') if body.strip() else None)
    print(json.dumps(build(trades)))

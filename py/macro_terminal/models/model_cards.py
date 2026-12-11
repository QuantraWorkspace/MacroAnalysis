"""Model cards (inputs, method, limits) and forecast accuracy vs naive benchmarks.

Benchmarks: persistence / random walk (next = last value or last month's direction) and climatology (most common class so far).
Brier scores need probabilities; none of these models emit calibrated probabilities, so Brier is reported as not applicable
rather than invented from scores.
"""
from collections import Counter
from datetime import datetime, timezone
import json

from config import ACCURACY_MIN_N, CACHE_DIR, GOLD_V2_FEATURES, ROOT, live_model_paths

SIGN = lambda x: (x > 0) - (x < 0)  # noqa: E731


def gold_bias_accuracy(rows):
    """rows: chronological {month, bias, ret}. Hit = predicted class == realised class (±1% band)."""
    from gold_bias import classify_return
    real = [(r, classify_return(r['ret'])) for r in rows]
    model = persist = clim = n = dn = dhit = 0
    seen = Counter()
    prev = None
    for r, actual in real:
        if actual is None:
            continue
        if prev is not None:
            n += 1
            model += r['bias'] == actual
            persist += prev == actual
            clim += (seen.most_common(1)[0][0] if seen else 'choppy') == actual
            if r['bias'] in ('bullish', 'bearish'):
                dn += 1
                dhit += r['bias'] == actual
        seen[actual] += 1
        prev = actual
    pct = lambda h, k: round(h / k * 100, 1) if k else None  # noqa: E731
    return dict(n=n, hitRate=pct(model, n), persistence=pct(persist, n), climatology=pct(clim, n),
                directionalN=dn, directionalHitRate=pct(dhit, dn), brier=None,
                brierNote='Not applicable: the bias is a 3-class rule output, not a probability.')


def median(xs):
    xs = sorted(xs)
    if not xs:
        return None
    k = len(xs) // 2
    return xs[k] if len(xs) % 2 else round((xs[k - 1] + xs[k]) / 2, 4)


def indicator_forecast_accuracy():
    """Forecast engine point estimates vs the realised value, against persistence (last value) and the engine's baseline."""
    from database import get_connection
    try:
        with get_connection() as c:
            rows = c.execute('''SELECT p.indicator_id id, p.name, p.target_date, p.last_value, p.estimate, p.low, p.high, p.baseline, o.value actual
                FROM forecast_predictions p JOIN macro_observations o ON o.series_id = p.indicator_id AND o.observation_date = p.target_date
                WHERE p.estimate IS NOT NULL AND p.last_value IS NOT NULL
                  AND p.rowid = (SELECT MIN(q.rowid) FROM forecast_predictions q
                                 WHERE q.indicator_id = p.indicator_id AND q.target_date = p.target_date AND q.estimate IS NOT NULL)''').fetchall()
    except Exception as e:  # noqa: BLE001
        return dict(available=False, reason=f'Database unavailable: {type(e).__name__}')
    rows = [dict(r) for r in rows]
    if not rows:
        return dict(available=False, reason='No forecast target month has a published actual yet.')
    by = {}
    for r in rows:
        by.setdefault(r['id'], []).append(r)
    per = []
    for k, rs in sorted(by.items()):
        mae = sum(abs(r['estimate'] - r['actual']) for r in rs) / len(rs)
        rw = sum(abs(r['last_value'] - r['actual']) for r in rs) / len(rs)
        moves = [r for r in rs if r['actual'] != r['last_value'] and r['estimate'] != r['last_value']]
        hits = sum(SIGN(r['estimate'] - r['last_value']) == SIGN(r['actual'] - r['last_value']) for r in moves)
        cover = [r for r in rs if r['low'] is not None and r['high'] is not None]
        per.append(dict(id=k, name=rs[0]['name'], n=len(rs), mae=round(mae, 4), maeRandomWalk=round(rw, 4),
                        theilU=round(mae / rw, 2) if rw else None, directionN=len(moves), directionHit=round(hits / len(moves) * 100, 1) if moves else None,
                        coverage=round(sum(r['low'] <= r['actual'] <= r['high'] for r in cover) / len(cover) * 100, 1) if cover else None))
    us = sorted(p['theilU'] for p in per if p['theilU'] is not None)
    n = sum(p['n'] for p in per)
    return dict(available=True, n=n, indicators=per, medianTheilU=median(us),
                smallSample=n < ACCURACY_MIN_N, beatsRandomWalk=sum(u < 1 for u in us), of=len(us),
                note='Theil U = model MAE / random-walk MAE (< 1 beats "no change"). Coverage = share of actuals inside the low–high range. '
                     'Only the earliest run per indicator and target month is scored (re-runs would overlap and inflate n). '
                     'Actuals are the latest database values, not first prints: no first-release archive exists for these yet, '
                     'so revisions after the forecast count against or for the model.')


def consensus_accuracy():
    """ForexFactory consensus vs persistence (previous value) on archived releases."""
    from event_reaction import parse_number
    from ff_archive import all_events
    rows = []
    for e in all_events():
        a, c, p = parse_number(e.get('actual')), parse_number(e.get('consensus')), parse_number(e.get('previous'))
        if None not in (a, c, p):
            rows.append((a, c, p, e.get('impact')))
    if not rows:
        return dict(available=False, reason='No archived releases with actual, consensus and previous.')
    closer = sum(abs(a - c) < abs(a - p) for a, c, p, _ in rows)
    ties = sum(abs(a - c) == abs(a - p) for a, c, p, _ in rows)
    moves = [(a, c, p) for a, c, p, _ in rows if c != p and a != p]
    hits = sum(SIGN(c - p) == SIGN(a - p) for a, c, p in moves)
    return dict(available=True, n=len(rows), closerThanPrevious=round(closer / len(rows) * 100, 1), ties=ties,
                directionN=len(moves), directionHit=round(hits / len(moves) * 100, 1) if moves else None,
                note='Share of releases where consensus was closer to the actual than the previous print (persistence). Direction hit = consensus '
                     'called the sign of the change vs previous correctly, when both moved.')


def v2_accuracy(summary):
    if not summary:
        return dict(available=False, reason='v2 has not been evaluated yet: open Backtest to build it.')
    return dict(available=True, summary=summary,
                note='Out-of-sample walk-forward on the same months for every model, point-in-time inputs, costs included.')


def cards():
    model = json.loads((ROOT / 'data' / 'gold_bias_model.json').read_text())
    try:
        fx = json.loads((CACHE_DIR / 'fx-scorecards.json').read_text())['payload']
    except (OSError, ValueError, KeyError):
        fx = {}
    live = {}
    for path in dict.fromkeys(live_model_paths()):
        try:
            live = json.loads(path.read_text())
            break
        except (OSError, ValueError):
            continue
    gold = dict(id='gold-bias', name='Gold monthly bias v1', status='live' if live.get('live', 'v1') == 'v1' else 'selectable', output='Bullish / bearish / choppy for XAU/USD this month, with strength',
                inputs=[dict(name=d['name'], weight=d['weight'], id=d['id']) for d in model['drivers']],
                method='Change-led score of US drivers from the prior completed month (month-start vintage): each driver scores its '
                       'change (and a light level anchor), weighted and clamped to ±10. |net| ≥ '
                       f"{model['thresholds']['direction']} gives a direction; strength from |net|.",
                limits=['In-sample-tuned: weights were chosen by looking at 2006–2026 data, so even its walk-forward record flatters it.',
                        'Point-in-time only with FRED_API_KEY (ALFRED first releases dated by publication month); otherwise revised data with look-ahead.',
                        'US-only drivers; ignores central-bank buying, ETF flows, positioning and geopolitics, which dominated 2022–2026.',
                        'Monthly horizon only; says nothing about intramonth path or entries.'],
                source='data/gold_bias_model.json · scripts/gold_bias.py')
    fxcard = dict(id='fx-scores', name='Currency scorecards and pair scores', output='Per-currency macro score; pair score = base − quote',
                  inputs=[dict(name=k.title(), weight=v) for k, v in (fx.get('weights') or {}).items()],
                  method='Each currency scores growth (real GDP y/y vs trend), inflation (CPI y/y vs 2%), employment (12-month change in '
                         'unemployment) and monetary inputs (policy rate, 10y yield), using official or FRED/OECD data. Missing pillars are '
                         'dropped and the weight re-spread (marked partial).',
                  limits=['Releases differ in timing across countries; scores mix data of different ages.',
                          'Relative macro scores are slow; they do not time FX moves.',
                          'No archived score history before v11, so there is no accuracy record yet.'],
                  source='scripts/fx_scorecards.py')
    fc = dict(id='forecasts', name='Indicator forecasts (AI-assisted)', output='Next-print estimate with a low–high range per US indicator',
              inputs=[dict(name='Indicator history from the macro database'), dict(name='Gemini model (if a key is set), else statistical baseline')],
              method='Gemini proposes an estimate grounded on recent history; a statistical baseline (and its historical MAE) is stored with every '
                     'run so the estimate can be scored against it.',
              limits=['Few scored months so far: treat skill numbers as provisional.', 'Re-runs for the same target month overlap.',
                      'Model output; not investment advice.'],
              source='scripts/forecast.py · forecast_predictions table')
    v2name = live.get('v2Model') or 'not built yet'
    v2 = dict(id='gold-bias-v2', name=f'Gold monthly bias v2 ({v2name})', status='live' if live.get('live') == 'v2' else 'experimental',
              output='Long gold or cash for the month (no shorts)' if v2name.endswith('_LF') else 'Long / short / flat gold for the month',
              inputs=[dict(name=f['name']) for f in GOLD_V2_FEATURES],
              method=('Chosen from three point-in-time candidates by out-of-sample deflated Sharpe: an equal-weight composite of the '
                      'listed drivers (long/short), 12-month momentum (long or cash) and trend-or-falling-real-yield-and-dollar (long or '
                      'cash). The two rules have no parameters; the composite tunes only its threshold, walk-forward.'),
              limits=['No candidate clears the 0.95 deflated-Sharpe bar: the value is risk reduction versus buy-and-hold, not a proven edge.',
                      'Its Sharpe is below buy-and-hold out of sample; it wins on max drawdown by sitting in cash in downtrends.',
                      'Rule chosen after seeing Dev\'s 2006–2026 research; all 34 specs tried are counted in the deflated Sharpe.',
                      'GC=F front-month futures with no roll adjustment; surprise index history too short to test.'],
              source='scripts/gold_bias_v2.py · data/gold_bias_live.json', decision=live.get('decision'), summary=live.get('summary'))
    return [gold, v2, fxcard, fc]


def build():
    from config import BACKTEST_START_MONTH
    from signal_history import history
    h = history(BACKTEST_START_MONTH)
    gold_acc = gold_bias_accuracy(h['rows']) if h.get('available') else dict(reason=h.get('reason'))
    if h.get('available'):
        gold_acc.update(pointInTime=h['pointInTime'], dataNote=h['dataNote'], fromMonth=h['rows'][0]['month'], toMonth=h['rows'][-1]['month'])
    from backtest_wf import fx_pairs_status
    c = cards()
    c[0]['accuracy'] = gold_acc
    c[1]['accuracy'] = v2_accuracy(c[1].get('summary'))
    c[2]['accuracy'] = dict(available=False, reason=fx_pairs_status()['reason'])
    c[3]['accuracy'] = indicator_forecast_accuracy()
    return dict(builtAt=datetime.now(timezone.utc).isoformat(timespec='seconds'), cards=c, consensus=consensus_accuracy())


if __name__ == '__main__':
    print(json.dumps(build()))

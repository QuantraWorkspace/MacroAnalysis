"""Post-release summaries: actual vs consensus, surprise z-score and the first gold reaction, per released event.

Built for High/Medium releases in the last SUMMARY_LOOKBACK_H hours from the ForexFactory archive. Each summary is
cached in SUMMARY_DIR/<event id>.json once written. Gemini writes up to 3 lines from the computed facts only;
without a key (or on failure) a rule-based line is used.
"""
from datetime import datetime, timedelta, timezone
import json

from config import CACHE_DIR, SUMMARY_DIR, SUMMARY_IMPACTS, SUMMARY_LOOKBACK_H, SUMMARY_MAX_ITEMS
from live_data import atomic_json


def gold_reaction(candles, when, minutes=60):
    """Gold % change from the last 1h close before the release to the first close >= when + minutes."""
    before = after = None
    for c in candles:
        t = datetime.fromisoformat(c['time'])
        if t + timedelta(hours=1) <= when:
            before = c['close']
        elif t + timedelta(hours=1) >= when + timedelta(minutes=minutes) and after is None:
            after = c['close']
    return None if before is None or after is None else round((after / before - 1) * 100, 3)


def rule_line(f):
    if f['z'] is None:
        return f"{f['currency']} {f['title']}: {f['actual']} (no comparable consensus)."
    word = 'beat' if f['z'] > 0.25 else 'miss' if f['z'] < -0.25 else 'in line'
    g = '' if f['goldReaction'] is None else f"; gold {f['goldReaction']:+.2f}% in the first hour"
    return f"{f['currency']} {f['title']}: {f['actual']} vs {f['consensus']} consensus ({word}, z {f['z']:+.2f}){g}."


def build(now=None, generate=None, summary_dir=None):
    from ff_archive import all_events
    from surprise_index import normalised
    now = now or datetime.now(timezone.utc)
    d = summary_dir or SUMMARY_DIR
    cutoff = now - timedelta(hours=SUMMARY_LOOKBACK_H)
    events = all_events()
    zs = {(r['currency'], r['title'], r['date']): r['z'] for r in normalised([e for e in events if e.get('actual') and e.get('consensus')])}
    try:
        candles = json.loads((CACHE_DIR / 'gold-1h.json').read_text())['payload']['candles']
    except (OSError, ValueError, KeyError):
        candles = []
    out = []
    for e in sorted(events, key=lambda e: e['date'], reverse=True):
        when = datetime.fromisoformat(e['date'])
        if not e.get('actual') or e.get('impact') not in SUMMARY_IMPACTS or not cutoff <= when <= now:
            continue
        if len(out) >= SUMMARY_MAX_ITEMS:
            break
        path = d / f"{e['id']}.json"
        if path.exists():
            try:
                cached = json.loads(path.read_text())
                if 'check' not in cached:
                    from claim_check import check_text
                    cached['check'] = check_text(cached.get('text', ''), cached.get('facts', {}), 'the recorded release (actual, consensus, previous) or the gold candles')
                out.append(cached)
                continue
            except ValueError:
                pass
        facts = dict(id=e['id'], currency=e['currency'], title=e['title'], impact=e['impact'], date=e['date'], actual=e['actual'],
                     consensus=e.get('consensus') or None, previous=e.get('previous') or None,
                     z=zs.get((e['currency'], e['title'], e['date'])), goldReaction=gold_reaction(candles, when),
                     source=e.get('actualSourceUrl'))
        summary = dict(facts=facts, text=rule_line(facts), mode='rules', builtAt=now.isoformat(timespec='seconds'))
        try:
            from gemini import generate_text
            text = (generate or generate_text)('In at most 3 short lines, summarise this economic release for an FX and gold trader. '
                                               'Use ONLY these facts; if goldReaction is null say the reaction is not yet available; goldReaction is a percent change, write it with a % sign and 2 decimals. '
                                               'No advice.\n' + json.dumps(facts), 200)
            if text:
                summary.update(text=text.strip(), mode='ai')
        except ValueError as error:
            summary['note'] = f'AI summary failed ({error}); rule-based line shown.'
        from claim_check import check_text
        summary['check'] = check_text(summary['text'], facts, 'the recorded release (actual, consensus, previous) or the gold candles')
        if facts['goldReaction'] is not None or now - when > timedelta(hours=3):   # cache once the reaction window has passed
            atomic_json(path, summary)
        out.append(summary)
    return dict(builtAt=now.isoformat(timespec='seconds'), lookbackHours=SUMMARY_LOOKBACK_H, impacts=list(SUMMARY_IMPACTS), items=out)


if __name__ == '__main__':
    try:
        print(json.dumps(build(), allow_nan=False))
    except Exception as error:
        print(json.dumps({'error': str(error) if isinstance(error, ValueError) else 'Release summaries unavailable.'}))

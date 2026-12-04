"""'Why did gold move?': explains the latest daily gold move from computed inputs only, with numbered citations.

Inputs: the driver decomposition (gold_drivers), headlines tagged XAU/USD in the last WHY_GOLD_NEWS_H hours (news
cache), and that day's High/Medium releases (ForexFactory archive). Gemini must cite the numbered inputs; without
a key the rule-based explanation lists the same inputs. Cached per gold date.
"""
from datetime import datetime, timedelta, timezone
import json
import re

from config import CACHE_DIR, WHY_GOLD_DIR, WHY_GOLD_NEWS_H
from live_data import atomic_json


def inputs(decomp, news, releases, day):
    cites = []
    for d in decomp.get('drivers', []):
        cites.append(dict(kind='driver', text=f"{d['name']} change {d['change']:+.3f}{d['unit']} on {decomp['date']}, contribution {d['contribution']:+.2f}% (beta {d['beta']:+.2f})", url=d['url']))
    if decomp.get('available'):
        cites.append(dict(kind='driver', text=f"Unexplained by rates/USD/VIX: {decomp['unexplained']:+.2f}% (model R2 {decomp['r2']:.2f})", url=None))
    for r in releases:
        cites.append(dict(kind='release', text=f"{r['currency']} {r['title']} {r.get('actual')} vs {r.get('consensus') or 'n/a'} ({r['date'][:16]}Z)", url=r.get('actualSourceUrl')))
    for n in news:
        cites.append(dict(kind='headline', text=f"{n['title']} ({n.get('source')}, {str(n.get('published'))[:16]})", url=n.get('link') or n.get('url')))
    return [dict(n=i + 1, **c) for i, c in enumerate(cites)]


def move_words(pct):
    """'rose 0.52%' / 'fell 1.29%' / 'was flat': the sign lives in the verb, never as a minus after 'fell'."""
    if pct is None:
        return 'moved (size unavailable)'
    return 'was flat' if abs(pct) < 0.005 else f"{'rose' if pct > 0 else 'fell'} {abs(pct):.2f}%"


NEG_AFTER_DOWN = re.compile(r'\b(down|fell|declined|dropped|lower|decreased|slid|lost)(\s+by)?\s+-(?=\d)', re.I)


def clean_signs(text):
    """Remove the double negative ('moved down by -1.29%') that LLM text sometimes produces."""
    return NEG_AFTER_DOWN.sub(lambda m: f"{m[1]}{m[2] or ''} ", text)


def rule_text(decomp, cites):
    if not decomp.get('available'):
        return 'Driver model unavailable; see the cited headlines and releases.'
    top = sorted(decomp['drivers'], key=lambda d: -abs(d['contribution']))
    parts = [f"{d['name']} {d['contribution']:+.2f}% [{i + 1}]" for i, d in enumerate(decomp['drivers'])]
    lead = top[0]
    big_resid = abs(decomp['unexplained']) > abs(decomp['goldMove']) / 2
    return (f"Gold {move_words(decomp['goldMove'])} on {decomp['date']}. Model attribution: " + ', '.join(parts) +
            f". Largest driver: {lead['name']}. " + ('Most of the move is unexplained by rates, USD and VIX, so flows or news likely dominated; see headlines.' if big_resid else ''))


def build(generate=None, now=None, out_dir=None):
    now = now or datetime.now(timezone.utc)
    try:
        decomp = json.loads((CACHE_DIR / 'gold-drivers.json').read_text())['payload']['decomposition']
    except (OSError, ValueError, KeyError):
        from gold_drivers import fetch
        decomp = fetch()['decomposition']
    day = decomp.get('date') or now.date().isoformat()
    path = (out_dir or WHY_GOLD_DIR) / f'{day}.json'
    if path.exists():
        try:
            cached = json.loads(path.read_text())
            if 'check' not in cached:
                from claim_check import check_text
                cached['check'] = check_text(cached.get('text', ''), dict(movePct=decomp.get('goldMove'), decomposition=decomp, inputs=cached.get('citations', [])),
                                             'the gold driver model, releases or headlines', cites=[c['n'] for c in cached.get('citations', [])])
            return cached
        except ValueError:
            pass
    try:
        items = json.loads((CACHE_DIR / 'news.json').read_text())['payload']['items']
    except (OSError, ValueError, KeyError):
        items = []
    # headlines from the explained day (and the evening before), not today's news
    lo = (datetime.fromisoformat(day) - timedelta(hours=WHY_GOLD_NEWS_H - 24)).isoformat()[:10]
    news = [n for n in items if set(n.get('assets', [])) & {'XAU', 'USD'} and lo <= str(n.get('published') or '')[:10] <= day][:8]
    from ff_archive import all_events
    releases = [e for e in all_events() if e['date'][:10] == day and e.get('actual') and e.get('impact') in ('High', 'Medium')][:8]
    cites = inputs(decomp, news, releases, day)
    lag = (now.date() - datetime.fromisoformat(day).date()).days
    out = dict(date=day, lagDays=lag, builtAt=now.isoformat(timespec='seconds'), citations=cites, text=rule_text(decomp, cites), mode='rules',
               note='Explanation uses only the numbered inputs. The explained day is the latest with every driver published '
                    '(the broad USD index lags about a week). Headlines are those tagged gold/USD in the news cache for that day.')
    try:
        from gemini import generate_text
        text = (generate or generate_text)(
            'Explain in at most 5 sentences why gold moved, for an FX/gold trader. Use ONLY the numbered inputs and cite them like [3]. '
            'If the inputs do not explain the move, say so. No advice. Describe moves with "rose" or "fell" and an unsigned percentage '
            f'(start with: "Gold {move_words(decomp.get("goldMove"))} on {day}").\n' + json.dumps(dict(movePct=decomp.get('goldMove'), date=day, inputs=cites)), 400)
        if text:
            out.update(text=clean_signs(text.strip()), mode='ai')
    except ValueError as error:
        out['note'] += f' AI failed ({error}); rule-based text shown.'
    from claim_check import check_text
    out['check'] = check_text(out['text'], dict(movePct=decomp.get('goldMove'), decomposition=decomp, inputs=cites),
                              'the gold driver model, releases or headlines', cites=[c['n'] for c in cites])
    atomic_json(path, out)
    return out


if __name__ == '__main__':
    try:
        print(json.dumps(build(), allow_nan=False))
    except Exception as error:
        print(json.dumps({'error': str(error) if isinstance(error, ValueError) else 'Explanation unavailable.'}))

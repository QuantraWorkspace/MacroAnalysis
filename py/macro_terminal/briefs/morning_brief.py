"""Morning brief: once-per-day summary of regime, bias, calendar, surprises and headlines.

stdin: JSON context from the renderer (USD score/stance, regime, gold bias, top FX pairs).
Uses Gemini when a key is configured; otherwise (or on failure) a rule-based brief. Cached per
local date in .local/brief/<date>.json; '--refresh' rebuilds.
"""
from datetime import date, datetime, timezone
import json
import sys

from config import BRIEF_DIR
from research_stream import emit as _stream_emit, emit_block as _stream_emit_block


def _load_cache(key):
    from feed_cache import load
    c = load(key)
    return c['payload'] if c else None


def gather(context):
    from economic_calendar import CACHE, read_json
    cal = read_json(CACHE / 'calendar.json') or {}
    now = datetime.now(timezone.utc).isoformat()
    upcoming = [e for e in cal.get('events', []) if e.get('impact') == 'High' and (e.get('date') or '') >= now][:5]
    try:
        from surprise_index import build, SURPRISE_STORE
        surprises = build(json.loads(SURPRISE_STORE.read_text()))
    except (OSError, ValueError):
        surprises = None
    news = _load_cache('news') or {}
    return dict(context=context or {}, upcoming=[dict(title=e['title'], date=e['date'], consensus=e.get('consensus')) for e in upcoming],
                surprises={k: v['30d'] for k, v in (surprises or {}).get('currencies', {}).items()},
                headlines=[dict(title=i['title'], impact=i['impact'], assets=i['assets']) for i in news.get('items', []) if i['impact'] == 'high'][:6])


def rule_brief(facts):
    c = facts['context']
    lines = []
    if c.get('usdScore') is not None:
        lines.append(f"USD macro score {c['usdScore']:+.1f}/100 ({c.get('usdStance', 'n/a')}); regime {c.get('regime', 'n/a')}.")
    if c.get('goldBias'):
        lines.append(f"Gold bias (v2, live): {c['goldBias']}.")
    if c.get('pairs'):
        lines.append('Widest FX macro gaps: ' + ', '.join(f"{p['pair']} {p['score']:+.1f}" for p in c['pairs'][:3]) + '.')
    for ccy, s in facts['surprises'].items():
        if s.get('index') is not None:
            lines.append(f"{ccy} 30-day surprise index {s['index']:+.1f} from {s['n']} releases ({'beats' if s['index'] > 0 else 'misses' if s['index'] < 0 else 'in line'}).")
    if facts['upcoming']:
        lines.append('Next high-impact: ' + '; '.join(f"{e['title']} ({e['date'][:16].replace('T', ' ')} UTC, f/c {e.get('consensus') or 'n/a'})" for e in facts['upcoming'][:3]) + '.')
    if facts['headlines']:
        lines.append('High-impact headlines: ' + '; '.join(h['title'] for h in facts['headlines'][:3]) + '.')
    return lines or ['Not enough data yet for a brief. Refresh macro data, calendar and news.']


def build(context, today=None, generate=None, force=False, cache_dir=None):
    today = today or date.today().isoformat()
    cache = (cache_dir or BRIEF_DIR) / f'{today}.json'
    if cache.exists() and not force:
        try:
            cached = json.loads(cache.read_text())
            if 'check' not in cached:
                from claim_check import check_text
                cached['check'] = check_text(cached.get('text') or '\n'.join(cached.get('lines', [])), cached.get('facts', {}), "the app's macro, calendar, surprise and news data")
            _stream_emit('save', f"Loaded cached morning brief for {today}", level='ok', tag='CACHE')
            return cached
        except ValueError:
            pass
    _stream_emit('indicators', f'Gathering live macro context, calendar, surprises & high-impact headlines for {today}', tag='GATHER')
    facts = gather(context)
    rules = rule_brief(facts)
    _stream_emit(
        'crawl',
        f"Assembled brief inputs: {len(facts['upcoming'])} upcoming high-impact event(s), {len(facts['headlines'])} high-impact headline(s)",
        level='ok',
        tag='FACTS',
    )
    _stream_emit_block('crawl', 'Morning Brief Grounding Facts', json.dumps(facts, indent=2, ensure_ascii=False), tag='DATA', lang='json', collapsed=True)
    ctx_bits = []
    c = facts.get('context') or {}
    if c.get('usdScore') is not None:
        ctx_bits.append(f"USD {c['usdScore']:+.1f} ({c.get('usdStance', 'n/a')})")
    if c.get('regime'):
        ctx_bits.append(f"Regime: {c['regime']}")
    if c.get('goldBias'):
        ctx_bits.append(f"Gold: {c['goldBias']}")
    _stream_emit('nowcast', 'Prepared macro regime & FX/Gold bias context', level='ok', tag='MACRO', detail=' · '.join(ctx_bits) if ctx_bits else 'Baseline rules ready')

    brief = dict(date=today, builtAt=datetime.now(timezone.utc).isoformat(timespec='seconds'), facts=facts, lines=rules, mode='rules',
                 disclaimer='Model output for information only; not investment advice.')
    try:
        from gemini import generate_text
        gen = generate or generate_text
        _stream_emit('prompt', 'Generating AI morning brief from verified facts', tag='AI')
        text = gen('Write a concise morning brief (max 8 bullet points) for a macro FX and gold trader using ONLY these facts. '
                   'Do not invent numbers. Say what matters today and the main risks.\n' + json.dumps(facts), 700)
        if text:
            brief.update(mode='ai', text=text)
        else:
            brief['note'] = 'Rule-based brief: add GEMINI_API_KEY to .env for an AI summary.'
            _stream_emit('prompt', 'No API key configured — using deterministic rule-based brief', level='warn', tag='RULES')
    except ValueError as e:
        brief['note'] = f'Rule-based brief: AI summary failed ({e}).'
        _stream_emit('prompt', f'AI summary unavailable ({e}) — falling back to rule-based brief', level='warn', tag='FALLBACK')
    from claim_check import check_text
    brief['check'] = check_text(brief.get('text') or '\n'.join(rules), facts, "the app's macro, calendar, surprise and news data")
    checked_n = len((brief['check'] or {}).get('claims') or [])
    _stream_emit('verify', f"Verified {brief['mode'].upper()} morning brief ({checked_n} factual claim check(s))", level='ok', tag='VERIFY')
    from live_data import atomic_json
    cache.parent.mkdir(parents=True, exist_ok=True)
    atomic_json(cache, brief)
    _stream_emit('save', f"Saved morning brief for {today} ({brief['mode'].upper()})", level='ok', tag='SAVE')
    return brief


if __name__ == '__main__':
    try:
        raw = sys.stdin.read() if not sys.stdin.isatty() else ''
        ctx_in = json.loads(raw) if raw.strip() else {}
        if isinstance(ctx_in, dict):
            ctx_in.pop('_streamId', None)
        print(json.dumps(build(ctx_in, force='--refresh' in sys.argv), allow_nan=False))
    except Exception as error:
        print(json.dumps({'error': str(error) if isinstance(error, ValueError) else 'Morning brief unavailable.'}))

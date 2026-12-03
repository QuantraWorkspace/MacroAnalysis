"""Risk calendar heatmap: currency x day for the current ForexFactory week, scored by event impact,
with central bank rate decisions (from the FF schedule and the parsed official meeting calendars) overlaid."""
from datetime import date, datetime, timedelta
import json
import re
import sys
from zoneinfo import ZoneInfo

from config import CACHE_DIR, CB_DECISION_TITLES, FF_ARCHIVE_DIR, HEATMAP_CURRENCIES, HEATMAP_IMPACT_SCORE

ET = ZoneInfo('America/New_York')
CB_RE = re.compile(CB_DECISION_TITLES, re.I)


def build(week_file, banks=None):
    week = date.fromisoformat(week_file['week'])
    days = [(week + timedelta(days=i)).isoformat() for i in range(7)]
    grid = {c: {d: dict(score=0, count=0, events=[], cb=None) for d in days} for c in HEATMAP_CURRENCIES}
    for e in week_file.get('events', {}).values():
        c = e.get('currency')
        d = datetime.fromisoformat(e['date']).astimezone(ET).date().isoformat()
        if c not in grid or d not in grid[c]:
            continue
        cell = grid[c][d]
        s = HEATMAP_IMPACT_SCORE.get(e.get('impact'), 0)
        if not s:
            continue
        cell['score'] = max(cell['score'], s)
        cell['count'] += 1
        cell['events'].append(dict(title=e['title'], impact=e['impact'], time=e['date'], actual=e.get('actual') or None, consensus=e.get('consensus') or None))
        if CB_RE.search(e['title']) and e.get('impact') == 'High':
            cell['cb'] = e['title']
    for b in banks or []:
        nm = b.get('nextMeeting')
        c = b.get('currency')
        if nm in days and c in grid and not grid[c][nm]['cb']:
            grid[c][nm]['cb'] = f"{b['bank']} decision (official calendar)"
            grid[c][nm]['score'] = max(grid[c][nm]['score'], HEATMAP_IMPACT_SCORE['High'])
    for c in grid:
        for d in grid[c]:
            grid[c][d]['events'].sort(key=lambda x: x['time'])
    return dict(week=week_file['week'], days=days, currencies=list(HEATMAP_CURRENCIES), grid=grid,
                updatedAt=week_file.get('updatedAt'), note='Cell = highest impact that day (High 3, Medium 2, Low 1); CB = rate decision. Days in New York time.')


def main():
    files = sorted(FF_ARCHIVE_DIR.glob('*.json'))
    today = date.today()
    sunday = (today - timedelta(days=(today.weekday() + 1) % 7)).isoformat()
    path = FF_ARCHIVE_DIR / f'{sunday}.json'
    if not path.exists():
        if not files:
            raise ValueError('No ForexFactory week archived yet; refresh the calendar first.')
        path = files[-1]
    banks = []
    try:
        banks = json.loads((CACHE_DIR / 'fx-scorecards.json').read_text())['payload']['banks']
    except (OSError, ValueError, KeyError):
        pass
    return build(json.loads(path.read_text()), banks)


if __name__ == '__main__':
    try:
        if '--refresh' in sys.argv:
            from ff_archive import refresh
            refresh()
        print(json.dumps(main(), allow_nan=False))
    except Exception as error:
        print(json.dumps({'error': str(error) if isinstance(error, ValueError) else 'Risk calendar unavailable.'}))

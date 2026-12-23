"""Calendar helpers shared by economic_calendar, ff_archive, event_reaction and surprise_index.

Leaf module (no imports of those scripts), so the calendar refresh can call the archive and surprise index without an
import cycle. economic_calendar re-exports every name here.
"""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from zoneinfo import ZoneInfo

from config import CALENDAR_CURRENCIES, FF_SOURCE_URL as SOURCE_URL

ET = ZoneInfo('America/New_York')


def event_id(title, when, currency='USD'):
    """USD IDs stay title|time so saved research keeps matching. Other currencies include the code."""
    key = f'{title}|{when}' if currency == 'USD' else f'{currency}|{title}|{when}'
    return sha256(key.encode()).hexdigest()[:24]


def read_json(path, default=None):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def normalize(rows):
    if not isinstance(rows, list):
        raise ValueError('The calendar provider returned an unexpected response.')
    events = {}
    dates = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            date = datetime.fromisoformat(row['date'])
            if date.tzinfo is None:
                continue
            dates.append(date.astimezone(ET))
            title = str(row['title']).strip()[:200]
        except (ValueError, KeyError, TypeError):
            continue
        currency = row.get('country')
        if currency not in CALENDAR_CURRENCIES or not title:
            continue
        when = date.astimezone(timezone.utc).isoformat()
        eid = event_id(title, when, currency)
        # The weekly export can represent all-day or tentative events at midnight.
        time_known = (date.hour, date.minute) != (0, 0)
        events[eid] = dict(id=eid, title=title, currency=currency, date=when,
            dateET=date.astimezone(ET).date().isoformat(), timeKnown=time_known,
            impact=row.get('impact') if row.get('impact') in ('High', 'Medium', 'Low', 'Holiday') else 'Unrated',
            consensus=str(row['forecast'] if row.get('forecast') is not None else '')[:100],
            previous=str(row['previous'] if row.get('previous') is not None else '')[:100],
            actual=str(row['actual'] if row.get('actual') is not None else '')[:100],
            sourceUrl=SOURCE_URL)
    if not dates:
        raise ValueError('The calendar provider did not supply any valid dates.')
    first = min(dates).date()
    start = first - timedelta(days=(first.weekday() + 1) % 7)
    return dict(events=sorted(events.values(), key=lambda e: (e['date'], e['title'])),
                coverageStart=start.isoformat(), coverageEnd=(start + timedelta(days=6)).isoformat(),
                currencies=list(CALENDAR_CURRENCIES))

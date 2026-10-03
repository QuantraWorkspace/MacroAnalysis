"""Immutable pre-release forecasts and first-recorded outcomes; no model-claimed actuals."""
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
import fcntl
import json
import math
import re

ROOT = Path(__file__).resolve().parents[1]
LEDGER = ROOT / '.local' / 'calendar' / 'accuracy.json'


def numeric(value):
    match = re.fullmatch(r'\s*(\$)?\s*([+-]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+))\s*([KMBT%]?)\s*', str(value), re.I)
    if not match:
        return None
    currency, number, suffix = match.groups()
    suffix = suffix.upper()
    if currency and suffix == '%':
        return None
    scale = {'K': 1e3, 'M': 1e6, 'B': 1e9, 'T': 1e12}.get(suffix, 1)
    number = float(number.replace(',', '')) * scale
    if not math.isfinite(number):
        return None
    return number, 'USD' if currency else '%' if suffix == '%' else 'number', scale, ('$' if currency else '') + suffix


@contextmanager
def ledger():
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with LEDGER.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = json.loads(LEDGER.read_text()) if LEDGER.exists() else {'version': 1, 'events': {}}
        yield data
        temp = LEDGER.with_suffix('.tmp')
        temp.write_text(json.dumps(data, allow_nan=False))
        temp.replace(LEDGER)


def freeze(event, report, completed_at):
    """First eligible prediction wins; later research cannot rewrite its benchmark."""
    if not event.get('timeKnown') or event.get('actual') or report.get('isPostRelease') or not numeric(report.get('predictedValue')):
        return False
    completed = datetime.fromisoformat(completed_at)
    deadline = datetime.fromisoformat(event['date'])
    if completed.tzinfo is None or deadline.tzinfo is None or completed >= deadline:
        return False
    with ledger() as data:
        if event['id'] in data['events']:
            return False
        data['events'][event['id']] = {
            'eventId': event['id'], 'title': event['title'], 'scheduledAt': event['date'],
            'predictedAt': completed_at, 'prediction': report['predictedValue'],
            'consensus': event.get('consensus', ''), 'model': report.get('model', ''),
            'dataFingerprint': report.get('dataFingerprint'), 'groundingStatus': report.get('groundingStatus', 'unverified'), 'actual': None,
        }
    return True


def record_actual(event_id, value, source_url, now=None, source_kind='user recorded'):
    if not isinstance(event_id, str) or not re.fullmatch(r'[a-f0-9]{24}', event_id):
        raise ValueError('Invalid event ID.')
    if not isinstance(value, str) or len(value) > 100 or not isinstance(source_url, str) or len(source_url) > 2000:
        raise ValueError('Invalid actual or source URL.')
    now = now or datetime.now(timezone.utc)
    parsed = urlparse(source_url)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError('Provide an HTTPS source URL for the released value.')
    actual = numeric(value)
    if not actual:
        raise ValueError('Enter one numeric actual with its unit, such as 150K or 0.3%.')
    with ledger() as data:
        row = data['events'].get(event_id)
        if not row:
            raise ValueError('No frozen pre-release prediction exists for this event.')
        if now < datetime.fromisoformat(row['scheduledAt']):
            raise ValueError('Actuals can only be recorded after the scheduled release.')
        if row.get('actual') is not None:
            raise ValueError('The first-recorded actual is already frozen.')
        if actual[1] != numeric(row['prediction'])[1]:
            raise ValueError('Actual and prediction units must match.')
        row.update(actual=str(value).strip(), actualSource=source_url,
                   actualRecordedAt=now.isoformat(), actualSourceKind=source_kind)


def report():
    # Reads do not create ledger files.
    if not LEDGER.exists():
        return {'events': [], 'groups': [], 'scored': 0, 'pending': 0}
    with ledger() as data:
        rows = [dict(row) for row in data['events'].values()]
    groups = {}
    for row in rows:
        predicted = numeric(row['prediction'])
        actual = numeric(row.get('actual'))
        row['error'] = row['absoluteError'] = row['consensusError'] = None
        row['errorUnit'] = predicted[3]
        if not actual or actual[1] != predicted[1]:
            continue
        error = (predicted[0] - actual[0]) / predicted[2]
        row.update(error=error, absoluteError=abs(error))
        consensus = numeric(row.get('consensus'))
        if consensus and consensus[1] == predicted[1]:
            row['consensusError'] = abs(consensus[0] - actual[0]) / predicted[2]
        key = (row['title'], predicted[1], predicted[2])
        group = groups.setdefault(key, {'title': row['title'], 'unit': predicted[3], 'errors': [], 'paired': []})
        group['errors'].append(error)
        if row['consensusError'] is not None:
            group['paired'].append((abs(error), row['consensusError']))
    summaries = []
    for group in groups.values():
        errors, paired = group.pop('errors'), group.pop('paired')
        summaries.append({**group, 'count': len(errors), 'mae': sum(map(abs, errors)) / len(errors),
                          'bias': sum(errors) / len(errors), 'consensusCount': len(paired),
                          'pairedModelMae': sum(p[0] for p in paired) / len(paired) if paired else None,
                          'consensusMae': sum(p[1] for p in paired) / len(paired) if paired else None})
    scored = sum(row['error'] is not None for row in rows)
    return {'events': sorted(rows, key=lambda r: r['scheduledAt'], reverse=True),
            'groups': sorted(summaries, key=lambda g: (g['title'], g['unit'])),
            'scored': scored, 'pending': len(rows) - scored}

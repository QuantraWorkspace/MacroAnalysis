"""Immutable pre-release forecasts and first-recorded outcomes; no model-claimed actuals."""
from contextlib import contextmanager
from datetime import datetime, timezone
from urllib.parse import urlparse
import json
import math
import re

from config import CALENDAR_DIR
from file_lock import lock_exclusive
LEDGER = CALENDAR_DIR / 'accuracy.json'

# Direction hit rates are not shown as evidence of skill until this many independent calls have been graded.
MIN_INDEPENDENT = 30
# Estimates made while the prompt still contained the consensus (prompt version 1) are not comparable with blind ones.
COHORTS = [('blind-grounded', 'Blind, source-grounded'), ('blind-inputs', 'Blind, with fetched indicators'),
           ('blind-unverified', 'Blind, no inputs'), ('legacy', 'Earlier (consensus was in the prompt)')]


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
        lock_exclusive(lock)
        data = json.loads(LEDGER.read_text()) if LEDGER.exists() else {'version': 1, 'events': {}}
        yield data
        temp = LEDGER.with_suffix('.tmp')
        temp.write_text(json.dumps(data, allow_nan=False))
        temp.replace(LEDGER)


def _is_bundle_sibling(row):
    if row.get('goldBasis') == 'bundle-sibling':
        return True
    primary = row.get('bundlePrimaryEventId')
    return bool(primary and primary != row.get('eventId'))


def freeze(event, report, completed_at):
    """First eligible prediction wins; later research cannot rewrite its benchmark."""
    if (
        not event.get('timeKnown')
        or event.get('actual')
        or report.get('isPostRelease')
        or report.get('abstained')
        or not numeric(report.get('predictedValue'))
    ):
        return False
    completed = datetime.fromisoformat(completed_at)
    deadline = datetime.fromisoformat(event['date'])
    if completed.tzinfo is None or deadline.tzinfo is None or completed >= deadline:
        return False
    hours_before = round((deadline - completed).total_seconds() / 3600.0, 2)
    with ledger() as data:
        if event['id'] in data['events']:
            return False
        row = {
            'eventId': event['id'], 'title': event['title'], 'scheduledAt': event['date'],
            'predictedAt': completed_at, 'hoursBeforeRelease': hours_before,
            'prediction': report['predictedValue'],
            'consensus': event.get('consensus', ''), 'previous': event.get('previous', ''), 'model': report.get('model', ''),
            'promptVersion': report.get('promptVersion', 1), 'searchUsed': report.get('searchUsed'),
            'crawlUsed': bool(report.get('crawlUsed')),
            'dataFingerprint': report.get('dataFingerprint'), 'groundingStatus': report.get('groundingStatus', 'unverified'), 'actual': None,
            'inputs': list(report.get('leadingInputs') or []),
            'goldDirection': report.get('goldDirection'), 'goldBasis': report.get('goldBasis'),
            'goldIfAbove': report.get('goldIfAbove'), 'goldIfBelow': report.get('goldIfBelow'),
        }
        if report.get('bundlePrimaryEventId'):
            row['bundlePrimaryEventId'] = report['bundlePrimaryEventId']
        data['events'][event['id']] = row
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


def cohort_of(row):
    if row.get('promptVersion', 1) < 2:
        return 'legacy'
    if row.get('groundingStatus') == 'grounded':
        return 'blind-grounded'
    return 'blind-inputs' if row.get('inputs') else 'blind-unverified'


def gold_hit(direction, gold_move):
    """True / False for a Bullish or Bearish gold call with a non-zero recorded move; None when it cannot be graded."""
    if not str(direction or '').startswith(('Bullish', 'Bearish')) or not gold_move or not gold_move.get('pct'):
        return None
    return (gold_move['pct'] > 0) == str(direction).startswith('Bullish')


def wilson(hits, n, z=1.96):
    """95% Wilson score interval for a proportion; None when there is nothing to measure."""
    if n == 0:
        return None
    p = hits / n
    denominator = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denominator
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    return max(0.0, center - half), min(1.0, center + half)


def summarize(cohort_id, label, rows):
    """Does the estimate add anything beyond consensus and persistence? Counts only; no skill claim below MIN_INDEPENDENT."""
    stats = dict(
        scored=0, pending=0, echo=0, independent=0, actualEqualsConsensus=0,
        directionN=0, directionHits=0, closer=0, further=0, tie=0,
        closerThanPrevious=0, furtherFromPrevious=0, tiePrevious=0,
        goldN=0, goldHits=0, goldPending=0,
        gold15mN=0, gold15mHits=0, gold15mPending=0,
    )
    for row in rows:
        if not _is_bundle_sibling(row):
            graded_60 = gold_hit(row.get('goldDirection'), row.get('goldMove'))
            if graded_60 is not None:
                stats['goldN'] += 1
                stats['goldHits'] += graded_60
            elif row.get('goldDirection') and 'goldMove' not in row:
                stats['goldPending'] += 1

            graded_15 = gold_hit(row.get('goldDirection'), row.get('goldMove15m'))
            if graded_15 is not None:
                stats['gold15mN'] += 1
                stats['gold15mHits'] += graded_15
            elif row.get('goldDirection') and 'goldMove15m' not in row:
                stats['gold15mPending'] += 1

        if row['error'] is None:
            stats['pending'] += 1
            continue
        stats['scored'] += 1
        predicted, actual = numeric(row['prediction']), numeric(row['actual'])
        p, a = predicted[0], actual[0]
        model_error = abs(p - a)
        prev_num = numeric(row.get('previous'))
        if prev_num and prev_num[1] == predicted[1]:
            prev_error = abs(prev_num[0] - a)
            if math.isclose(model_error, prev_error, rel_tol=1e-9, abs_tol=1e-12):
                stats['tiePrevious'] += 1
            elif model_error < prev_error:
                stats['closerThanPrevious'] += 1
            else:
                stats['furtherFromPrevious'] += 1

        consensus = numeric(row.get('consensus'))
        if not consensus or consensus[1] != predicted[1]:
            continue
        c = consensus[0]
        if math.isclose(p, c, rel_tol=1e-9, abs_tol=1e-12):
            stats['echo'] += 1
        else:
            stats['independent'] += 1
            if math.isclose(a, c, rel_tol=1e-9, abs_tol=1e-12):
                stats['actualEqualsConsensus'] += 1
            else:
                stats['directionN'] += 1
                stats['directionHits'] += (p > c) == (a > c)
        consensus_error = abs(c - a)
        if math.isclose(model_error, consensus_error, rel_tol=1e-9, abs_tol=1e-12):
            stats['tie'] += 1
        elif model_error < consensus_error:
            stats['closer'] += 1
        else:
            stats['further'] += 1
    interval = wilson(stats['directionHits'], stats['directionN'])
    gold = wilson(stats['goldHits'], stats['goldN'])
    return dict(
        id=cohort_id, label=label, **stats,
        hitRate=stats['directionHits'] / stats['directionN'] if stats['directionN'] else None,
        hitLow=interval[0] if interval else None, hitHigh=interval[1] if interval else None,
        enough=stats['directionN'] >= MIN_INDEPENDENT,
        goldHitRate=stats['goldHits'] / stats['goldN'] if stats['goldN'] else None,
        goldLow=gold[0] if gold else None, goldHigh=gold[1] if gold else None,
        goldEnough=stats['goldN'] >= MIN_INDEPENDENT,
        gold15mHitRate=stats['gold15mHits'] / stats['gold15mN'] if stats['gold15mN'] else None,
    )


def _summarize_groups(groups_dict):
    summaries = []
    for group in groups_dict.values():
        errors = group.pop('errors')
        paired = group.pop('paired')
        paired_pers = group.pop('pairedPersistence')
        summaries.append({
            **group,
            'count': len(errors),
            'mae': sum(map(abs, errors)) / len(errors),
            'bias': sum(errors) / len(errors),
            'consensusCount': len(paired),
            'pairedModelMae': sum(p[0] for p in paired) / len(paired) if paired else None,
            'consensusMae': sum(p[1] for p in paired) / len(paired) if paired else None,
            'persistenceCount': len(paired_pers),
            'pairedModelPersistenceMae': sum(p[0] for p in paired_pers) / len(paired_pers) if paired_pers else None,
            'persistenceMae': sum(p[1] for p in paired_pers) / len(paired_pers) if paired_pers else None,
        })
    return sorted(summaries, key=lambda g: (g['title'], g['unit']))


def _latest_research_for_row(row):
    event_id = str(row.get('eventId') or '')
    if not re.fullmatch(r'[a-f0-9]{24}', event_id):
        return
    path = LEDGER.parent / 'research' / f'{event_id}.json'
    if not path.exists():
        return
    try:
        saved = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return
    if not isinstance(saved, dict) or saved.get('isPostRelease'):
        return
    pred = str(saved.get('predictedValue') or '').strip()
    if pred and pred != str(row.get('prediction') or '').strip():
        row['latestResearchPrediction'] = pred
        if saved.get('generatedAt'):
            row['latestResearchAt'] = saved['generatedAt']


def report():
    # Reads do not create ledger files.
    if not LEDGER.exists():
        return {
            'events': [], 'groups': [], 'legacyGroups': [],
            'scored': 0, 'blindScored': 0, 'legacyScored': 0, 'pending': 0,
            'minIndependent': MIN_INDEPENDENT,
            'cohorts': [summarize(cohort_id, label, []) for cohort_id, label in COHORTS],
        }
    with ledger() as data:
        rows = [dict(row) for row in data['events'].values()]
    groups = {}
    legacy_groups = {}
    for row in rows:
        predicted = numeric(row['prediction'])
        actual = numeric(row.get('actual'))
        row['error'] = row['absoluteError'] = row['consensusError'] = row['persistenceError'] = None
        row['errorUnit'] = predicted[3]
        row['promptVersion'] = row.get('promptVersion', 1)
        row['cohort'] = cohort_of(row)
        if row.get('hoursBeforeRelease') is None and row.get('scheduledAt') and row.get('predictedAt'):
            try:
                sched_dt = datetime.fromisoformat(row['scheduledAt'])
                pred_dt = datetime.fromisoformat(row['predictedAt'])
                row['hoursBeforeRelease'] = round((sched_dt - pred_dt).total_seconds() / 3600.0, 2)
            except (TypeError, ValueError):
                pass
        _latest_research_for_row(row)
        if not actual or actual[1] != predicted[1]:
            continue
        error = (predicted[0] - actual[0]) / predicted[2]
        row.update(error=error, absoluteError=abs(error))
        consensus = numeric(row.get('consensus'))
        if consensus and consensus[1] == predicted[1]:
            row['consensusError'] = abs(consensus[0] - actual[0]) / predicted[2]
        previous = numeric(row.get('previous'))
        if previous and previous[1] == predicted[1]:
            row['persistenceError'] = abs(previous[0] - actual[0]) / predicted[2]
        key = (row['title'], predicted[1], predicted[2])
        target_groups = legacy_groups if row['cohort'] == 'legacy' else groups
        group = target_groups.setdefault(
            key,
            {'title': row['title'], 'unit': predicted[3], 'errors': [], 'paired': [], 'pairedPersistence': []},
        )
        group['errors'].append(error)
        if row['consensusError'] is not None:
            group['paired'].append((abs(error), row['consensusError']))
        if row['persistenceError'] is not None:
            group['pairedPersistence'].append((abs(error), row['persistenceError']))
    scored = sum(row['error'] is not None for row in rows)
    blind_scored = sum(row['error'] is not None and row['cohort'] != 'legacy' for row in rows)
    legacy_scored = sum(row['error'] is not None and row['cohort'] == 'legacy' for row in rows)
    return {
        'events': sorted(rows, key=lambda r: r['scheduledAt'], reverse=True),
        'groups': _summarize_groups(groups),
        'legacyGroups': _summarize_groups(legacy_groups),
        'scored': scored,
        'blindScored': blind_scored,
        'legacyScored': legacy_scored,
        'pending': len(rows) - scored,
        'minIndependent': MIN_INDEPENDENT,
        'cohorts': [summarize(cohort_id, label, [r for r in rows if r['cohort'] == cohort_id]) for cohort_id, label in COHORTS],
    }

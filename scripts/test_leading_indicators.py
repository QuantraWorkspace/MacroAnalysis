"""Leading indicators per release: mapping, presentation, cut-off, caching and failure handling. No network."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch

import leading_indicators as li

NOW = datetime(2026, 10, 1, 12, tzinfo=timezone.utc)


def monthly(start_year, values):
    return [(f'{start_year + (i // 12)}-{i % 12 + 1:02d}-01', v) for i, v in enumerate(values)]


class LeadingIndicatorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = patch.object(li, 'CACHE', Path(tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_releases_map_to_their_own_indicators(self):
        self.assertEqual(li.kind_of('Unemployment Claims')[0], 'claims')
        self.assertEqual(li.kind_of('Non-Farm Employment Change')[0], 'payrolls')
        self.assertEqual(li.kind_of('Unemployment Rate')[0], 'payrolls')
        self.assertEqual(li.kind_of('Core CPI m/m')[0], 'cpi')
        self.assertEqual(li.kind_of('Core PCE Price Index m/m')[0], 'pce')
        self.assertEqual(li.kind_of('Advance GDP q/q')[0], 'gdp')
        self.assertEqual(li.kind_of('ISM Services PMI'), (None, []))
        self.assertTrue(all(series_id in li.SERIES for _, _, ids in li.KINDS for series_id in ids))

    def test_readings_show_the_change_and_stop_at_the_release_date(self):
        rows = monthly(2026, [100, 101, 102, 103, 104, 105, 106, 107, 108, 109])   # Jan to Oct 2026
        shown = li.readings(rows, 'pct', False, '2026-09-15')
        self.assertEqual(shown[-1][0], '2026-09-01')   # October is after the cut-off
        self.assertEqual(len(shown), li.SHOWN)
        self.assertAlmostEqual(shown[-1][2], (108 / 107 - 1) * 100, places=3)
        self.assertEqual(li.readings(rows, 'diff', False, '2026-12-31')[-1][2], 1)

    def test_daily_series_are_averaged_by_month(self):
        rows = [('2026-08-03', 70.0), ('2026-08-20', 72.0), ('2026-09-01', 75.0), ('2026-09-02', 77.0)]
        self.assertEqual(li.readings(rows, 'diff', True, '2026-09-30'), [['2026-09-01', 76.0, 5.0]])

    def test_one_failed_series_does_not_stop_the_others(self):
        def fetch(series_id, today):
            if series_id == 'ICSA':
                raise ValueError('FRED ICSA: HTTP 500')
            return monthly(2025, list(range(20)))
        result = li.for_event({'title': 'Unemployment Claims', 'date': '2026-10-01T12:30:00+00:00'}, NOW, fetch)
        status = {s['id']: s['available'] for s in result['series']}
        self.assertEqual(status, {'ICSA': False, 'IC4WSA': True, 'CCSA': True})
        self.assertEqual(result['used'], ['IC4WSA', 'CCSA'])

    def test_cache_is_reused_then_refreshed_and_kept_when_the_source_fails(self):
        calls = []
        def fetch(series_id, today):
            calls.append(series_id)
            return monthly(2025, list(range(20)))
        li.cached_rows('UNRATE', NOW, fetch)
        li.cached_rows('UNRATE', NOW + timedelta(hours=1), fetch)
        self.assertEqual(len(calls), 1)
        def down(series_id, today):
            raise ValueError('offline')
        rows, fetched, stale = li.cached_rows('UNRATE', NOW + timedelta(hours=7), down)
        self.assertTrue(stale)
        self.assertEqual(fetched, NOW.isoformat(timespec='seconds'))
        saved = json.loads((li.CACHE / 'UNRATE.json').read_text())
        self.assertEqual(saved['seriesId'], 'UNRATE')

    def test_unmapped_release_says_so(self):
        result = li.for_event({'title': 'ISM Services PMI', 'date': '2026-10-03'}, NOW, lambda *a: self.fail('no fetch'))
        self.assertEqual((result['kind'], result['series']), (None, []))


if __name__ == '__main__':
    unittest.main()

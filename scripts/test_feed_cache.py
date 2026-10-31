from datetime import datetime, timezone
import tempfile
import unittest
from pathlib import Path
from feed_cache import with_cache, load
from economic_calendar import append_history


class FeedCacheTests(unittest.TestCase):
    def test_live_result_is_cached_then_served_offline(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = datetime(2026, 10, 31, 4, 0, tzinfo=timezone.utc)
            payload, offline = with_cache('gold-1h', lambda: {'candles': [1, 2, 3]}, tmp, now)
            self.assertIsNone(offline)
            self.assertEqual(load('gold-1h', tmp)['savedAt'], '2026-10-31T04:00:00+00:00')

            def fail():
                raise ValueError('Free gold feed unavailable or timed out.')
            payload, offline = with_cache('gold-1h', fail, tmp)
            self.assertEqual(payload, {'candles': [1, 2, 3]})
            self.assertTrue(offline['offline'])
            self.assertEqual(offline['cachedAt'], '2026-10-31T04:00:00+00:00')
            self.assertIn('timed out', offline['offlineReason'])

    def test_no_cache_raises_explicit_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            def fail():
                raise OSError('network down')
            with self.assertRaisesRegex(ValueError, 'No cached data'):
                with_cache('calendar', fail, tmp)

    def test_corrupt_cache_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'x.json').write_text('{broken')
            self.assertIsNone(load('x', tmp))

    def test_calendar_history_keeps_released_high_usd_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'history.json'
            events = [
                dict(id='a', title='CPI m/m', currency='USD', impact='High', date='2026-10-14T12:30:00+00:00', dateET='2026-10-14', consensus='0.3%', previous='0.2%', actual='0.4%'),
                dict(id='b', title='CPI m/m', currency='USD', impact='High', dateET='2026-11-12', actual=''),
                dict(id='c', title='GDP', currency='EUR', impact='High', dateET='2026-10-30', actual='0.1%'),
            ]
            history = append_history(events, path)
            self.assertEqual(list(history), ['a'])
            self.assertEqual(append_history(events, path)['a']['actual'], '0.4%')


if __name__ == '__main__':
    unittest.main()

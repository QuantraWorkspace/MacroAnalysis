"""Post-release gold, dollar, and yield moves. No network."""
from datetime import datetime, timedelta, timezone
import unittest

import release_tape as tape


def candles(start, closes, minutes):
    t = datetime.fromisoformat(start)
    return [{'time': (t + timedelta(minutes=minutes * i)).isoformat(), 'close': close}
            for i, close in enumerate(closes)]


class ReleaseTapeTests(unittest.TestCase):
    def setUp(self):
        self.release = '2026-12-18T13:30:00+00:00'
        self.now = datetime(2026, 12, 18, 14, 40, tzinfo=timezone.utc)

    def test_gold_move_uses_the_close_before_release_and_the_window_end(self):
        gold = candles('2026-12-18T13:29:00+00:00', [2000, 2002, 1998, 1990, 1988], 1)
        move = tape.window_move(gold, self.release, timedelta(minutes=1), timedelta(minutes=1), self.now)
        self.assertEqual(move['from'], 2000)
        self.assertEqual(move['to'], 2002)
        self.assertAlmostEqual(move['pct'], 0.1)
        self.assertEqual(move['window'], '1m')

    def test_unfinished_window_and_missing_candles_stay_empty(self):
        gold = candles('2026-12-18T13:25:00+00:00', [2000, 1990], 5)
        early = datetime(2026, 12, 18, 13, 34, tzinfo=timezone.utc)
        self.assertIsNone(tape.window_move(gold, self.release, timedelta(minutes=5), timedelta(minutes=5), early))
        self.assertIsNone(tape.window_move([], self.release, timedelta(minutes=15), timedelta(minutes=5), self.now))

    def test_tape_covers_gold_dollar_and_yields_at_each_window(self):
        events = [{
            'id': 'a' * 24, 'title': 'CPI m/m', 'currency': 'USD', 'impact': 'High',
            'timeKnown': True, 'date': self.release, 'actual': '0.3%', 'consensus': '0.2%',
        }]
        gold_1m = candles('2026-12-18T13:29:00+00:00', [2000] + [1990] * 70, 1)
        bars_5m = candles('2026-12-18T13:25:00+00:00', [100, 101, 102, 103, 104, 105, 106, 107, 108, 109, 110, 111, 112, 113], 5)
        result = tape.build(events, gold_1m, bars_5m, bars_5m, bars_5m, self.now)
        row = result['events']['a' * 24]
        self.assertEqual(set(row['gold']), {'1m', '5m', '15m', '60m'})
        self.assertIsNotNone(row['gold']['15m'])
        self.assertIsNotNone(row['usd']['60m'])
        self.assertIsNotNone(row['yield']['5m'])
        self.assertIn('indicative', result['note'].lower())

    def test_future_and_untimed_events_are_omitted(self):
        events = [
            {'id': 'b' * 24, 'title': 'Future CPI', 'currency': 'USD', 'impact': 'High',
             'timeKnown': True, 'date': '2026-12-18T15:30:00+00:00', 'actual': ''},
            {'id': 'c' * 24, 'title': 'Tentative', 'currency': 'EUR', 'impact': 'High',
             'timeKnown': False, 'date': self.release, 'actual': '1.0'},
        ]
        result = tape.build(events, [], [], [], [], self.now)
        self.assertEqual(result['events'], {})


if __name__ == '__main__':
    unittest.main()

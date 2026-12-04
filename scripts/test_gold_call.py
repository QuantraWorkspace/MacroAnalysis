"""The conditional gold call per release type and the gold move it is graded against."""
from datetime import datetime, timedelta
import unittest

import accuracy
import gold_call as g


def candles(start, closes):
    t = datetime.fromisoformat(start)
    return [{'time': (t + timedelta(minutes=15 * i)).isoformat(), 'close': c} for i, c in enumerate(closes)]


class GoldCallTests(unittest.TestCase):
    def test_strong_prints_push_gold_down_except_where_higher_is_weaker(self):
        self.assertEqual(g.rule('CPI m/m'), {'ifAbove': g.BEAR, 'ifBelow': g.BULL})
        self.assertEqual(g.rule('Unemployment Rate'), {'ifAbove': g.BULL, 'ifBelow': g.BEAR})
        self.assertEqual(g.rule('Unemployment Claims')['ifAbove'], g.BULL)
        for title in ['Crude Oil Inventories', 'Natural Gas Storage', 'FOMC Statement', 'Fed Chair Powell Speaks', '']:
            self.assertIsNone(g.rule(title), title)

    def test_lean_needs_a_comparable_estimate_and_consensus(self):
        self.assertEqual(g.call('Core CPI m/m', '0.4%', '0.3%')['direction'], g.BEAR)
        self.assertEqual(g.call('Core CPI m/m', '0.2%', '0.3%')['lean'], 'below')
        self.assertEqual(g.call('Core CPI m/m', '0.3%', '0.3%')['direction'], g.FLAT)
        self.assertIsNone(g.call('Core CPI m/m', '0.3%', '')['direction'])
        self.assertIsNone(g.call('Non-Farm Employment Change', '150K', '0.3%')['direction'])   # units differ
        self.assertIsNone(g.call('Crude Oil Inventories', '-2.0M', '-1.0M'))

    def test_move_runs_from_the_release_close_to_sixty_minutes_later(self):
        bars = candles('2026-10-02T12:00:00+00:00', [10, 20, 30, 40, 50, 60, 70])   # 12:00 to 13:30
        m = g.move(bars, '2026-10-02T12:30:00+00:00')
        self.assertEqual((m['from'], m['to']), (20, 60))   # closes of the 12:15 and 13:15 candles
        self.assertEqual(m['pct'], 200.0)
        self.assertEqual(m['fromTime'], '2026-10-02T12:30:00+00:00')

    def test_market_gaps_and_short_history_are_not_graded(self):
        self.assertIsNone(g.move(candles('2026-10-02T12:00:00+00:00', [10, 20, 30]), '2026-10-02T12:30:00+00:00'))
        weekend = candles('2026-10-02T09:00:00+00:00', [10, 11]) + candles('2026-10-02T13:15:00+00:00', [12, 13])
        self.assertIsNone(g.move(weekend, '2026-10-02T12:30:00+00:00'))   # nothing near the release time

    def test_hit_only_for_directional_calls_with_a_move(self):
        self.assertTrue(accuracy.gold_hit(g.BULL, {'pct': 0.2}))
        self.assertFalse(accuracy.gold_hit(g.BEAR, {'pct': 0.2}))
        self.assertIsNone(accuracy.gold_hit(g.FLAT, {'pct': 0.2}))
        self.assertIsNone(accuracy.gold_hit(g.BULL, {'pct': 0}))
        self.assertIsNone(accuracy.gold_hit(g.BULL, None))


if __name__ == '__main__':
    unittest.main()

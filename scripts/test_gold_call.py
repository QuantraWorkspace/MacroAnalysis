"""The conditional gold call per release type, dead-zone calibration, composite bundles, and 15m/60m grading."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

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

    def test_tier1_restriction_and_non_tier1_exclusions(self):
        tier1 = [
            'Non-Farm Employment Change', 'Unemployment Rate', 'Average Hourly Earnings m/m',
            'Unemployment Claims', 'CPI m/m', 'Core CPI m/m', 'Core PCE Price Index m/m',
            'PPI m/m', 'Retail Sales m/m', 'Core Retail Sales m/m', 'ISM Manufacturing PMI',
            'ISM Services PMI', 'Advance GDP q/q', 'Federal Funds Rate',
        ]
        for title in tier1:
            self.assertTrue(g.is_tier1_mover(title), title)
            self.assertIsNotNone(g.rule(title), title)

        non_tier1 = [
            'Factory Orders m/m', 'Trade Balance', 'Crude Oil Inventories',
            'Advance GDP Price Index q/q', 'ISM Manufacturing Prices',
            'Prelim UoM Consumer Sentiment', 'FOMC Statement', 'Fed Chair Powell Speaks',
        ]
        for title in non_tier1:
            self.assertFalse(g.is_tier1_mover(title), title)
            self.assertIsNone(g.rule(title), title)
            self.assertEqual(g.tier1_weight(title), 0.0)

    def test_lean_needs_a_comparable_estimate_and_consensus(self):
        self.assertEqual(g.call('Core CPI m/m', '0.4%', '0.3%')['direction'], g.BEAR)
        self.assertEqual(g.call('Core CPI m/m', '0.2%', '0.3%')['lean'], 'below')
        self.assertEqual(g.call('Core CPI m/m', '0.3%', '0.3%')['direction'], g.FLAT)
        self.assertIsNone(g.call('Core CPI m/m', '0.3%', '')['direction'])
        self.assertIsNone(g.call('Non-Farm Employment Change', '150K', '0.3%')['direction'])   # units differ
        self.assertIsNone(g.call('Crude Oil Inventories', '-2.0M', '-1.0M'))

    def test_dead_zone_boundaries_and_unit_scale_equivalence(self):
        # Exact floor boundary (0.1%): 0.4% vs 0.3% and IEEE-754 0.3% vs 0.2% are directional; 0.34% vs 0.30% is Neutral.
        c_dir = g.call('Core CPI m/m', '0.4%', '0.3%')
        self.assertEqual((c_dir['direction'], c_dir['withinDeadZone']), (g.BEAR, False))
        c_ieee = g.call('Core CPI m/m', '0.3%', '0.2%')
        self.assertEqual((c_ieee['direction'], c_ieee['withinDeadZone']), (g.BEAR, False))
        c_flat = g.call('Core CPI m/m', '0.34%', '0.30%')
        self.assertEqual((c_flat['direction'], c_flat['withinDeadZone'], c_flat['lean']), (g.FLAT, True, 'in line'))

        # Scale equivalence: '0.15M' (150K) vs '160K' -> |diff|=10K < 15K floor -> Neutral; '0.17M' vs '150K' -> BEAR.
        nfp_flat = g.call('Non-Farm Employment Change', '0.15M', '160K')
        self.assertEqual((nfp_flat['direction'], nfp_flat['withinDeadZone']), (g.FLAT, True))
        nfp_dir = g.call('Non-Farm Employment Change', '0.17M', '150K')
        self.assertEqual((nfp_dir['direction'], nfp_dir['withinDeadZone']), (g.BEAR, False))

        # Historical surprise std widens dead-zone when 0.5 * sigma > floor
        store = [
            {'title': 'CPI m/m', 'date': f'2026-0{m}-10', 'actual': a, 'consensus': '0.2%'}
            for m, a in [(1, '0.6%'), (2, '-0.2%'), (3, '0.7%'), (4, '-0.3%')]
        ]
        sigma = g.historical_surprise_std('CPI m/m', store=store)
        self.assertIsNotNone(sigma)
        dz = g.dead_zone_threshold('CPI m/m', surprise_std=sigma, k=0.5)
        self.assertGreater(dz, 0.1)
        wide_flat = g.call('CPI m/m', '0.35%', '0.20%', surprise_std=sigma, k=0.5)
        self.assertEqual(wide_flat['direction'], g.FLAT)

    def test_move_runs_from_the_release_close_to_sixty_minutes_later(self):
        bars = candles('2026-10-02T12:00:00+00:00', [10, 20, 30, 40, 50, 60, 70])   # 12:00 to 13:30
        m = g.move(bars, '2026-10-02T12:30:00+00:00')
        self.assertEqual((m['from'], m['to']), (20, 60))   # closes of the 12:15 and 13:15 candles
        self.assertEqual(m['pct'], 200.0)
        self.assertEqual(m['fromTime'], '2026-10-02T12:30:00+00:00')
        both = g.moves(bars, '2026-10-02T12:30:00+00:00')
        self.assertEqual((both['15m']['window'], both['15m']['from'], both['15m']['to']), ('15m', 20, 30))
        self.assertEqual((both['60m']['window'], both['60m']['from'], both['60m']['to']), ('60m', 20, 60))

    def test_grade_gold_records_15m_and_60m_and_skips_bundle_siblings(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger_path = Path(tmp) / 'accuracy.json'
            with patch.object(accuracy, 'LEDGER', ledger_path):
                ev_p = {'id': 'a' * 24, 'title': 'Core CPI m/m', 'date': '2026-10-02T12:30:00+00:00', 'timeKnown': True, 'consensus': '0.2%'}
                ev_s = {'id': 'b' * 24, 'title': 'CPI y/y', 'date': '2026-10-02T12:30:00+00:00', 'timeKnown': True, 'consensus': '2.5%'}
                before = '2026-10-02T12:00:00+00:00'
                accuracy.freeze(ev_p, {'predictedValue': '0.4%', 'promptVersion': 4, 'goldDirection': g.BEAR, 'bundlePrimaryEventId': ev_p['id']}, before)
                accuracy.freeze(ev_s, {'predictedValue': '2.6%', 'promptVersion': 4, 'goldDirection': g.FLAT, 'goldBasis': 'bundle-sibling', 'bundlePrimaryEventId': ev_p['id']}, before)

                bars = candles('2026-10-02T11:30:00+00:00', [2001, 2002, 2003, 2000, 1998, 1995, 1992, 1990, 1991, 1989])
                # At 13:05 UTC (> 30m after 12:30), 15m window is closed while 60m window is still open.
                at_35m = datetime(2026, 10, 2, 13, 5, tzinfo=timezone.utc)
                self.assertEqual(g.grade_gold(at_35m, fetch=lambda: bars), 1)
                rows = {r['eventId']: r for r in accuracy.report()['events']}
                self.assertEqual(rows[ev_p['id']]['goldMove15m']['window'], '15m')
                self.assertNotIn('goldMove', rows[ev_p['id']])
                self.assertNotIn('goldMove15m', rows[ev_s['id']])

                # At 14:00 UTC (> 75m after 12:30), 60m window is also graded.
                at_90m = datetime(2026, 10, 2, 14, 0, tzinfo=timezone.utc)
                self.assertEqual(g.grade_gold(at_90m, fetch=lambda: bars), 1)
                rows = {r['eventId']: r for r in accuracy.report()['events']}
                self.assertEqual(rows[ev_p['id']]['goldMove']['window'], '60m')
                self.assertEqual(rows[ev_p['id']]['goldMove']['pct'], -0.5)
                self.assertNotIn('goldMove', rows[ev_s['id']])

    def test_composite_bundle_call_priority_weights_and_dead_zone(self):
        # Mixed timestamp bundle: Core CPI m/m (w=0.45) strongly above (+0.2%, z_gold=-2.0)
        # outweighs Unemployment Claims (w=0.10) slightly above (+15K, z_gold=+1.5),
        # while non-Tier-1 Empire State is excluded.
        items = [
            {'eventId': 'e1', 'title': 'Unemployment Claims', 'prediction': '235K', 'consensus': '220K'},
            {'eventId': 'e2', 'title': 'Core CPI m/m', 'prediction': '0.5%', 'consensus': '0.3%'},
            {'eventId': 'e3', 'title': 'Empire State Manufacturing Index', 'prediction': '12.0', 'consensus': '5.0'},
        ]
        comp = g.composite_bundle_call(items)
        self.assertEqual(comp['primaryEventId'], 'e2')
        self.assertEqual(comp['weights'], {'e1': 0.10, 'e2': 0.45})
        self.assertNotIn('e3', comp['weights'])
        self.assertEqual(comp['direction'], g.BEAR)
        self.assertFalse(comp['withinDeadZone'])

        # Inside composite dead-zone [-0.5, +0.5] -> Neutral (Sideways)
        flat_items = [
            {'eventId': 'e1', 'title': 'Core CPI m/m', 'prediction': '0.32%', 'consensus': '0.30%'},
            {'eventId': 'e2', 'title': 'CPI m/m', 'prediction': '0.21%', 'consensus': '0.20%'},
        ]
        comp_flat = g.composite_bundle_call(flat_items)
        self.assertEqual(comp_flat['direction'], g.FLAT)
        self.assertTrue(comp_flat['withinDeadZone'])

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

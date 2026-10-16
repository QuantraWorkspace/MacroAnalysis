import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import app_accuracy as aa
import gold_bias as gb


class GoldBiasTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.patcher = patch.object(aa, 'LEDGER', Path(self.temp.name) / 'outcomes.json')
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.calendar = patch('accuracy.report', return_value={'scored': 0, 'pending': 0, 'groups': [], 'events': []})
        self.calendar.start()
        self.addCleanup(self.calendar.stop)

    def test_falling_real_yield_and_dollar_are_bullish(self):
        readings = dict(tips=0.6, usd=110.0, fedfunds=2.0, treasury=2.8, cpi=2.4, core_cpi=2.5, m2=6.0)
        changes = dict(tips=-0.35, usd=-2.0, fedfunds=-0.25, treasury=-0.2, cpi=0.1, core_cpi=0.05, m2=0.4)
        net = gb.score_drivers(readings, changes)['net']
        self.assertGreater(net, 1.5)
        self.assertEqual(gb.classify(net)['bias'], 'bullish')

    def test_monthly_gold_returns_and_classify(self):
        candles = [
            dict(time='2026-08-01T00:00:00+00:00', close=100),
            dict(time='2026-08-15T00:00:00+00:00', close=101),
            dict(time='2026-08-31T00:00:00+00:00', close=103),
            dict(time='2026-09-01T00:00:00+00:00', close=103),
            dict(time='2026-09-30T00:00:00+00:00', close=101),
        ]
        returns = gb.monthly_gold_returns(candles)
        self.assertAlmostEqual(returns['2026-08'], 3.0)
        self.assertAlmostEqual(returns['2026-09'], round((101 / 103 - 1) * 100, 3))
        self.assertEqual(gb.classify_return(3.0), 'bullish')
        self.assertEqual(gb.classify_return(-2.0), 'bearish')
        self.assertEqual(gb.classify_return(0.2), 'choppy')

    def test_freeze_once_and_score_after_month(self):
        primary = [dict(id='tips', name='10Y TIPS', value=0.5, change=-0.2, score=2.0)]
        first = aa.freeze_gold_bias(payload=dict(
            month='2026-08', bias='bullish', label='BULLISH', net=2.4,
            source='observed', items=primary))
        second = aa.freeze_gold_bias(payload=dict(
            month='2026-08', bias='bearish', label='BEARISH', net=-3.0,
            source='observed', items=primary))
        self.assertEqual(first['bias'], 'bullish')
        self.assertEqual(second['bias'], 'bullish')  # first freeze wins
        market = dict(
            timeframe='1d', stale=False,
            closedCandles=[
                dict(time='2026-08-01T00:00:00+00:00', close=2000),
                dict(time='2026-08-31T00:00:00+00:00', close=2100),
            ])
        with patch.object(aa, 'calendar_month', return_value='2026-09'):
            aa.observe_gold_bias(market)
        # Avoid live gold fetch during report(); month is already scored.
        with patch.object(aa, 'calendar_month', return_value='2026-09'):
            report = aa.report()['goldBias']
        self.assertEqual(report['scored'], 1)
        self.assertEqual(report['events'][0]['bias'], 'bullish')
        self.assertTrue(report['events'][0]['hit'])
        self.assertAlmostEqual(report['hitRate'], 1.0)


if __name__ == '__main__':
    unittest.main()

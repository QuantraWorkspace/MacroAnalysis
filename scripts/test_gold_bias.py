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
        live = patch.object(aa, 'live_model', return_value='v1')   # legacy v1 ledger behaviour
        live.start()
        self.addCleanup(live.stop)
        self.addCleanup(self.patcher.stop)
        self.cache = patch.object(aa, 'BACKTEST_CACHE', Path(self.temp.name) / 'backtest.json')
        self.cache.start()
        self.addCleanup(self.cache.stop)
        self.calendar = patch('accuracy.report', return_value={'scored': 0, 'pending': 0, 'groups': [], 'events': []})
        self.calendar.start()
        self.addCleanup(self.calendar.stop)

    def test_falling_real_yield_and_dollar_are_bullish(self):
        readings = dict(tips=0.6, usd=110.0, fedfunds=2.0, treasury=2.8, cpi=2.4, core_cpi=2.5, m2=6.0)
        changes = dict(tips=-0.35, usd=-2.0, fedfunds=-0.25, treasury=-0.2, cpi=0.1, core_cpi=0.05, m2=0.4)
        net = gb.score_drivers(readings, changes)['net']
        self.assertGreaterEqual(net, gb.DIRECTION_THRESHOLD)
        classified = gb.classify(net)
        self.assertEqual(classified['bias'], 'bullish')
        self.assertIn(classified['strength'], ('weak', 'medium', 'strong'))

    def test_strength_tiers_and_freeze_filter(self):
        self.assertEqual(gb.classify(2.1)['strength'], 'weak')
        self.assertEqual(gb.classify(2.1)['label'], 'WEAK BULLISH')
        self.assertFalse(gb.should_freeze(gb.classify(2.1) | {'net': 2.1}))
        self.assertEqual(gb.classify(3.0)['strength'], 'medium')
        self.assertEqual(gb.classify(3.0)['label'], 'BULLISH')
        self.assertTrue(gb.should_freeze({**gb.classify(3.0), 'net': 3.0}))
        self.assertEqual(gb.classify(-4.2)['strength'], 'strong')
        self.assertEqual(gb.classify(-4.2)['label'], 'STRONG BEARISH')
        self.assertIsNone(gb.classify(0.4)['strength'])
        self.assertFalse(gb.should_freeze({**gb.classify(0.4), 'net': 0.4}))

    def test_month_start_vintage(self):
        series = [
            dict(id='tips', points=[['2026-07-01', 1.8], ['2026-08-01', 1.2], ['2026-09-01', 0.5]]),
            dict(id='usd', points=[['2026-07-01', 122.0], ['2026-08-01', 118.0], ['2026-09-01', 115.0]]),
        ]
        pred = gb.compute_from_series(series, month='2026-09')
        self.assertEqual(pred['vintage'], '2026-08')
        self.assertEqual(pred['month'], '2026-09')
        tips_item = next(i for i in pred['items'] if i['id'] == 'tips')
        self.assertEqual(tips_item['value'], 1.2)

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

    def test_backtest_hits_strong_bullish_month(self):
        series = [
            dict(id='tips', points=[['2026-07-01', 2.0], ['2026-08-01', 0.4]]),
            dict(id='usd', points=[['2026-07-01', 122.0], ['2026-08-01', 112.0]]),
            dict(id='fedfunds', points=[['2026-07-01', 4.0], ['2026-08-01', 3.5]]),
            dict(id='m2', points=[['2026-07-01', 4.0], ['2026-08-01', 6.5]]),
            dict(id='treasury', points=[['2026-07-01', 4.0], ['2026-08-01', 3.2]]),
            dict(id='cpi', points=[['2026-07-01', 2.2], ['2026-08-01', 2.4]]),
            dict(id='core_cpi', points=[['2026-07-01', 2.2], ['2026-08-01', 2.3]]),
        ]
        gold = [
            ['2026-09-01', 2000],
            ['2026-09-15', 2050],
            ['2026-09-30', 2120],
        ]
        result = gb.backtest(series, gold, start_month='2026-09', end_month='2026-09')
        self.assertEqual(result['months'], 1)
        self.assertEqual(result['events'][0]['bias'], 'bullish')
        self.assertTrue(result['events'][0]['hit'])
        self.assertAlmostEqual(result['directionalHitRate'], 1.0)
        # Medium+ freeze filter keeps this strong move.
        frozen = gb.backtest(series, gold, start_month='2026-09', end_month='2026-09', freeze_only=True)
        self.assertEqual(frozen['months'], 1)

    def test_weak_bias_not_frozen(self):
        primary = [dict(id='tips', name='10Y TIPS', value=0.5, change=-0.05, score=2.1)]
        row = aa.freeze_gold_bias(payload=dict(
            month='2026-08', bias='bullish', label='WEAK BULLISH', net=2.1,
            strength='weak', vintage='2026-07', source='observed', items=primary))
        self.assertIsNone(row)
        self.assertFalse(aa.LEDGER.exists())

    def test_freeze_once_and_score_after_month(self):
        primary = [dict(id='tips', name='10Y TIPS', value=0.5, change=-0.3, score=3.2)]
        first = aa.freeze_gold_bias(payload=dict(
            month='2026-08', bias='bullish', label='BULLISH', net=3.2,
            strength='medium', vintage='2026-07', source='observed', items=primary))
        second = aa.freeze_gold_bias(payload=dict(
            month='2026-08', bias='bearish', label='BEARISH', net=-3.0,
            strength='medium', vintage='2026-07', source='observed', items=primary))
        self.assertEqual(first['bias'], 'bullish')
        self.assertEqual(first['strength'], 'medium')
        self.assertEqual(second['bias'], 'bullish')  # first freeze wins
        market = dict(
            timeframe='1d', stale=False,
            closedCandles=[
                dict(time='2026-08-01T00:00:00+00:00', close=2000),
                dict(time='2026-08-31T00:00:00+00:00', close=2100),
            ])
        with patch.object(aa, 'calendar_month', return_value='2026-09'):
            aa.observe_gold_bias(market)
        with patch.object(aa, 'calendar_month', return_value='2026-09'):
            report = aa.report()['goldBias']
        self.assertEqual(report['scored'], 1)
        self.assertEqual(report['events'][0]['bias'], 'bullish')
        self.assertTrue(report['events'][0]['hit'])
        self.assertAlmostEqual(report['hitRate'], 1.0)


if __name__ == '__main__':
    unittest.main()

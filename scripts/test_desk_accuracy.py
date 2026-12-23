"""USD / regime / FX freezes and later price grading. No network."""
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import desk_accuracy as desk


def snapshot():
    def row(sid, value):
        return dict(id=sid, points=[['2025-11-01', value], ['2025-12-01', value]])
    return {'mode': 'current', 'series': [
        row('ism', 52), row('services', 54), row('gdp', 2.4), row('sentiment', 70), row('permits', 1500),
        row('cpi', 2.8), row('core_cpi', 3.0), row('ppi', 2.5), row('core_ppi', 2.6), row('jobs', 160),
        row('m2', 4.2), row('fedfunds', 4.5), row('treasury', 4.3), row('fedassets', 6.6),
    ]}


class DeskAccuracyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        patcher = patch.object(desk, 'LEDGER', Path(temp.name) / 'desk_outcomes.json')
        patcher.start()
        self.addCleanup(patcher.stop)
        self.fx = patch.object(desk, '_fx_payload', return_value={'currencies': {
            'EUR': {'score': -10}, 'JPY': {'score': -20}, 'GBP': {'score': 5}, 'AUD': {'score': 0},
            'CAD': {'score': 2}, 'CHF': {'score': -4},
        }})
        self.fx.start(); self.addCleanup(self.fx.stop)
        self.px = patch.object(desk, 'price_history', return_value=[])
        self.px.start(); self.addCleanup(self.px.stop)

    def test_first_month_freeze_is_kept_and_neutral_is_not_required(self):
        now = datetime(2026, 1, 10, tzinfo=timezone.utc)
        first = desk.update_and_report(snapshot(), now=now)
        self.assertEqual(len(first['usdScore']['events']), 1)
        self.assertEqual(first['regime']['pending'], 1)
        later = snapshot()
        later['series'][5]['points'][-1][1] = 9.0
        again = desk.update_and_report(later, now=now)
        frozen = again['usdScore']['events'][0]['netScore']
        self.assertEqual(frozen, first['usdScore']['events'][0]['netScore'])
        self.assertTrue(again['fxPairs']['pending'] >= 1)
        self.assertEqual(again['regime']['events'][0]['regimeId'], first['regime']['events'][0]['regimeId'])

    def test_hawkish_usd_call_scores_against_later_broad_dollar(self):
        frozen = datetime(2026, 1, 5, tzinfo=timezone.utc)
        desk.update_and_report(snapshot(), now=frozen)
        history = [('2026-01-05', 120.0), ('2026-02-03', 123.0)]
        with patch.object(desk, 'price_history', return_value=history):
            scored = desk.update_and_report(snapshot(), now=datetime(2026, 2, 10, tzinfo=timezone.utc))
        row = next(item for item in scored['usdScore']['events'] if item['month'] == '2026-01')
        if row['direction'] == 'neutral':
            self.assertIsNone(row['hit'])
        else:
            self.assertIsNotNone(row['usdMove'])
            self.assertEqual(row['hit'], row['usdMove'] > 0 if row['direction'] == 'hawkish' else row['usdMove'] < 0)


class FredActualVintageTests(unittest.TestCase):
    def test_fallback_prefers_release_vintage_label(self):
        import fred_actuals
        event = dict(title='CPI m/m', currency='USD', timeKnown=True, date='2026-01-14T13:30:00+00:00')
        rows = [(datetime(2026, 1, 1).date(), 320.0), (datetime(2025, 12, 1).date(), 319.0)]
        with patch.object(fred_actuals, '_observations', return_value=(list(reversed(rows)), 'ALFRED first release')):
            filled = fred_actuals.fill_missing_actuals([event], now=datetime(2026, 1, 15, tzinfo=timezone.utc))
        self.assertEqual(event['actualSource'], 'ALFRED first release')
        self.assertEqual(filled[0]['actual'], event['actual'])
        self.assertTrue(event['actual'].endswith('%'))


if __name__ == '__main__':
    unittest.main()

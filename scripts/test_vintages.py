"""First-release transform and historical as-of filtering. No network."""
from datetime import date
import unittest

import vintages


class VintageTests(unittest.TestCase):
    def test_yoy_uses_first_release_levels_and_keeps_publication_date(self):
        rows = [
            dict(date='2024-01-01', value=100.0, released='2024-02-13'),
            dict(date='2025-01-01', value=103.0, released='2025-02-12'),
        ]
        points = vintages.vintage_points('cpi', rows, 'yoy', today=date(2025, 3, 1))
        self.assertEqual(points, [['2025-01-01', 3.0, '2025-02-12']])

    def test_jobs_change_and_monthly_tips_use_completed_months(self):
        jobs = [
            dict(date='2025-01-01', value=150000.0, released='2025-02-07'),
            dict(date='2025-02-01', value=150180.0, released='2025-03-07'),
        ]
        changed = vintages.vintage_points('jobs', jobs, 'change', today=date(2025, 4, 1))
        self.assertEqual(changed[-1][1], 180.0)
        tips = [
            dict(date='2025-01-15', value=1.8, released='2025-01-16'),
            dict(date='2025-01-31', value=1.9, released='2025-02-03'),
            dict(date='2025-02-10', value=2.1, released='2025-02-11'),
        ]
        monthly = vintages.vintage_points('tips', tips, 'level', today=date(2025, 2, 20))
        self.assertEqual(monthly, [['2025-01-01', 1.9, '2025-02-03']])

    def test_attach_marks_manual_ism_and_cache_only_missing_series(self):
        payload = {'series': [
            dict(id='ism', provider='ISM', status='manual_snapshot', transform='level', points=[['2025-01-01', 50]]),
            dict(id='cpi', provider='FRED', seriesId='CPIAUCSL', transform='yoy', points=[['2025-01-01', 3.0]]),
        ]}
        vintages.attach(payload, fetch=False, today=date(2025, 3, 1))
        self.assertEqual(payload['series'][0]['vintageStatus'], 'manual')
        self.assertIn(payload['series'][1]['vintageStatus'], ('first-release', 'unavailable'))


class MacroScoreTests(unittest.TestCase):
    def series(self):
        def row(sid, value):
            return dict(id=sid, points=[['2025-06-01', value], ['2025-07-01', value + 1], ['2025-08-01', value + 1]],
                        vintagePoints=[['2025-06-01', value, '2025-07-15'], ['2025-07-01', value + 1, '2025-08-15']])
        return [
            row('ism', 52), row('services', 53), row('gdp', 2.2), row('sentiment', 68), row('permits', 1460),
            row('cpi', 2.4), row('core_cpi', 2.6), row('ppi', 2.1), row('core_ppi', 2.2), row('jobs', 140),
            row('m2', 4.0), row('fedfunds', 4.3), row('treasury', 4.2), row('fedassets', 6.7),
        ]

    def test_live_score_needs_a_full_desk_and_historical_cutoff_waits_for_release(self):
        import macro_score
        live = macro_score.compute(self.series(), cutoff='2025-07', vintage=False)
        self.assertIsNotNone(live)
        self.assertGreaterEqual(live['inputs'], 8)
        pit = macro_score.compute(self.series(), cutoff='2025-07', vintage=True)
        # July first prints are released in August, so a July month-end cutoff cannot use them.
        july_cpi = next(item['val'] for item in pit['indicators'] if item['id'] == 'cpi')
        self.assertEqual(july_cpi, 2.4)
        self.assertTrue(pit['vintage'])


if __name__ == '__main__':
    unittest.main()

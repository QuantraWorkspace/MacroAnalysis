from datetime import date, timedelta
import unittest
from market_context import summarize_series, build_market_context, release_status, wilson
from gold_bias import rate_stats


def daily(start, values):
    d = date.fromisoformat(start)
    return [((d + timedelta(days=i)).isoformat(), v) for i, v in enumerate(values)]


class MarketContextTests(unittest.TestCase):
    def test_summary_changes_zscore_percentile(self):
        rows = daily('2026-01-01', [float(i) for i in range(120)])
        s = summarize_series(rows, today=date(2026, 5, 5))
        self.assertEqual(s['date'], '2026-04-30')
        self.assertEqual(s['value'], 119.0)
        self.assertEqual(s['change1m'], 30.0)
        self.assertEqual(s['change3m'], 91.0)
        self.assertEqual(s['percentile'], 100.0)
        self.assertGreater(s['zscore'], 1.5)
        self.assertEqual(s['ageDays'], 5)
        self.assertEqual(s['lookback'], '5y')

    def test_claims_in_thousands_and_failures_explicit(self):
        rows = daily('2026-01-01', [200000.0] * 40)
        downloads = {'ICSA': dict(rows=rows, retrievedAt='2026-02-10T00:00:00+00:00')}
        out = {x['id']: x for x in build_market_context(downloads, {'NFCI': 'NFCI: HTTP 500'}, today=date(2026, 2, 12))}
        self.assertEqual(out['claims']['value'], 200.0)
        self.assertEqual(out['claims']['status'], 'downloaded')
        self.assertEqual(out['nfci']['status'], 'refresh_failed')
        self.assertEqual(out['nfci']['error'], 'NFCI: HTTP 500')
        self.assertNotIn('value', out['nfci'])
        stale = {x['id']: x for x in build_market_context(downloads, {}, today=date(2026, 4, 1))}
        self.assertEqual(stale['claims']['status'], 'stale')


class ReleaseStatusTests(unittest.TestCase):
    def test_monthly_cpi_due_and_overdue(self):
        cpi = dict(id='cpi', step=1, points=[['2026-09-01', 3.7]])
        # October CPI is expected ~15 days after October ends.
        self.assertEqual(release_status(cpi, date(2026, 11, 1))['state'], 'current')
        self.assertEqual(release_status(cpi, date(2026, 11, 15))['expectedRelease'], '2026-11-15')
        self.assertEqual(release_status(cpi, date(2026, 11, 16))['state'], 'due')
        self.assertEqual(release_status(cpi, date(2026, 11, 25))['state'], 'overdue')

    def test_manual_ism_flagged_overdue(self):
        ism = dict(id='ism', step=1, status='manual_snapshot', points=[['2026-08-01', 54.6]])
        r = release_status(ism, date(2026, 10, 31))
        self.assertEqual(r['nextReference'], '2026-09-01')
        self.assertEqual(r['state'], 'overdue')
        self.assertTrue(r['manual'])

    def test_quarterly_gdp(self):
        gdp = dict(id='gdp', step=3, points=[['2026-07-01', 3.4]])
        r = release_status(gdp, date(2026, 11, 1))
        self.assertEqual(r['nextReference'], '2026-10-01')
        self.assertEqual(r['expectedRelease'], '2027-01-31')
        self.assertEqual(r['state'], 'current')


class IntervalTests(unittest.TestCase):
    def test_wilson_and_small_sample(self):
        self.assertIsNone(wilson(0, 0))
        low, high = wilson(7, 10)
        self.assertLess(low, 0.7)
        self.assertGreater(high, 0.7)
        self.assertAlmostEqual(low, 0.3968, places=3)
        stats = rate_stats(7, 10)
        self.assertTrue(stats['smallSample'])
        self.assertFalse(rate_stats(30, 50)['smallSample'])
        self.assertIsNone(rate_stats(0, 0)['hitRate'])


if __name__ == '__main__':
    unittest.main()

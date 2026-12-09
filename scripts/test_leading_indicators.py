"""Leading indicators per release: mapping, presentation, cut-off, caching, nowcasts and failure handling. No network."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import fed
import leading_indicators as li

NOW = datetime(2026, 10, 1, 12, tzinfo=timezone.utc)


def monthly(start_year, values):
    return [(f'{start_year + (i // 12)}-{i % 12 + 1:02d}-01', v) for i, v in enumerate(values)]


def weekly(start_date, values):
    from datetime import date
    d0 = date.fromisoformat(start_date)
    return [((d0 + timedelta(days=7 * i)).isoformat(), v) for i, v in enumerate(values)]


class LeadingIndicatorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp_dir = Path(tmp.name)
        patcher = patch.object(li, 'CACHE', self.tmp_dir / 'leading')
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_releases_map_to_their_own_indicators(self):
        self.assertEqual(li.kind_of('Unemployment Claims')[0], 'claims')
        self.assertEqual(li.kind_of('Non-Farm Employment Change')[0], 'payrolls')
        self.assertEqual(li.kind_of('Unemployment Rate')[0], 'payrolls')
        self.assertEqual(li.kind_of('Core CPI m/m')[0], 'cpi')
        self.assertEqual(li.kind_of('Core PCE Price Index m/m')[0], 'pce')
        self.assertEqual(li.kind_of('Advance GDP q/q')[0], 'gdp')
        self.assertEqual(li.kind_of('Federal Budget Balance'), (None, []))
        self.assertTrue(all(series_id in li.SERIES for _, _, ids in li.KINDS for series_id in ids))

    def test_r1_mapping_coverage_and_mismatched_series_fixes(self):
        self.assertEqual(li.kind_of('ISM Services PMI')[0], 'services')
        self.assertEqual(li.kind_of('Final Services PMI')[0], 'services')
        self.assertEqual(li.kind_of('JOLTS Job Openings'), ('jolts', ['JTSJOL', 'JTSQUR', 'IHLIDXUS', 'ICSA', 'PAYEMS']))
        self.assertEqual(li.kind_of('Personal Spending m/m'), ('spending_income', ['RSAFS', 'PAYEMS', 'CES0500000003', 'PCE', 'PI']))
        self.assertEqual(li.kind_of('Personal Income m/m')[0], 'spending_income')
        self.assertEqual(li.kind_of('Employment Cost Index q/q'), ('eci', ['ECIALLCIV', 'CES0500000003', 'PAYEMS', 'UNRATE']))
        self.assertEqual(li.kind_of('Factory Orders m/m'), ('factory_orders', ['DGORDER', 'INDPRO', 'GACDINA066MNFRBNY']))
        self.assertEqual(li.kind_of('Advance GDP Price Index q/q'), ('gdp_price', ['GDPDEF', 'PCEPI', 'CPIAUCSL']))
        self.assertNotIn('GDPNOW', li.kind_of('Advance GDP Price Index q/q')[1])
        self.assertEqual(li.kind_of('ISM Manufacturing Prices')[0], 'ism_prices')
        self.assertIn('PPCDINA066MNFRBNY', li.kind_of('ISM Manufacturing Prices')[1])
        self.assertIn('PPCDFSA066MSFRBPHI', li.kind_of('ISM Manufacturing Prices')[1])
        self.assertEqual(li.kind_of('Prelim UoM Inflation Expectations')[0], 'inflation_exp')
        for sid in ('MICH', 'T5YIE', 'T10YIE'):
            self.assertIn(sid, li.kind_of('Prelim UoM Inflation Expectations')[1])
        for sid in ('WPSFD49207', 'WPSFD4131'):
            self.assertIn(sid, li.kind_of('Core PCE Price Index m/m')[1])
        for sid in ('CUSR0000SAH1', 'CUSR0000SETA02', 'CPIUFDSL'):
            self.assertIn(sid, li.kind_of('CPI m/m')[1])
        for sid, meta in li.SERIES.items():
            self.assertEqual(len(meta), 3, sid)
            self.assertIn(sid, li.SEASONAL_ADJUSTMENT)
            self.assertIn(sid, li.SERIES_CADENCE)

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

    def test_reference_period_alignment_and_partial_month_isolation(self):
        self.assertEqual(li.infer_reference_period('CPI m/m', '2026-11-10T13:30:00+00:00')['endMonth'], '2026-10')
        self.assertEqual(li.infer_reference_period('Advance GDP q/q', '2026-10-29T12:30:00+00:00'),
                         {'period': '2026-Q3', 'endMonth': '2026-09', 'isQuarterly': True, 'isWeekly': False})
        self.assertEqual(li.infer_reference_period('Advance GDP q/q', '2026-01-29T13:30:00+00:00'),
                         {'period': '2025-Q4', 'endMonth': '2025-12', 'isQuarterly': True, 'isWeekly': False})
        self.assertEqual(li.infer_reference_period('Prelim UoM Inflation Expectations', '2026-11-13')['endMonth'], '2026-11')
        self.assertEqual(li.infer_reference_period('JOLTS Job Openings', '2026-11-03')['endMonth'], '2026-09')
        self.assertTrue(li.infer_reference_period('Unemployment Claims', '2026-11-05')['isWeekly'])

        cpi_rows = monthly(2025, [300.0 + i * 0.5 for i in range(22)])
        gas_rows = [
            ('2026-08-10', 3.00), ('2026-08-24', 3.04),
            ('2026-09-07', 3.10), ('2026-09-21', 3.14),
            ('2026-10-05', 3.10), ('2026-10-19', 3.20),
            ('2026-11-02', 3.90), ('2026-11-09', 4.00),
            ('2026-11-16', 4.50),  # after cutoff 2026-11-10
        ]

        def fetch(sid, today):
            if sid == 'GASREGW':
                return gas_rows
            return cpi_rows

        nov_now = datetime(2026, 11, 10, 12, tzinfo=timezone.utc)
        out = li.for_event(
            {'title': 'CPI m/m', 'date': '2026-11-10T13:30:00+00:00'},
            nov_now,
            fetch,
            fed_rows={},
        )
        self.assertEqual(out['referencePeriod']['endMonth'], '2026-10')
        gas = next(s for s in out['series'] if s['id'] == 'GASREGW')
        self.assertEqual(gas['readings'][-1][0], '2026-10-01')
        self.assertAlmostEqual(gas['readings'][-1][1], 3.15, places=4)
        self.assertEqual(gas['currentMonthPartial'], {'month': '2026-11', 'avg': 3.95, 'obsCount': 2})

    def test_weekly_claims_bls_ref_week_adp_nsa_yoy_and_historical_actuals(self):
        # 65 weekly Saturdays ending through 2026-09-26, ensuring 2026-08-15 and 2026-09-12 exist.
        icsa_rows = weekly('2025-07-05', [210 + (i % 7) for i in range(65)])
        ccsa_rows = weekly('2025-07-05', [1800 + (i % 10) for i in range(65)])
        adp_rows = monthly(2025, [130000 + i * 120 for i in range(21)])
        payems_rows = monthly(2025, [158000 + i * 130 for i in range(21)])
        unrate_rows = monthly(2025, [4.0 + (i % 3) * 0.1 for i in range(21)])
        ahe_rows = monthly(2025, [35.0 + i * 0.1 for i in range(21)])
        series_map = {
            'ICSA': icsa_rows, 'CCSA': ccsa_rows, 'ADPMNUSNERSA': adp_rows,
            'PAYEMS': payems_rows, 'UNRATE': unrate_rows, 'CES0500000003': ahe_rows,
        }

        history_file = self.tmp_dir / 'history.json'
        history_file.write_text(json.dumps({
            'h1': {'title': 'Non-Farm Employment Change', 'dateET': '2026-09-04', 'consensus': '160K', 'previous': '140K', 'actual': '155K'},
            'h2': {'title': 'Non-Farm Employment Change', 'dateET': '2026-10-02', 'consensus': '100K', 'previous': '155K', 'actual': '180K'},
            'h3': {'title': 'CPI m/m', 'dateET': '2026-09-11', 'consensus': '0.2%', 'previous': '0.2%', 'actual': '0.3%'},
        }))

        with patch.object(li, 'CALENDAR_DIR', self.tmp_dir):
            out = li.for_event(
                {'title': 'Non-Farm Employment Change', 'date': '2026-10-02T12:30:00+00:00'},
                NOW,
                lambda sid, _today: series_map[sid],
                fed_rows={},
            )

        by_id = {s['id']: s for s in out['series']}
        self.assertEqual(len(by_id['ICSA']['readings']), 12)
        self.assertEqual(len(by_id['CCSA']['readings']), 12)
        self.assertEqual(by_id['ICSA']['blsReferenceWeek']['refMonth'], '2026-09')
        self.assertEqual(by_id['ICSA']['blsReferenceWeek']['targetWeekDate'], '2026-09-12')
        self.assertEqual(by_id['ICSA']['blsReferenceWeek']['priorWeekDate'], '2026-08-15')
        self.assertIn('avg4wDelta', by_id['ICSA']['blsReferenceWeek'])

        adp = by_id['ADPMNUSNERSA']
        self.assertEqual(adp['seasonalAdjustment'], 'NSA')
        self.assertEqual(by_id['PAYEMS']['seasonalAdjustment'], 'SA')
        self.assertIn('yoyChange', adp)
        self.assertEqual(adp['date12mAgo'], '2025-09-01')
        self.assertIn('NSA series', adp['note'])

        hist = out['historicalActuals']
        self.assertEqual(len(hist), 1)  # 2026-10-02 at cutoff is excluded
        self.assertEqual(hist[0], {'dateET': '2026-09-04', 'actual': '155K', 'previous': '140K'})
        self.assertNotIn('consensus', hist[0])

    def test_cleveland_nowcast_parse_cache_offline_and_fed_context(self):
        sample_html = '''
        <html><body>
          <h2>Month-over-Month Inflation Nowcasts</h2>
          <table>
            <tr><th>Month</th><th>CPI</th><th>Core CPI</th><th>PCE</th><th>Core PCE</th></tr>
            <tr><td>October 2026</td><td>0.28%</td><td>0.31%</td><td>0.24%</td><td>0.26%</td></tr>
          </table>
          <h2>Year-over-Year Inflation Nowcasts</h2>
          <table>
            <tr><th>Month</th><th>CPI</th><th>Core CPI</th><th>PCE</th><th>Core PCE</th></tr>
            <tr><td>October 2026</td><td>2.65%</td><td>3.12%</td><td>2.31%</td><td>2.72%</td></tr>
          </table>
        </body></html>
        '''
        parsed = li.parse_cleveland_nowcast(sample_html)
        self.assertTrue(parsed['available'])
        self.assertEqual(parsed['monthOverMonth']['2026-10']['coreCpi'], 0.31)
        self.assertEqual(parsed['yearOverYear']['2026-10']['corePce'], 2.72)

        json_parsed = li.parse_cleveland_nowcast(json.dumps({
            'monthOverMonth': {'2026-10': {'cpi': 0.25}},
            'yearOverYear': {'2026-10': {'cpi': 2.55}},
        }))
        self.assertEqual(json_parsed['latestMom'], {'cpi': 0.25})

        cache_file = self.tmp_dir / 'cleveland.json'
        calls = []
        def http_ok(url, timeout=15):
            calls.append(url)
            return sample_html
        c1 = li.fetch_cleveland_nowcast(NOW, http_fn=http_ok, cache_path=cache_file, allow_network=True)
        c2 = li.fetch_cleveland_nowcast(NOW + timedelta(hours=2), http_fn=http_ok, cache_path=cache_file, allow_network=True)
        self.assertEqual(len(calls), 1)
        self.assertFalse(c2['stale'])
        self.assertEqual(c1['monthOverMonth']['2026-10']['cpi'], 0.28)

        c3 = li.fetch_cleveland_nowcast(
            NOW + timedelta(hours=7),
            http_fn=lambda *a, **kw: (_ for _ in ()).throw(ValueError('network down')),
            cache_path=cache_file,
            allow_network=True,
        )
        self.assertTrue(c3['stale'])
        self.assertTrue(c3['available'])

        offline = li.fetch_cleveland_nowcast(NOW, cache_path=self.tmp_dir / 'missing.json', allow_network=False)
        self.assertEqual(offline, {'available': False, 'reason': 'offline'})

        # fed.fed_macro_context must respect cutoff and exclude future observations
        fed_rows = {
            'DFEDTARU': [['2026-09-01', 4.50], ['2026-10-15', 3.75]],
            'DFEDTARL': [['2026-09-01', 4.25], ['2026-10-15', 3.50]],
            'DFF': [['2026-09-25', 4.33], ['2026-10-15', 3.60]],
            'DTB3': [['2026-09-25', 4.10]],
            'DGS2': [['2026-09-25', 3.85]],
            'FEDTARMD': [['2026-09-18', 3.875]],
            'PCEPILFE': monthly(2025, [120.0 + i * 0.25 for i in range(21)]),
            'UNRATE': monthly(2025, [4.2] * 21),
            'NROU': [['2026-07-01', 4.2]],
        }
        fctx = fed.fed_macro_context(fed_rows, cutoff='2026-10-01')
        self.assertEqual(fctx['policy']['upper'], 4.50)
        self.assertAlmostEqual(fctx['pricing']['spread3m'], -0.23, places=4)
        self.assertEqual(fctx['sep']['median'], 3.875)
        self.assertTrue(fctx['rules']['available'])

        # for_event offline isolation + Cleveland Fed & fedContext wiring
        cpi_rows = monthly(2025, [300.0 + i for i in range(21)])
        ev_offline = li.for_event(
            {'title': 'CPI m/m', 'date': '2026-10-01T12:30:00+00:00'},
            NOW,
            lambda sid, _today: fed_rows.get(sid, cpi_rows),
        )
        self.assertEqual(ev_offline['officialNowcasts']['clevelandFed'], {'available': False, 'reason': 'offline'})

        ev_out = li.for_event(
            {'title': 'CPI m/m', 'date': '2026-10-01T12:30:00+00:00'},
            NOW,
            lambda sid, _today: fed_rows.get(sid, cpi_rows),
            cleveland_fetch=http_ok,
        )
        self.assertTrue(ev_out['officialNowcasts']['clevelandFed']['available'])
        self.assertEqual(ev_out['fedContext']['policy']['upper'], 4.50)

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
        result = li.for_event({'title': 'Federal Budget Balance', 'date': '2026-10-03'}, NOW, lambda *a: self.fail('no fetch'))
        self.assertEqual((result['kind'], result['series']), (None, []))

    def test_parse_cleveland_nowcast_rejects_month_cell_year_as_metric(self):
        # Regression: when a table omits the Month header cell (or shifts columns via colspan) and
        # metric cells are non-numeric ('N/A', '--'), parse_cleveland_nowcast must NOT extract
        # the year '2026' from 'Oct 2026' as an inflation nowcast value.
        malformed = '<table><tr><th>CPI</th><th>Core CPI</th></tr><tr><td>Oct 2026</td><td>N/A</td><td>--</td></tr></table>'
        with self.assertRaises(ValueError):
            li.parse_cleveland_nowcast(malformed)
        out = li.fetch_cleveland_nowcast(
            NOW,
            http_fn=lambda *a, **kw: malformed,
            cache_path=self.tmp_dir / 'clev_bad.json',
            allow_network=True,
        )
        self.assertFalse(out['available'])


if __name__ == '__main__':
    unittest.main()

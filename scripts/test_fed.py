"""Fed page arithmetic on fixed fixtures: no network."""
from datetime import datetime, timezone
import unittest
from unittest.mock import patch

import fed
from event_parsing import parse_fomc, parse_fomc_meetings

NOW = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)


def months(start_year, values, day='01'):
    return [(f'{start_year + i // 12}-{i % 12 + 1:02d}-{day}', v) for i, v in enumerate(values)]


def fixture():
    index = [100 * 1.0025 ** i for i in range(36)]     # ~3.0% a year
    return {
        'upper': [('2026-06-01', 4.5), ('2026-09-18', 4.5), ('2026-09-19', 4.25), ('2026-12-03', 4.25)],
        'lower': [('2026-06-01', 4.25), ('2026-09-19', 4.0), ('2026-12-03', 4.0)],
        'effr': [('2026-12-02', 4.12), ('2026-12-03', 4.11)],
        'iorb': [('2026-12-03', 4.15)],
        't3m': [('2026-12-03', 3.96)], 't1y': [('2026-12-03', 3.61)],
        'core_pce': months(2024, index), 'pce': months(2024, index),
        'unrate': months(2025, [4.0] * 12 + [4.4] * 10),
        'nrou': [('2026-07-01', 4.2), ('2026-10-01', 4.2), ('2027-01-01', 4.1)],   # CBO also publishes future quarters
        'sep_rate_lr': [('2026-09-17', 3.0)],
        'sep_rate': [('2026-01-01', 3.9), ('2027-01-01', 3.4), ('2028-01-01', 3.1)],
        'assets': [('2026-11-25', 6_600_000.0), ('2026-12-02', 6_590_000.0)],
        'rrp': [('2026-12-02', 120.0), ('2026-12-03', 110.0)],
        'reserves': [('2026-12-02', 2_905_422.0)],   # WRESBAL is in $ millions
    }


class FedTests(unittest.TestCase):
    def test_policy_reads_the_range_and_its_last_change(self):
        p = fed.policy(fixture())
        self.assertEqual((p['lower'], p['upper'], p['mid'], p['effr']), (4.0, 4.25, 4.125, 4.11))
        self.assertEqual(p['lastChange'], {'date': '2026-09-19', 'change': -0.25, 'from': 4.5, 'to': 4.25})
        self.assertFalse(fed.policy({})['available'])

    def test_pricing_is_yield_minus_effective_rate(self):
        p = fed.pricing(fixture())
        self.assertEqual([(t['id'], t['spreadBp']) for t in p['tenors']], [('DTB3', -15), ('DGS1', -50)])
        self.assertEqual((p['implied12mBp'], p['implied12mCuts']), (-50, 2.0))

    def test_mandate_uses_year_over_year_and_ignores_future_natural_rate(self):
        m = fed.mandate(fixture(), '2026-12-04')
        self.assertAlmostEqual(m['corePce']['yoy'], (1.0025 ** 12 - 1) * 100, places=2)
        self.assertAlmostEqual(m['corePce']['gap'], m['corePce']['yoy'] - 2, places=3)
        self.assertEqual((m['unemployment']['rate'], m['unemployment']['natural'], m['unemployment']['gap']), (4.4, 4.2, 0.2))

    def test_rules_show_every_input(self):
        s = fixture()
        r = fed.rules(s, '2026-12-04', fed.policy(s))
        inputs = r['inputs']
        self.assertEqual((inputs['rStar'], inputs['natural'], inputs['unemployment']), (1.0, 4.2, 4.4))
        pi = inputs['inflation']
        gap = 2 * (4.2 - 4.4)
        taylor, balanced = r['rules']
        self.assertAlmostEqual(taylor['value'], round(1.0 + pi + 0.5 * (pi - 2) + 0.5 * gap, 2))
        self.assertAlmostEqual(balanced['value'], round(1.0 + pi + 0.5 * (pi - 2) + gap, 2))
        self.assertEqual(taylor['vsPolicyBp'], round((taylor['value'] - 4.125) * 100))
        no_sep = {k: v for k, v in s.items() if k != 'sep_rate_lr'}
        self.assertEqual(fed.rules(no_sep, '2026-12-04', fed.policy(no_sep))['inputs']['rStar'], fed.DEFAULT_R_STAR)

    def test_balance_sheet_is_in_billions(self):
        items = {i['id']: i for i in fed.balance(fixture())['items']}
        self.assertEqual(items['WALCL']['valueBn'], 6590.0)
        self.assertEqual(items['RRPONTSYD']['valueBn'], 110.0)
        self.assertEqual(items['WRESBAL']['valueBn'], 2905.4)

    def test_meetings_find_the_next_decision_and_projection_flag(self):
        schedule = [{'date': '2026-10-28', 'sep': False}, {'date': '2026-12-09', 'sep': True}, {'date': '2027-01-27', 'sep': False}]
        m = fed.meetings(schedule, '2026-12-04')
        self.assertEqual((m['next'], m['daysToNext'], m['last']['date']), ({'date': '2026-12-09', 'sep': True}, 5, '2026-10-28'))

    def test_fomc_calendar_marks_projection_meetings(self):
        html = '''<h4>2026 FOMC Meetings</h4>
          <div class="fomc-meeting__month"><strong>January</strong></div><div class="fomc-meeting__date">27-28</div>
          <div class="fomc-meeting__month"><strong>March</strong></div><div class="fomc-meeting__date">17-18*</div>
          <div class="fomc-meeting__month"><strong>Apr/May</strong></div><div class="fomc-meeting__date">30-1</div>
          <h4>2027 FOMC Meetings</h4>'''
        self.assertEqual(parse_fomc_meetings(html), [{'date': '2026-01-28', 'sep': False}, {'date': '2026-03-18', 'sep': True},
                                                     {'date': '2026-05-01', 'sep': False}])
        self.assertEqual(parse_fomc(html), ['2026-01-28', '2026-03-18', '2026-05-01'])

    def test_news_keeps_policy_releases_and_upcoming_fed_events(self):
        press = [{'title': 'Federal Reserve issues FOMC statement'}, {'title': 'Agencies announce enforcement action'}]
        events = [{'currency': 'USD', 'title': 'FOMC Meeting Minutes', 'date': '2026-12-10T19:00:00+00:00'},
                  {'currency': 'USD', 'title': 'CPI m/m', 'date': '2026-12-10T13:30:00+00:00'},
                  {'currency': 'USD', 'title': 'Fed Chair Powell Speaks', 'date': '2026-11-01T19:00:00+00:00'}]
        n = fed.news(press, [], events, NOW.isoformat())
        self.assertEqual([r['title'] for r in n['releases']], ['Federal Reserve issues FOMC statement'])
        self.assertEqual([e['title'] for e in n['upcoming']], ['FOMC Meeting Minutes'])

    def test_build_reports_missing_series_and_survives_empty_sources(self):
        out = fed.build(fixture(), [], [], [], [], None, NOW)
        self.assertIn('DGS2', out['missing'])
        self.assertFalse(out['meetings']['available'])
        self.assertFalse(out['gold']['available'])
        self.assertTrue(out['projections']['available'])
        self.assertEqual(out['projections']['years'], ['2026', '2027', '2028'])

    def test_fetch_rejects_offline_policy_series_instead_of_caching_seed_rates(self):
        stale = {
            'upper': [('2026-12-09', 4.0)],
            'lower': [('2026-12-09', 3.75)],
            'effr': [('2026-12-07', 3.89)],
            'iorb': [('2026-12-07', 3.9)],
        }

        def fake_fred(key):
            rows = stale.get(key) or [('2026-12-01', 1.0)]
            offline = {'offline': True, 'cachedAt': '2026-12-09T16:19:05+00:00', 'offlineReason': 'FRED CSV blocked'}
            return key, rows, offline if key in stale else None

        with patch.object(fed, '_fred', side_effect=fake_fred), \
             patch.object(fed, '_rss', return_value=[]), \
             patch.object(fed, '_reactions', return_value=None), \
             patch('fx_scorecards._get', return_value=''), \
             patch('calendar_events.read_json', return_value={}):
            with self.assertRaisesRegex(ValueError, 'policy'):
                fed.fetch()


if __name__ == '__main__':
    unittest.main()

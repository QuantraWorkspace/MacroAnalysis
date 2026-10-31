import unittest
from datetime import date
from event_reaction import (kind_of, parse_fomc, rule_dates, daily_moves, reaction_stats,
                            surprise_sign, build, parse_number)

FOMC_HTML = '''<h4>2025 FOMC Meetings</h4>
<div class="fomc-meeting__month col-xs-5"><strong>January</strong></div><div class="fomc-meeting__date col-xs-4">28-29</div>
<div class="fomc-meeting__month col-xs-5"><strong>Apr/May</strong></div><div class="fomc-meeting__date col-xs-4">30-1</div>
<h4>2024 FOMC Meetings</h4>
<div class="fomc-meeting__month col-xs-5"><strong>December</strong></div><div class="fomc-meeting__date col-xs-4">17-18*</div>'''


class EventReactionTests(unittest.TestCase):
    def test_kind_matching(self):
        self.assertEqual(kind_of('Non-Farm Employment Change'), 'nfp')
        self.assertEqual(kind_of('Core PCE Price Index m/m'), 'core_pce')
        self.assertEqual(kind_of('Core CPI m/m'), 'cpi')
        self.assertEqual(kind_of('Federal Funds Rate'), 'fomc')
        self.assertEqual(kind_of('ISM Services PMI'), 'ism_services')
        self.assertEqual(kind_of('Unemployment Claims'), 'claims')
        self.assertIsNone(kind_of('Crude Oil Inventories'))

    def test_fomc_parse_month_span(self):
        self.assertEqual(parse_fomc(FOMC_HTML), ['2024-12-18', '2025-01-29', '2025-05-01'])

    def test_rules(self):
        self.assertEqual(rule_dates('nfp', '2026-01-01', '2026-03-31'), ['2026-01-02', '2026-02-06', '2026-03-06'])
        self.assertEqual(rule_dates('ism', '2026-02-01', '2026-03-31'), ['2026-02-02', '2026-03-02'])
        self.assertEqual(rule_dates('claims', '2026-10-01', '2026-10-15'), ['2026-10-01', '2026-10-08', '2026-10-15'])
        self.assertEqual(rule_dates('cpi', '2026-01-01', '2026-12-31'), [])

    def test_surprise_and_numbers(self):
        self.assertEqual(parse_number('150K'), 150000)
        self.assertEqual(surprise_sign(dict(actual='0.4%', consensus='0.3%')), 1)
        self.assertEqual(surprise_sign(dict(actual='0.2%', consensus='0.3%')), -1)
        self.assertEqual(surprise_sign(dict(actual='0.3%', consensus='0.3%')), 0)
        self.assertIsNone(surprise_sign(dict(actual='0.3%', consensus='')))

    def test_reaction_stats(self):
        rows = [('2026-01-01', 100), ('2026-01-02', 102), ('2026-01-03', 101), ('2026-01-04', 101.505)]
        moves = daily_moves(rows)
        self.assertAlmostEqual(moves['2026-01-02'], 2.0)
        s = reaction_stats(['2026-01-02', '2026-01-04', '2026-02-01'], moves,
                           surprises={'2026-01-02': 1, '2026-01-04': -1})
        self.assertEqual(s['n'], 2)
        self.assertAlmostEqual(s['avgAbsMove'], 1.25, places=2)
        self.assertEqual(s['upShare'], 1.0)
        self.assertEqual(s['surpriseN'], 2)
        self.assertEqual(s['surpriseHits'], 1)

    def test_build_combines_rule_and_observed_dates(self):
        gold = [(f'2026-01-{d:02d}', 100 + d) for d in range(1, 31)]
        usd = [(f'2026-01-{d:02d}', 120 - d * 0.1) for d in range(1, 31)]
        history = {'x': dict(title='CPI m/m', dateET='2026-01-14', actual='0.5%', consensus='0.3%')}
        out = build(gold, usd, ['2026-01-28'], history, today=date(2026, 1, 31))['kinds']
        self.assertEqual(out['cpi']['dateSource'], 'observed')
        self.assertEqual(out['cpi']['usd']['surpriseN'], 1)
        self.assertEqual(out['cpi']['usd']['surpriseHits'], 0)   # USD fell on a hot CPI in this fixture
        self.assertEqual(out['cpi']['gold']['surpriseHits'], 0)  # gold rose on a hot print: miss for "hot = gold down"
        self.assertEqual(out['fomc']['gold']['n'], 1)
        self.assertEqual(out['nfp']['lastDates'], ['2026-01-02'])
        self.assertEqual(out['retail']['dateSource'], 'none')


if __name__ == '__main__':
    unittest.main()

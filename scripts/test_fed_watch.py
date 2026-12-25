"""FedWatch meeting odds from frozen CME settlements. No network."""
import unittest

import fed_watch


SEPT_2022 = {
    'tradeDate': '2022-09-20',
    'settlements': [
        {'month': 'SEP 22', 'settle': '97.4475'},
        {'month': 'OCT 22', 'settle': '96.9400'},
        {'month': 'NOV 22', 'settle': '96.8125'},
        {'month': 'DEC 22', 'settle': '96.5000'},
    ],
}


class FedWatchTests(unittest.TestCase):
    def test_parse_settlements_converts_price_to_implied_rate(self):
        rows = fed_watch.parse_settlements(SEPT_2022)
        self.assertEqual(rows[(2022, 9)], 2.5525)
        self.assertEqual(rows[(2022, 10)], 3.0600)

    def test_september_2022_matches_cme_worked_example(self):
        priced = fed_watch.price_meetings(
            fed_watch.parse_settlements(SEPT_2022),
            meetings=[{'date': '2022-09-21', 'sep': True}, {'date': '2022-11-02', 'sep': False}],
            target_lower=2.25,
            target_upper=2.50,
            asof='2022-09-20',
        )
        first = priced['meetings'][0]
        self.assertEqual(first['date'], '2022-09-21')
        by_move = {row['moveBp']: row['probability'] for row in first['outcomes']}
        self.assertAlmostEqual(by_move[50], 10.0, places=1)
        self.assertAlmostEqual(by_move[75], 90.0, places=1)
        self.assertAlmostEqual(first['hike'], 100.0, places=1)
        self.assertAlmostEqual(first['hold'], 0.0, places=1)
        self.assertAlmostEqual(first['ease'], 0.0, places=1)

    def test_next_meeting_ease_hold_hike_sum_to_100(self):
        priced = fed_watch.price_meetings(
            {(2026, 12): 4.07, (2027, 1): 4.17, (2027, 2): 4.20, (2027, 3): 4.22},
            meetings=[{'date': '2027-01-27', 'sep': False}],
            target_lower=4.00,
            target_upper=4.25,
            asof='2026-12-24',
        )
        nxt = priced['next']
        self.assertAlmostEqual(nxt['ease'] + nxt['hold'] + nxt['hike'], 100.0, places=5)
        self.assertTrue(priced['available'])

    def test_missing_settlements_are_unavailable(self):
        priced = fed_watch.price_meetings({}, meetings=[{'date': '2027-01-27'}], target_lower=4.0, target_upper=4.25, asof='2026-12-24')
        self.assertFalse(priced['available'])
        self.assertIn('settlement', priced['reason'].lower())


if __name__ == '__main__':
    unittest.main()

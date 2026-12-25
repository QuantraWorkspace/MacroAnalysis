"""FRED rows used by the Fed page and gold/liquidity feeds must use the official API."""
import unittest
from unittest.mock import patch

import series_util


class SeriesUtilFredTests(unittest.TestCase):
    def test_fred_rows_uses_official_api_when_csv_is_blocked(self):
        api_rows = [('2026-12-22', 4.14), ('2026-12-23', 4.25)]

        def csv_blocked(*_args, **_kwargs):
            raise OSError('FRED CSV blocked')

        with patch('live_data.fetch_fred', return_value={'rows': api_rows}) as fetch, \
             patch('fx_scorecards._get', side_effect=csv_blocked), \
             patch('feed_cache.with_cache', side_effect=lambda key, fetch_fn: (fetch_fn(), None)):
            rows, offline = series_util.fred_rows('DFEDTARU')

        self.assertEqual(rows, api_rows)
        self.assertIsNone(offline)
        fetch.assert_called_once_with('DFEDTARU', min_rows=1, keep_future=True)

    def test_short_sep_series_are_accepted(self):
        rows = [('2026-01-01', 3.9), ('2027-01-01', 3.4), ('2028-01-01', 3.1)]
        with patch('live_data.fetch_fred', return_value={'rows': rows}) as fetch, \
             patch('feed_cache.with_cache', side_effect=lambda key, fetch_fn: (fetch_fn(), None)):
            got, offline = series_util.fred_rows('FEDTARMD')
        self.assertEqual(got, rows)
        self.assertIsNone(offline)
        fetch.assert_called_once_with('FEDTARMD', min_rows=1, keep_future=True)


if __name__ == '__main__':
    unittest.main()

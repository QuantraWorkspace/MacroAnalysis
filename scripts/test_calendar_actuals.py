"""Checks for the no-key released-value reader; no network requests."""
from datetime import datetime, timezone
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

import calendar_actuals as actuals


class ActualsTests(unittest.TestCase):
    def setUp(self):
        self.week = '2026-10-11'
        self.now = datetime(2026, 10, 15, 10, tzinfo=timezone.utc)
        self.row = dict(id=148337, name='CPI m/m', currency='USD',
                        dateline=1791981000, date='Oct 14, 2026',
                        timeLabel='7:30pm', timeMasked=False,
                        actual='0.6%', forecast='0.6%', previous='0.4%',
                        revision='', leaked=False)

    def page(self, rows):
        days = json.dumps([{'date': 'untrusted local date', 'events': rows}])
        return '<html><script>window.calendarComponentStates[1] = {\ndays: ' + days + ', settings: {} }; </script></html>'

    def parse(self, rows):
        return actuals.parse_actuals(self.page(rows), self.week, self.now)

    def test_public_page_values_keep_timestamp_units_and_event_source(self):
        result = self.parse([self.row])[0]
        self.assertEqual(result['date'], '2026-10-14T12:30:00+00:00')
        self.assertEqual(result['actual'], '0.6%')
        self.assertEqual(result['title'], 'CPI m/m')
        self.assertEqual(result['providerEventId'], '148337')
        self.assertEqual(result['sourceUrl'], 'https://www.forexfactory.com/calendar?week=oct11.2026#detail=148337')

    def test_local_date_and_clock_labels_do_not_shift_release(self):
        rows = self.parse([{**self.row, 'date': 'Oct 15, 2026', 'timeLabel': '12:30am'}])
        self.assertEqual(rows[0]['date'], '2026-10-14T12:30:00+00:00')

    def test_zero_is_a_release_and_revision_is_preserved(self):
        row = self.parse([{**self.row, 'actual': 0, 'revision': '0.2%'}])[0]
        self.assertEqual(row['actual'], '0')
        self.assertEqual(row['revision'], '0.2%')
        self.assertEqual(self.parse([{**self.row, 'actual': '0.0%'}])[0]['actual'], '0.0%')

    def test_duplicates_collapse_and_conflicting_actuals_are_excluded(self):
        self.assertEqual(len(self.parse([self.row, self.row])), 1)
        self.assertEqual(self.parse([self.row, {**self.row, 'actual': '0.5%'}]), [])

    def test_future_leaked_tentative_and_foreign_rows_are_excluded(self):
        for change in ({'dateline': 1792067400}, {'leaked': True},
                       {'timeLabel': 'Tentative'}, {'timeLabel': 'All Day'},
                       {'timeMasked': True}, {'currency': 'CNY'}):
            with self.subTest(change=change):
                self.assertEqual(self.parse([{**self.row, **change}]), [])

    def test_g10_actuals_are_kept_with_their_currency(self):
        rows = self.parse([self.row, {**self.row, 'id': 148338, 'name': 'CPI m/m', 'currency': 'EUR', 'actual': '0.2%'}])
        self.assertEqual(sorted((row['currency'], row['actual']) for row in rows), [('EUR', '0.2%'), ('USD', '0.6%')])

    def test_other_week_cannot_be_attached_to_requested_schedule(self):
        with self.assertRaisesRegex(ValueError, 'requested calendar week'):
            self.parse([{**self.row, 'dateline': 1791376200}])
        self.assertEqual(len(self.parse([self.row, {**self.row, 'dateline': 1791376200}])), 1)

    def test_coverage_uses_new_york_date_at_week_boundary(self):
        saturday_et = int(datetime(2026, 10, 11, 2, tzinfo=timezone.utc).timestamp())
        self.assertEqual(len(self.parse([self.row, {**self.row, 'dateline': saturday_et}])), 1)

    def test_missing_empty_or_broken_schema_is_an_explicit_failure(self):
        for html in ('<html>Access denied</html>',
                     '<script>window.calendarComponentStates[1] = {days: []};</script>',
                     '<script>window.calendarComponentStates[1] = {days: {}};</script>',
                     '<script>window.calendarComponentStates[1] = {days: [{"events": null}]};</script>',
                     '<script>window.calendarComponentStates[1] = {days: [broken]};</script>'):
            with self.subTest(html=html), self.assertRaises(ValueError):
                actuals.parse_actuals(html, self.week, self.now)

    def test_only_json_is_parsed_and_html_actuals_are_ignored(self):
        html = self.page([self.row]) + '<script>throw new Error("must not run");</script>'
        self.assertEqual(actuals.parse_actuals(html, self.week, self.now)[0]['actual'], '0.6%')
        self.assertEqual(self.parse([{**self.row, 'actual': '<img src=x onerror=alert(1)>'}]), [])
        fake_html = '<div>window.calendarComponentStates[1] = {days: []}</div>'
        with self.assertRaises(ValueError):
            actuals.parse_actuals(fake_html, self.week, self.now)

    def test_invalid_rows_and_non_numeric_actuals_do_not_become_releases(self):
        bad = [None, {}, {**self.row, 'actual': True}, {**self.row, 'actual': 'Pending'},
               {**self.row, 'actual': None}, {**self.row, 'dateline': True},
               {**self.row, 'id': '../bad'}, {**self.row, 'name': ''},
               {**self.row, 'dateline': 10 ** 100}, {**self.row, 'actual': float('nan')}]
        self.assertEqual(self.parse([self.row, *bad]), self.parse([self.row]))

    def test_naive_now_and_unsafe_week_arguments_are_rejected(self):
        with self.assertRaisesRegex(ValueError, 'timezone-aware'):
            actuals.parse_actuals(self.page([self.row]), self.week, datetime(2026, 10, 15))
        for value in ('oct11.2026&other=1', '../../bad', None):
            with self.assertRaisesRegex(ValueError, 'coverage date'):
                actuals.source_url(value)

    def test_fetch_uses_fixed_week_capped_read_and_no_retry(self):
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(inner, limit):
                self.assertEqual(limit, actuals.MAX_RESPONSE_BYTES + 1)
                return self.page([self.row]).encode()
        with patch.object(actuals, 'open_url', return_value=Response()) as fetch:
            rows = actuals.released_actuals(self.week, self.now)
            self.assertEqual(rows[0]['actual'], '0.6%')
            self.assertEqual(fetch.call_count, 1)
            self.assertEqual(fetch.call_args.args[0].full_url,
                             'https://www.forexfactory.com/calendar?week=oct11.2026')
            self.assertEqual(fetch.call_args.kwargs['timeout'], actuals.FETCH_TIMEOUT)

    def test_fetch_errors_are_clean_and_never_retried(self):
        for error in (URLError('sensitive upstream details'),
                      HTTPError('https://example.test', 403, 'blocked', {}, None)):
            with self.subTest(error=error), patch.object(actuals, 'open_url', side_effect=error) as fetch:
                with self.assertRaisesRegex(ValueError, '^The actual-value provider is unavailable'):
                    actuals.released_actuals(self.week, self.now)
                self.assertEqual(fetch.call_count, 1)

    def test_oversized_page_is_rejected_before_parsing(self):
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self, limit): return b'x' * limit
        with patch.object(actuals, 'open_url', return_value=Response()):
            with self.assertRaisesRegex(ValueError, 'too large'):
                actuals.released_actuals(self.week, self.now)


if __name__ == '__main__':
    unittest.main()

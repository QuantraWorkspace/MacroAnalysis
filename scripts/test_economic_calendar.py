"""Regression checks for schedule handling and grounded research (no paid requests)."""
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError
import economic_calendar as ec


class CalendarTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.cache = Path(self.temp.name)
        self.cache_patch = patch.object(ec, 'CACHE', self.cache)
        self.cache_patch.start()
        self.addCleanup(self.cache_patch.stop)
        self.now = datetime(2026, 9, 30, 7, tzinfo=timezone.utc)
        self.row = dict(title='Non-Farm Employment Change', country='USD', date='2026-10-02T08:30:00-04:00', impact='High', forecast='100K', previous='80K')
        self.event = ec.normalize([self.row])['events'][0]

    def schedule(self):
        return dict(events=[self.event], fetchedAt=self.now.isoformat(), stale=False)

    def test_normalization_filters_deduplicates_and_keeps_units(self):
        data = ec.normalize([self.row, self.row, {**self.row, 'country': 'EUR'}, {**self.row, 'date': 'TBD'}])
        self.assertEqual(len(data['events']), 1)
        self.assertEqual(data['events'][0]['date'], '2026-10-02T12:30:00+00:00')
        self.assertEqual(data['events'][0]['consensus'], '100K')
        self.assertEqual(data['coverageEnd'], '2026-10-03')
        self.assertTrue(data['events'][0]['timeKnown'])

    def test_tentative_event_and_winter_offset(self):
        event = ec.normalize([{**self.row, 'date': '2026-11-02T00:00:00-05:00'}])['events'][0]
        self.assertFalse(event['timeKnown'])
        self.assertEqual(ec.event_deadline(event).isoformat(), '2026-11-03T00:00:00-05:00')

    def test_cached_calendar_avoids_network(self):
        ec.atomic_json(self.cache / 'calendar.json', self.schedule())
        with patch.object(ec, 'utcnow', return_value=self.now), patch.object(ec, 'urlopen') as request:
            self.assertFalse(ec.calendar()['stale'])
            request.assert_not_called()

    def test_outage_returns_stale_schedule_without_inventing_dates(self):
        schedule = {**self.schedule(), 'fetchedAt': '2026-09-29T00:00:00+00:00'}
        ec.atomic_json(self.cache / 'calendar.json', schedule)
        with patch.object(ec, 'utcnow', return_value=self.now), patch.object(ec, 'urlopen', side_effect=URLError('offline')):
            result = ec.calendar()
            self.assertTrue(result['stale'])
            self.assertEqual(result['events'], schedule['events'])
        (self.cache / 'calendar.json').unlink()
        with patch.object(ec, 'urlopen', side_effect=URLError('offline')):
            with self.assertRaisesRegex(ValueError, 'unavailable'):
                ec.calendar()

    def test_citations_use_utf8_offsets_and_reject_unsafe_urls(self):
        text = '## Drivers\nInflation’s trend matters.\n'
        start = len('## Drivers\n'.encode())
        meta = {'groundingChunks': [{'web': {'uri': 'https://www.bls.gov/cpi/', 'title': 'BLS'}}, {'web': {'uri': 'javascript:alert(1)'}}],
                'groundingSupports': [{'segment': {'startIndex': start, 'endIndex': len(text.encode())}, 'groundingChunkIndices': [0, 1]}]}
        blocks, sources = ec.grounded_blocks(text, meta)
        self.assertEqual(blocks[1]['citations'], [1])
        self.assertEqual(len(sources), 1)
        self.assertEqual(blocks[0]['kind'], 'heading')

    def test_invalid_paths_rejected(self):
        with self.assertRaisesRegex(ValueError, 'Invalid'):
            ec.research_path('../../.env')

    def test_report_extracts_dynamic_sources(self):
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self): return json.dumps({'candidates': [{'finishReason': 'STOP', 'content': {'parts': [{'text': '## Analysis\nNon-Farm Payrolls projection based on BLS establishment survey.'}]}}]}).encode()
        with patch.object(ec, 'urlopen', return_value=Response()):
            res = ec.call_research(self.event, {}, {'key': 'test-only', 'model': 'test-model'}, self.now)
            self.assertTrue(len(res['sources']) > 0)

    def test_success_is_saved_and_reused_without_another_paid_request(self):
        report = {'blocks': [{'kind': 'paragraph', 'text': 'Evidence', 'citations': [1]}], 'sources': [{'id': 1, 'title': 'BLS', 'url': 'https://www.bls.gov/'}], 'searchQueries': ['payrolls'], 'model': 'test', 'searchSuggestionsHtml': ''}
        with patch.object(ec, 'calendar', return_value=self.schedule()), patch.object(ec, 'utcnow', return_value=self.now), patch.object(ec, 'stamp', return_value=self.now.isoformat()), patch.object(ec, 'config', return_value={'key': 'test-only', 'model': 'test'}), patch.object(ec, 'call_research', return_value=report) as request:
            saved = ec.research(self.event['id'], self.cache / 'data.json')
            self.assertEqual(saved['eventId'], self.event['id'])
            self.assertEqual(request.call_count, 1)


if __name__ == '__main__':
    unittest.main()

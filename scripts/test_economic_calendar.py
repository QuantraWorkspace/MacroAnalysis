"""Regression checks for schedule handling and grounded research (no paid requests)."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError
import economic_calendar as ec


class CalendarTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.cache = Path(self.temp.name)
        for target, kwargs in [('database.get_event_research', {'return_value': None}), ('database.save_event_research', {}), ('database.upsert_calendar_events', {}), ('accuracy.LEDGER', {'new': self.cache / 'accuracy.json'}),
                               ('leading_indicators.for_event', {'return_value': {'kind': 'payrolls', 'series': [], 'used': []}}),
                               ('gold_call._gold_candles', {'side_effect': AssertionError('no network in tests')})]:
            isolated = patch(target, **kwargs)
            isolated.start()
            self.addCleanup(isolated.stop)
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

    def test_normalization_preserves_zero_values(self):
        event = ec.normalize([{**self.row, 'actual': 0, 'forecast': 0, 'previous': 0}])['events'][0]
        self.assertEqual((event['actual'], event['consensus'], event['previous']), ('0', '0', '0'))

    def released_schedule(self):
        now = datetime(2026, 10, 2, 12, 31, tzinfo=timezone.utc)
        schedule = {**ec.normalize([self.row]), 'fetchedAt': now.isoformat(), 'stale': False}
        actual = {key: self.event[key] for key in ('title', 'currency', 'date')}
        actual.update(actual='99K', sourceUrl='https://www.forexfactory.com/calendar?week=sep27.2026', providerEventId='12345')
        return now, schedule, actual

    def test_actuals_refresh_independently_of_cached_schedule_and_score_provider_value(self):
        from accuracy import freeze, report
        now, schedule, actual = self.released_schedule()
        ec.atomic_json(self.cache / 'calendar.json', schedule)
        freeze(self.event, {'predictedValue': '100K'}, self.now.isoformat())
        with patch.object(ec, 'utcnow', return_value=now), patch.object(ec, 'open_url') as feed, patch('calendar_actuals.released_actuals', return_value=[actual]) as results:
            result = ec.calendar()
        feed.assert_not_called()
        results.assert_called_once_with('2026-09-27', now)
        self.assertEqual(result['events'][0]['actual'], '99K')
        self.assertEqual(result['events'][0]['actualSourceUrl'], actual['sourceUrl'])
        self.assertEqual(result['actualsStatus'], 'current')
        self.assertEqual(report()['events'][0]['actual'], '99K')
        self.assertEqual(report()['events'][0]['actualSource'], actual['sourceUrl'])
        self.assertEqual(ec.read_json(self.cache / 'calendar.json')['events'][0]['actual'], '99K')

    def test_actuals_cache_and_failure_backoff_do_not_erase_observed_results(self):
        now, schedule, actual = self.released_schedule()
        ec.atomic_json(self.cache / 'calendar.json', schedule)
        with patch.object(ec, 'utcnow', return_value=now), patch('calendar_actuals.released_actuals', return_value=[actual]):
            ec.calendar()
        with patch.object(ec, 'utcnow', return_value=now + timedelta(seconds=60)), patch('calendar_actuals.released_actuals') as request:
            self.assertEqual(ec.calendar()['events'][0]['actual'], '99K')
            request.assert_not_called()
        with patch.object(ec, 'utcnow', return_value=now + timedelta(seconds=120)), patch('calendar_actuals.released_actuals', side_effect=ValueError('offline')):
            result = ec.calendar()
            self.assertEqual(result['events'][0]['actual'], '99K')
            self.assertEqual(result['actualsStatus'], 'stale')
            self.assertTrue(result['actualsWarning'])
        with patch.object(ec, 'utcnow', return_value=now + timedelta(seconds=180)), patch('calendar_actuals.released_actuals') as request:
            self.assertEqual(ec.calendar()['actualsStatus'], 'stale')
            request.assert_not_called()
        # A subsequent page omitting a previously published result is not a new actual.
        with patch.object(ec, 'utcnow', return_value=now + timedelta(seconds=240)), patch('calendar_actuals.released_actuals', return_value=[]):
            result = ec.calendar()
            self.assertEqual(result['events'][0]['actual'], '99K')
            self.assertEqual(result['events'][0]['actualFetchedAt'], now.isoformat())

    def test_actuals_outage_does_not_break_schedule_or_claim_result(self):
        now, schedule, _ = self.released_schedule()
        ec.atomic_json(self.cache / 'calendar.json', schedule)
        with patch.object(ec, 'utcnow', return_value=now), patch('calendar_actuals.released_actuals', side_effect=ValueError('blocked')):
            result = ec.calendar()
        self.assertFalse(result['stale'])
        self.assertEqual(result['actualsStatus'], 'unavailable')
        self.assertIsNone(result['actualsFetchedAt'])
        self.assertEqual(result['events'][0]['actual'], '')

    def test_actuals_require_exact_event_and_timestamp_and_reject_future_result(self):
        now, schedule, actual = self.released_schedule()
        candidates = [{**actual, 'title': 'ADP Non-Farm Employment Change'},
                      {**actual, 'date': '2026-10-01T12:30:00+00:00'}]
        with patch('calendar_actuals.released_actuals', return_value=candidates):
            self.assertEqual(ec.with_actuals(schedule, now)['events'][0]['actual'], '')
        (self.cache / 'actuals.json').unlink()
        with patch('calendar_actuals.released_actuals', return_value=[actual]):
            result = ec.with_actuals(schedule, now - timedelta(minutes=2))
            self.assertEqual(result['events'][0]['actual'], '')

    def test_actuals_cache_cannot_cross_weeks(self):
        now, schedule, actual = self.released_schedule()
        ec.atomic_json(self.cache / 'actuals.json', dict(coverageStart='2026-09-20', checkedAt=now.isoformat(), values=[actual]))
        with patch('calendar_actuals.released_actuals', return_value=[]) as request:
            self.assertEqual(ec.with_actuals(schedule, now)['events'][0]['actual'], '')
            request.assert_called_once()

    def test_actuals_can_refresh_when_schedule_download_is_stale(self):
        now, schedule, actual = self.released_schedule()
        schedule['fetchedAt'] = (now - timedelta(hours=1)).isoformat()
        ec.atomic_json(self.cache / 'calendar.json', schedule)
        with patch.object(ec, 'utcnow', return_value=now), patch.object(ec, 'open_url', side_effect=URLError('feed offline')), patch('calendar_actuals.released_actuals', return_value=[actual]):
            result = ec.calendar()
        self.assertTrue(result['stale'])
        self.assertEqual(result['events'][0]['actual'], '99K')
        self.assertEqual(result['actualsStatus'], 'current')

    def test_tentative_event_and_winter_offset(self):
        event = ec.normalize([{**self.row, 'date': '2026-11-02T00:00:00-05:00'}])['events'][0]
        self.assertFalse(event['timeKnown'])
        self.assertEqual(ec.event_deadline(event).isoformat(), '2026-11-03T00:00:00-05:00')

    def test_cached_calendar_avoids_network(self):
        ec.atomic_json(self.cache / 'calendar.json', self.schedule())
        with patch.object(ec, 'utcnow', return_value=self.now), patch.object(ec, 'open_url') as request:
            self.assertFalse(ec.calendar()['stale'])
            request.assert_not_called()

    def test_outage_returns_stale_schedule_without_inventing_dates(self):
        schedule = {**self.schedule(), 'fetchedAt': '2026-09-29T00:00:00+00:00'}
        ec.atomic_json(self.cache / 'calendar.json', schedule)
        with patch.object(ec, 'utcnow', return_value=self.now), patch.object(ec, 'open_url', side_effect=URLError('offline')):
            result = ec.calendar()
            self.assertTrue(result['stale'])
            self.assertEqual(result['events'], schedule['events'])
        (self.cache / 'calendar.json').unlink()
        with patch.object(ec, 'open_url', side_effect=URLError('offline')):
            with self.assertRaisesRegex(ValueError, 'unavailable'):
                ec.calendar()

    def test_citations_use_utf8_offsets_and_reject_unsafe_urls(self):
        text = '## Drivers\nInflation’s trend matters.\n'
        start = len(b'## Drivers\n')
        meta = {'groundingChunks': [{'web': {'uri': 'https://www.bls.gov/cpi/', 'title': 'BLS'}}, {'web': {'uri': 'javascript:alert(1)'}}],
                'groundingSupports': [{'segment': {'startIndex': start, 'endIndex': len(text.encode())}, 'groundingChunkIndices': [0, 1]}]}
        blocks, sources = ec.grounded_blocks(text, meta)
        self.assertEqual(blocks[1]['citations'], [1])
        self.assertEqual(len(sources), 1)
        self.assertEqual(blocks[0]['kind'], 'heading')

    def test_grounding_ids_are_preserved_with_background_links(self):
        text = '## Drivers\nPayrolls reported by BLS.\nNo evidence for this claim.\n'
        start = len(b'## Drivers\n')
        end = start + len(b'Payrolls reported by BLS.\n')
        meta = {'groundingChunks': [{'web': {'uri': 'https://example.com/unused'}}, {'web': {'uri': 'https://www.bls.gov/news.release/empsit.nr0.htm', 'title': 'BLS release'}}],
                'groundingSupports': [{'segment': {'startIndex': start, 'endIndex': end}, 'groundingChunkIndices': [1]}]}
        evidence = ec.research_evidence(text, meta, self.event)
        self.assertEqual(evidence['sources'][0]['id'], 2)
        self.assertEqual(evidence['blocks'][1]['citations'], [2])
        self.assertEqual(evidence['blocks'][2]['citations'], [])
        self.assertEqual(evidence['groundingStatus'], 'grounded')

    def test_legacy_reports_cannot_claim_verified_citations(self):
        old = {'blocks': [{'kind': 'paragraph', 'text': 'Claim', 'citations': [1]}], 'sources': [{'id': 1, 'url': 'https://www.bls.gov/'}]}
        safe = ec.safe_saved_report(old)
        self.assertEqual(safe['blocks'][0]['citations'], [])
        self.assertEqual(safe['sources'], [])
        self.assertEqual(safe['backgroundSources'], old['sources'])
        self.assertEqual(safe['groundingStatus'], 'unverified')
        self.assertEqual(old['blocks'][0]['citations'], [1])

    def test_only_designated_prediction_field_is_scored(self):
        for value in ['1,000K', '$24.1B', '0.3%', 'Insufficient evidence']:
            blocks = [{'kind': 'heading', 'text': 'Exact prediction value'}, {'kind': 'paragraph', 'text': value}]
            self.assertEqual(ec.extract_exact_prediction('', blocks), value)
        self.assertIsNone(ec.extract_exact_prediction('Consensus forecast of 150K; range of 100K to 200K', []))

    def test_actual_value_rejects_missing_evidence_and_preserves_units(self):
        for value in ['Insufficient evidence (Exact post-release value unavailable)', 'N/A', 'Unavailable']:
            text = f'Official Actual Value: {value}'
            self.assertIsNone(ec.extract_actual_value(text, []))
            self.assertIsNone(ec.extract_actual_value('', [{'kind': 'paragraph', 'text': text}]))
        for value in ['1,000K', '$24.1B', '-0.3%', '99K']:
            self.assertEqual(ec.extract_actual_value(f'Official Actual Value: {value}', []), value)

    def test_invalid_paths_rejected(self):
        with self.assertRaisesRegex(ValueError, 'Invalid'):
            ec.research_path('../../.env')

    def test_report_extracts_dynamic_sources(self):
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self): return json.dumps({'candidates': [{'finishReason': 'STOP', 'content': {'parts': [{'text': '## Analysis\nNon-Farm Payrolls projection based on BLS establishment survey.'}]}}]}).encode()
        with patch.object(ec, 'open_url', return_value=Response()):
            res = ec.call_research(self.event, {}, {'key': 'test-only', 'model': 'test-model'}, self.now)
            self.assertEqual(res['sources'], [])
            self.assertTrue(len(res['backgroundSources']) > 0)
            self.assertEqual(res['groundingStatus'], 'unverified')
            self.assertTrue(all(not b['citations'] for b in res['blocks']))

    def test_research_freezes_prediction_but_not_ai_claimed_actual(self):
        from accuracy import report
        result = {'blocks': [{'kind': 'paragraph', 'text': 'Test'}], 'predictedValue': '100K', 'actualValue': '999K', 'evidenceVersion': 1, 'groundingStatus': 'unverified'}
        with patch.object(ec, 'calendar', return_value=self.schedule()), patch.object(ec, 'utcnow', return_value=self.now), patch.object(ec, 'stamp', return_value=self.now.isoformat()), patch.object(ec, 'config', return_value={'key': 'test-only'}), patch.object(ec, 'call_research', return_value=result):
            ec.research(self.event['id'], self.cache / 'data.json')
        row = report()['events'][0]
        self.assertEqual(row['prediction'], '100K')
        self.assertIsNone(row['actual'])
        self.assertEqual(report()['scored'], 0)

    def event_with(self, **changes):
        return ec.normalize([{**self.row, 'forecast': '137K', 'previous': '80K', **changes}])['events'][0]

    def test_research_request_never_contains_the_consensus(self):
        event = {**self.event_with(actual='999K'), 'actualSource': 'Provider', 'actualSourceUrl': 'https://example.test/released'}
        self.assertEqual(event['consensus'], '137K')
        sent = ec.blind_event(event)
        self.assertNotIn('consensus', sent)
        self.assertEqual([key for key in sent if key.startswith('actual')], [])
        self.assertEqual(event['consensus'], '137K')  # the caller's event is not changed
        prompt, contents = ec.build_research_request(event, {'note': 'local indicators'}, self.now)
        request = prompt + json.dumps(contents)
        self.assertNotIn('137K', request)
        self.assertNotIn('999K', request)
        self.assertNotIn('example.test/released', request)
        self.assertIn('80K', request)  # the previous reading is allowed input
        self.assertIn('market consensus is not provided', prompt)

    def test_research_prompt_has_no_bias_adjustment_or_trailing_history(self):
        prompt, _ = ec.build_research_request(self.event, {}, self.now)
        for phrase in ['Bias adjustment', 'FROZEN PREDICTIONS', 'trailing historical', 'Likely outcome vs consensus', 'Market Expectations']:
            self.assertNotIn(phrase, prompt)
        self.assertEqual(ec.PROMPT_VERSION, 3)

    def test_search_fallback_is_recorded(self):
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self): return json.dumps({'candidates': [{'finishReason': 'STOP', 'content': {'parts': [{'text': '## Analysis\nPayrolls projection.'}]}}]}).encode()
        settings = {'key': 'test-only', 'model': 'test-model'}
        with patch.object(ec, 'open_url', side_effect=[HTTPError('https://example.test', 429, 'quota', {}, None), Response()]) as request:
            fallback = ec.call_research(self.event, {}, settings, self.now)
        self.assertEqual(request.call_count, 2)
        self.assertIs(fallback['searchUsed'], False)
        with patch.object(ec, 'open_url', return_value=Response()):
            searched = ec.call_research(self.event, {}, settings, self.now)
        self.assertIs(searched['searchUsed'], True)
        self.assertEqual((fallback['promptVersion'], searched['promptVersion']), (3, 3))

    def _text_response(self):
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self): return json.dumps({'candidates': [{'finishReason': 'STOP', 'content': {'parts': [{'text': '## Analysis\nPayrolls projection.'}]}}]}).encode()
        return Response()

    def test_search_quota_refusal_is_named_in_the_report(self):
        quota = HTTPError('https://example.test', 429, 'quota', {}, None)
        with patch.object(ec, 'open_url', side_effect=[quota, self._text_response()]):
            res = ec.call_research(self.event, {}, {'key': 'test-only', 'model': 'test-model'}, self.now)
        self.assertEqual((res['searchUsed'], res['searchUnavailable']), (False, 'quota'))
        self.assertIn('no web search quota', res['evidenceWarning'])
        self.assertIn('billing', res['evidenceWarning'])

    def test_search_is_tried_with_every_key_before_answering_without_it(self):
        quota = HTTPError('https://example.test', 429, 'quota', {}, None)
        with patch.object(ec, 'open_url', side_effect=[quota, self._text_response()]) as request:
            res = ec.call_research(self.event, {}, {'key': 'a', 'keys': ['a', 'b'], 'model': 'test-model'}, self.now)
        self.assertEqual(request.call_count, 2)
        self.assertIn('tools', json.loads(request.call_args_list[1].args[0].data))   # second key, still with search
        self.assertIs(res['searchUsed'], True)

    def test_post_release_report_records_whether_search_ran(self):
        quota = HTTPError('https://example.test', 429, 'quota', {}, None)
        with patch.object(ec, 'open_url', side_effect=[quota, self._text_response()]):
            res = ec.call_post_release_research(self.event, None, {}, {'key': 'test-only', 'model': 'test-model'}, self.now)
        self.assertEqual((res['searchUsed'], res['searchUnavailable']), (False, 'quota'))
        self.assertIn('no web search quota', res['evidenceWarning'])

    def test_research_freezes_blind_prompt_version_and_search_flag(self):
        from accuracy import report
        result = {'blocks': [{'kind': 'paragraph', 'text': 'Test'}], 'predictedValue': '100K', 'evidenceVersion': 1, 'groundingStatus': 'unverified', 'promptVersion': 2, 'searchUsed': False}
        with patch.object(ec, 'calendar', return_value=self.schedule()), patch.object(ec, 'utcnow', return_value=self.now), patch.object(ec, 'stamp', return_value=self.now.isoformat()), patch.object(ec, 'config', return_value={'key': 'test-only'}), patch.object(ec, 'call_research', return_value=result):
            ec.research(self.event['id'], self.cache / 'data.json')
        row = report()['events'][0]
        self.assertEqual((row['promptVersion'], row['searchUsed'], row['previous'], row['cohort']), (2, False, '80K', 'blind-unverified'))

    def test_leading_indicators_reach_the_model_and_are_recorded_with_the_estimate(self):
        from accuracy import report
        inputs = {'kind': 'payrolls', 'series': [{'id': 'ADPMNUSNERSA', 'available': True, 'readings': [['2026-08-01', 1, 2]]}],
                  'used': ['ADPMNUSNERSA', 'ICSA']}
        seen = {}
        def research_call(event, context, settings, now):
            seen.update(context)
            return {'blocks': [{'kind': 'paragraph', 'text': 'Test'}], 'predictedValue': '120K', 'groundingStatus': 'unverified',
                    'promptVersion': 3, **ec.gold_fields(event, '120K', 'Bullish (Up)')}
        with patch('leading_indicators.for_event', return_value=inputs), patch.object(ec, 'calendar', return_value=self.schedule()), \
                patch.object(ec, 'utcnow', return_value=self.now), patch.object(ec, 'stamp', return_value=self.now.isoformat()), \
                patch.object(ec, 'config', return_value={'key': 'test-only'}), patch.object(ec, 'call_research', side_effect=research_call):
            saved = ec.research(self.event['id'], self.cache / 'data.json')
        self.assertEqual(seen['leadingIndicators'], inputs)
        self.assertEqual(saved['leadingInputs'], ['ADPMNUSNERSA', 'ICSA'])
        row = report()['events'][0]
        self.assertEqual((row['inputs'], row['cohort']), (['ADPMNUSNERSA', 'ICSA'], 'blind-inputs'))
        # Estimate 120K against a 100K consensus: a strong print, so the rule calls gold down.
        self.assertEqual((row['goldDirection'], row['goldBasis'], row['goldIfBelow']), ('Bearish (Down)', 'rule', 'Bullish (Up)'))

    def test_prompt_points_the_model_at_the_fetched_indicators(self):
        prompt, contents = ec.build_research_request(self.event, {'leadingIndicators': {'used': ['ICSA']}}, self.now)
        self.assertIn('localIndicators.leadingIndicators', prompt)
        self.assertIn('ICSA', json.dumps(contents))

    def test_gold_call_follows_the_estimate_against_the_consensus(self):
        payrolls = {'title': 'Non-Farm Employment Change', 'consensus': '100K'}
        above = ec.gold_fields(payrolls, '120K', 'Bullish (Up)')
        self.assertEqual((above['goldDirection'], above['goldLean'], above['modelGoldDirection']), ('Bearish (Down)', 'above', 'Bullish (Up)'))
        claims = ec.gold_fields({'title': 'Unemployment Claims', 'consensus': '220K'}, '235K', None)
        self.assertEqual(claims['goldDirection'], 'Bullish (Up)')  # more claims is the weak-economy reading
        flat = ec.gold_fields(payrolls, '100K', None)
        self.assertEqual(flat['goldDirection'], 'Neutral (Sideways)')
        no_consensus = ec.gold_fields({'title': 'Non-Farm Employment Change', 'consensus': ''}, '120K', 'Bearish (Down)')
        self.assertEqual((no_consensus['goldDirection'], no_consensus['goldBasis']), ('Bearish (Down)', 'model'))
        self.assertEqual(no_consensus['goldIfAbove'], 'Bearish (Down)')
        oil = ec.gold_fields({'title': 'Crude Oil Inventories', 'consensus': '-1.2M'}, '-2.0M', 'Bullish (Up)')
        self.assertEqual((oil['goldDirection'], oil['goldBasis']), ('Bullish (Up)', 'model'))
        self.assertNotIn('goldIfAbove', oil)

    def test_request_started_before_release_but_finished_after_is_not_scored(self):
        from accuracy import report
        result = {'blocks': [], 'predictedValue': '100K'}
        with patch.object(ec, 'calendar', return_value=self.schedule()), patch.object(ec, 'utcnow', return_value=self.now), patch.object(ec, 'stamp', return_value='2026-10-02T13:00:00+00:00'), patch.object(ec, 'config', return_value={'key': 'test-only'}), patch.object(ec, 'call_research', return_value=result):
            ec.research(self.event['id'], self.cache / 'data.json')
        self.assertEqual(report()['events'], [])

    def test_success_is_saved_and_reused_without_another_paid_request(self):
        report = {'blocks': [{'kind': 'paragraph', 'text': 'Evidence', 'citations': [1]}], 'sources': [{'id': 1, 'title': 'BLS', 'url': 'https://www.bls.gov/'}], 'searchQueries': ['payrolls'], 'model': 'test', 'searchSuggestionsHtml': ''}
        with patch.object(ec, 'calendar', return_value=self.schedule()), patch.object(ec, 'utcnow', return_value=self.now), patch.object(ec, 'stamp', return_value=self.now.isoformat()), patch.object(ec, 'config', return_value={'key': 'test-only', 'model': 'test'}), patch.object(ec, 'call_research', return_value=report) as request:
            saved = ec.research(self.event['id'], self.cache / 'data.json')
            self.assertEqual(saved['eventId'], self.event['id'])
            again = ec.research(self.event['id'], self.cache / 'data.json')
            self.assertEqual(again['eventId'], saved['eventId'])
            self.assertEqual(request.call_count, 1)


class CalendarDatabaseTests(unittest.TestCase):
    def test_result_arriving_after_insert_is_saved_and_blank_schedule_cannot_erase_it(self):
        from database import init_db, upsert_calendar_events, get_calendar_events
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'calendar.db'
            init_db(path)
            event = dict(id='a' * 24, title='CPI m/m', date='2026-10-14T12:30:00+00:00', actual='')
            upsert_calendar_events([event], db_path=path)
            upsert_calendar_events([{**event, 'actual': '0.6%'}], db_path=path)
            self.assertEqual(get_calendar_events(path)[0]['actual'], '0.6%')
            upsert_calendar_events([event], db_path=path)
            self.assertEqual(get_calendar_events(path)[0]['actual'], '0.6%')
            upsert_calendar_events([{**event, 'actual': '0.5%'}], db_path=path)
            self.assertEqual(get_calendar_events(path)[0]['actual'], '0.5%')


if __name__ == '__main__':
    unittest.main()

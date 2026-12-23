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
                               ('gold_call.SURPRISE_STORE', {'new': self.cache / 'surprises.json'}),
                               ('gold_call.CALENDAR_DIR', {'new': self.cache}),
                               ('gold_call._gold_candles', {'side_effect': AssertionError('no network in tests')})]:
            isolated = patch(target, **kwargs)
            isolated.start()
            self.addCleanup(isolated.stop)
        self.cache_patch = patch.object(ec, 'CACHE', self.cache)
        self.cache_patch.start()
        self.addCleanup(self.cache_patch.stop)
        # Unit tests exercise ForexFactory matching; FRED is covered in production + live checks.
        fred_patch = patch('fred_actuals.fill_missing_actuals', return_value=[])
        fred_patch.start()
        self.addCleanup(fred_patch.stop)
        self.now = datetime(2026, 9, 30, 7, tzinfo=timezone.utc)
        self.row = dict(title='Non-Farm Employment Change', country='USD', date='2026-10-02T08:30:00-04:00', impact='High', forecast='100K', previous='80K')
        self.event = ec.normalize([self.row])['events'][0]

    def schedule(self):
        return dict(events=[self.event], fetchedAt=self.now.isoformat(), stale=False,
                    currencies=['USD', 'EUR', 'GBP', 'JPY', 'AUD', 'CAD', 'CHF'])

    def test_normalization_filters_deduplicates_and_keeps_units(self):
        data = ec.normalize([
            self.row, self.row,
            {**self.row, 'country': 'EUR'},
            {**self.row, 'country': 'CNY', 'title': 'M2 Money Supply y/y'},
            {**self.row, 'date': 'TBD'},
        ])
        self.assertEqual(len(data['events']), 2)
        usd = next(event for event in data['events'] if event['currency'] == 'USD')
        eur = next(event for event in data['events'] if event['currency'] == 'EUR')
        self.assertEqual(usd['date'], '2026-10-02T12:30:00+00:00')
        self.assertEqual(usd['consensus'], '100K')
        self.assertEqual(usd['id'], self.event['id'], 'USD event IDs stay stable for saved research.')
        self.assertNotEqual(eur['id'], usd['id'], 'The same title and time in another currency must not collide.')
        self.assertEqual(data['coverageEnd'], '2026-10-03')
        self.assertTrue(usd['timeKnown'])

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
        with patch.object(ec, 'utcnow', return_value=now), \
             patch('calendar_actuals.released_actuals', side_effect=ValueError('blocked')), \
             patch('fred_actuals.fill_missing_actuals', return_value=[]):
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
        self.assertEqual(ec.PROMPT_VERSION, 5)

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
        self.assertEqual((fallback['promptVersion'], searched['promptVersion']), (5, 5))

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
        self.assertEqual((oil['goldDirection'], oil['goldBasis'], oil['modelGoldDirection']), ('Neutral (Sideways)', 'non-tier1', 'Bullish (Up)'))
        self.assertNotIn('goldIfAbove', oil)
        no_cons_cond = ec.gold_fields({'title': 'Non-Farm Employment Change', 'consensus': ''}, '120K', None)
        self.assertEqual((no_cons_cond['goldDirection'], no_cons_cond['goldBasis']), ('Neutral (Sideways)', 'no-consensus'))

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


class CalendarUpgradeAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.cache = Path(self.temp.name)
        for target, kwargs in [
            ('database.get_event_research', {'return_value': None}),
            ('database.save_event_research', {}),
            ('database.upsert_calendar_events', {}),
            ('accuracy.LEDGER', {'new': self.cache / 'accuracy.json'}),
            ('gold_call.SURPRISE_STORE', {'new': self.cache / 'surprises.json'}),
            ('gold_call.CALENDAR_DIR', {'new': self.cache}),
            ('gold_call._gold_candles', {'side_effect': AssertionError('no network in tests')}),
        ]:
            p = patch(target, **kwargs)
            p.start()
            self.addCleanup(p.stop)
        self.cache_patch = patch.object(ec, 'CACHE', self.cache)
        self.cache_patch.start()
        self.addCleanup(self.cache_patch.stop)
        self.now = datetime(2026, 9, 30, 7, tzinfo=timezone.utc)
        self.row = dict(title='Non-Farm Employment Change', country='USD', date='2026-10-02T08:30:00-04:00',
                        impact='High', forecast='100K', previous='80K')
        self.event = ec.normalize([self.row])['events'][0]

    def _json_resp(self, obj):
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self):
                return json.dumps({'candidates': [{'finishReason': 'STOP', 'content': {'parts': [{'text': json.dumps(obj)}]}}]}).encode()
        return Response()

    def _text_resp(self, text):
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self):
                return json.dumps({'candidates': [{'finishReason': 'STOP', 'content': {'parts': [{'text': text}]}}]}).encode()
        return Response()

    def test_resolve_source_url_word_boundaries_and_bug_fixes(self):
        # Word-boundary regex: 'eta' must NOT match 'monetary' or 'retail'.
        self.assertEqual(ec.resolve_source_url('Monetary', 'Retail report', {}), 'https://fred.stlouisfed.org/')
        self.assertEqual(ec.resolve_source_url('DOL ETA', 'Weekly UI claims', {}), 'https://www.dol.gov/ui/data.pdf')
        self.assertEqual(ec.resolve_source_url('S&P Global', 'US PMI', {}),
                         'https://www.spglobal.com/marketintelligence/en/mi/products/pmi.html')

        # Line 410 f-string formatting on CPI authoritative source.
        cpi_sources = ec.get_authoritative_sources_for_event({'title': 'CPI m/m'})
        self.assertIn('CPI m/m', cpi_sources[0]['title'])
        self.assertNotIn('{event_name}', cpi_sources[0]['title'])

        # Dead code removal in extract_prediction_outcome preserves clean None / truncated extraction.
        self.assertEqual(ec.extract_prediction_outcome('Prediction Outcome: Missed by +5K', []), 'Missed by +5K')
        self.assertIsNone(ec.extract_prediction_outcome('No outcome section here.', []))

    def test_post_release_research_injects_verified_actual_and_realized_gold(self):
        released_ev = {
            **self.event,
            'actual': '155K',
            'actualSource': 'Forex Factory calendar',
            'actualSourceUrl': 'https://www.forexfactory.com/calendar?week=sep27.2026',
        }
        post_now = datetime(2026, 10, 2, 14, 0, tzinfo=timezone.utc)
        t0 = datetime(2026, 10, 2, 11, 30, tzinfo=timezone.utc)
        bars = [{'time': (t0 + timedelta(minutes=15 * i)).isoformat(), 'close': c}
                for i, c in enumerate([2000, 2000, 2000, 2000, 1996, 1994, 1992, 1990, 1989])]
        captured = []

        def fake_open(req, timeout=None):
            captured.append(json.loads(req.data))
            return self._text_resp(
                '## Actual released value vs prediction\n'
                '- **Official Actual Value**: 155K\n'
                '- **Prediction Outcome**: Missed by +55K\n'
                '## Why the prediction was wrong (or right)\nStronger government hiring.\n'
            )

        with patch('gold_call._gold_candles', return_value=bars), patch.object(ec, 'open_url', side_effect=fake_open):
            res = ec.call_post_release_research(
                released_ev, {'predictedValue': '100K', 'goldDirection': 'Bullish (Up)'}, {},
                {'key': 'test-only', 'model': 'gemini-2.5-flash'}, post_now,
            )

        self.assertEqual(len(captured), 1)
        sys_txt = captured[0]['systemInstruction']['parts'][0]['text']
        usr_payload = json.loads(captured[0]['contents'][0]['parts'][0]['text'])
        self.assertIn("Verified Calendar Actual: '155K'", sys_txt)
        self.assertIn('Realized XAU/USD Post-Release Moves:', sys_txt)
        self.assertEqual(usr_payload['verifiedActual'], '155K')
        self.assertEqual(usr_payload['realizedGoldMoves']['15m']['pct'], -0.2)
        self.assertEqual(usr_payload['realizedGoldMoves']['60m']['pct'], -0.5)
        self.assertEqual(res['verifiedActual'], '155K')
        self.assertEqual(res['realizedGoldMoves']['60m']['pct'], -0.5)

    def test_model_priority_temperature_schema_and_conditional_gold(self):
        import forecast
        self.assertLess(ec.RESEARCH_MODELS.index('gemini-2.5-flash'), ec.RESEARCH_MODELS.index('gemini-flash-lite-latest'))
        self.assertLess(ec.RESEARCH_MODELS.index('gemini-2.5-pro'), ec.RESEARCH_MODELS.index('gemini-flash-lite-latest'))

        # Verify forecast.call_gemini sends temperature=0.1 and prioritizes Flash/Pro models.
        f_seen = []
        f_ctx = {
            'generated_on': '2026-10-01', 'data_retrieved_at': '2026-10-01T00:00:00+00:00',
            'targets': [{'id': 'cpi', 'name': 'CPI', 'unit': '%', 'target_date': '2026-10-01',
                         'last_date': '2026-09-01', 'last_value': 2.5, 'persistence_baseline': 2.5,
                         'baseline_recent_mae': 0.1, 'baseline_test_count': 12,
                         'observations': [['2026-09-01', 2.5]], 'gaps_before': [], 'definition': 'YoY CPI'}],
            'excluded': [],
        }

        def fake_forecast_open(req, timeout=None):
            f_seen.append((req.full_url, json.loads(req.data)))
            return self._json_resp({
                'outlook': 'Steady near 2.5%.',
                'predictions': [{'id': 'cpi', 'target_date': '2026-10-01', 'estimate': 2.5, 'low': 2.3, 'high': 2.7,
                                 'reason': 'Anchored at 2.5%.', 'risk': 'Energy shocks.'}],
            })

        with patch.object(forecast, 'open_url', side_effect=fake_forecast_open), \
                patch('llm_client._cfg.LLM_STATE_FILE', self.cache / 'llm_state.json'), \
                patch('llm_client._cfg.LLM_MODELS_CACHE_FILE', self.cache / 'llm_models.json'):
            forecast.call_gemini(f_ctx, {'key': 'g1', 'keys': ['g1']})
        self.assertIn('gemini-2.5-flash', f_seen[0][0])
        self.assertAlmostEqual(f_seen[0][1]['generationConfig']['temperature'], 0.1)

        # Verify economic_calendar structured JSON schema, primary grounding, and conditional-only Gold prose.
        seen_bodies = []
        structured = {
            'abstain': False,
            'abstentionReason': '',
            'predictedValue': '135K',
            'unit': 'K',
            'rangeLow': 115.0,
            'rangeHigh': 155.0,
            'confidence': 'high',
            'drivers': ['ICSA BLS reference week fell -12K'],
            'risks': ['Potential seasonal distortion'],
            'qualitativeAdjustment': 0.0,
            'adjustmentRationale': '',
            'shockCategory': 'none',
            'sourcesAnalyzed': ['FRED · ICSA Initial Claims'],
            'componentBuildUp': 'Claims improvement supports +135K payrolls.',
            'likelyVsPrevious': 'Higher than 80K previous.',
            'usdTransmission': 'Firm payrolls support USD.',
            'goldConditional': {
                'ifAbove': 'Bearish (Down) via higher real yields',
                'ifBelow': 'Bullish (Up) via softer USD',
                'transmission': 'Payrolls surprises shift Fed rate expectations and real yields.',
            },
        }

        def fake_ec_open(req, timeout=None):
            seen_bodies.append(json.loads(req.data))
            return self._json_resp(structured)

        ctx = {'leadingIndicators': {'kind': 'payrolls', 'used': ['ICSA', 'ADPMNUSNERSA'], 'series': []}}
        with patch.object(ec, 'open_url', side_effect=fake_ec_open), \
                patch('llm_client._cfg.LLM_STATE_FILE', self.cache / 'llm_state2.json'), \
                patch('llm_client._cfg.LLM_MODELS_CACHE_FILE', self.cache / 'llm_models2.json'):
            res = ec.call_research(self.event, ctx, {'key': 'g1', 'keys': ['g1']}, self.now)

        gen_cfg = seen_bodies[0]['generationConfig']
        self.assertEqual(gen_cfg['responseMimeType'], 'application/json')
        self.assertEqual(gen_cfg['responseSchema'], ec.RESEARCH_RESPONSE_SCHEMA)
        self.assertTrue(0.0 <= gen_cfg['temperature'] <= 0.2)
        self.assertEqual((res['predictedValue'], res['unit'], res['rangeLow'], res['rangeHigh'], res['confidence']),
                         ('135K', 'K', 115.0, 155.0, 'medium'))
        self.assertTrue(res['primaryGrounded'])
        self.assertEqual(res['goldDirection'], 'Bearish (Down)')
        gold_block = next(
            b['text'] for i, b in enumerate(res['blocks'])
            if i > 0 and 'Gold direction' in res['blocks'][i - 1]['text']
        )
        self.assertIn('If above consensus ->', gold_block)
        self.assertIn('if below consensus ->', gold_block)

    def test_ensemble_median_selection_and_partial_failure_resilience(self):
        payloads = []
        for val in ('110K', '145K', '125K'):
            payloads.append({
                'abstain': False, 'predictedValue': val, 'unit': 'K', 'confidence': 'medium',
                'drivers': ['ICSA'], 'risks': ['Weather'], 'componentBuildUp': f'Est {val}',
                'goldConditional': {'ifAbove': 'Bearish', 'ifBelow': 'Bullish', 'transmission': 'Yields'},
            })
        resps = [self._json_resp(p) for p in payloads]
        with patch.object(ec, 'open_url', side_effect=resps), \
                patch('llm_client._cfg.LLM_STATE_FILE', self.cache / 'ens_state.json'):
            ens = ec.call_research(self.event, {'leadingIndicators': {'used': ['ICSA']}},
                                   {'key': 'g1', 'model': 'gemini-2.5-flash'}, self.now, ensemble_n=3)
        self.assertEqual(ens['predictedValue'], '125K')
        self.assertEqual(ens['ensembleCount'], 3)
        self.assertEqual(ens['ensembleValues'], [110.0, 125.0, 145.0])
        self.assertEqual(ens['ensembleSpread'], 35.0)

        # Partial failure (1 out of 3 raises) still succeeds with remaining 2 samples.
        resps2 = [self._json_resp(payloads[0]), URLError('transient'), self._json_resp(payloads[2])]
        with patch.object(ec, 'open_url', side_effect=resps2), \
                patch('llm_client._cfg.LLM_STATE_FILE', self.cache / 'ens_state2.json'):
            ens2 = ec.call_research(self.event, {'leadingIndicators': {'used': ['ICSA']}},
                                    {'key': 'g1', 'model': 'gemini-2.5-flash'}, self.now, ensemble_n=3)
        self.assertEqual(ens2['ensembleCount'], 2)
        self.assertIn(ens2['predictedValue'], ('110K', '125K'))

    def test_abstention_when_no_leading_inputs_and_no_search_and_freeze_rejects(self):
        from accuracy import freeze
        # Pre-call abstention when search=False and leadingIndicators is empty.
        with patch.object(ec, 'open_url', side_effect=AssertionError('must not call LLM when search=False & no inputs')):
            pre = ec.call_research(self.event, {'leadingIndicators': {'kind': None, 'used': []}},
                                   {'key': 'g1', 'search': False, 'model': 'gemini-2.5-flash'}, self.now)
        self.assertTrue(pre['abstained'])
        self.assertEqual(pre['predictedValue'], 'Insufficient evidence')
        self.assertEqual((pre['goldDirection'], pre['goldBasis']), ('Neutral (Sideways)', 'abstained'))
        self.assertFalse(freeze(self.event, pre, self.now.isoformat()))

        # Post-call abstention when search fails with 429 quota and leadingIndicators is empty.
        quota = HTTPError('https://example.test', 429, 'quota', {}, None)
        llm_reply = self._json_resp({
            'abstain': False, 'predictedValue': '120K', 'unit': 'K', 'confidence': 'medium',
            'drivers': ['Guess'], 'risks': ['No data'], 'componentBuildUp': 'No inputs.',
            'goldConditional': {'ifAbove': 'Bearish', 'ifBelow': 'Bullish', 'transmission': 'Yields'},
        })
        with patch.object(ec, 'open_url', side_effect=[quota, llm_reply]), \
                patch('llm_client._cfg.LLM_STATE_FILE', self.cache / 'abs_state.json'):
            post = ec.call_research(self.event, {'leadingIndicators': {'kind': 'payrolls', 'used': []}},
                                    {'key': 'g1', 'model': 'gemini-2.5-flash'}, self.now)
        self.assertTrue(post['abstained'])
        self.assertEqual(post['predictedValue'], 'Insufficient evidence')
        self.assertEqual((post['searchUsed'], post['searchUnavailable']), (False, 'quota'))
        self.assertIn('no web search quota', post['evidenceWarning'])
        self.assertFalse(freeze(self.event, post, self.now.isoformat()))

    def test_quant_nowcast_overlay_clamps_out_of_bounds_adjustment(self):
        quant = {
            'available': True, 'family': 'nfp', 'targetSeries': 'PAYEMS', 'pointEstimate': 140.0,
            'formatted': '140K', 'unit': 'K', 'rangeLow': 110.0, 'rangeHigh': 170.0, 'oosMae': 20.0,
            'modelType': 'ridge', 'drivers': [{'id': 'ICSA', 'contribution': 5.0}],
        }
        ctx = {'leadingIndicators': {'kind': 'payrolls', 'used': ['ICSA']}, 'quantNowcast': quant}

        # Documented strike shock asking for +80K must be clamped to OVERLAY_MAX_ADJ['payrolls'] = +25K -> 165K.
        reply = {
            'abstain': False, 'predictedValue': '220K', 'unit': 'K', 'confidence': 'medium',
            'drivers': ['ICSA'], 'risks': ['Strike distortion'],
            'qualitativeAdjustment': 80.0, 'adjustmentRationale': 'Major dockworker strike.',
            'shockCategory': 'strike', 'componentBuildUp': 'Baseline 140K + shock.',
            'goldConditional': {'ifAbove': 'Bearish', 'ifBelow': 'Bullish', 'transmission': 'Yields'},
        }
        with patch.object(ec, 'open_url', return_value=self._json_resp(reply)), \
                patch('llm_client._cfg.LLM_STATE_FILE', self.cache / 'ov_state.json'):
            res = ec.call_research(self.event, ctx, {'key': 'g1', 'model': 'gemini-2.5-flash'}, self.now)
        self.assertEqual((res['quantBaseline'], res['rawAdjustment'], res['appliedAdjustment']), (140.0, 80.0, 25.0))
        self.assertTrue(res['adjustmentClamped'])
        self.assertEqual(res['predictedValue'], '165K')

        # Undocumented shockCategory='none' forces appliedAdjustment=0.0 even if model proposes +15.
        reply_none = {**reply, 'qualitativeAdjustment': 15.0, 'shockCategory': 'none', 'adjustmentRationale': ''}
        with patch.object(ec, 'open_url', return_value=self._json_resp(reply_none)), \
                patch('llm_client._cfg.LLM_STATE_FILE', self.cache / 'ov_state2.json'):
            res_none = ec.call_research(self.event, ctx, {'key': 'g1', 'model': 'gemini-2.5-flash'}, self.now)
        self.assertEqual((res_none['appliedAdjustment'], res_none['predictedValue']), (0.0, '140K'))

    def test_bundle_joint_forecast_accounting_identity_and_single_gold_call(self):
        from accuracy import report
        ts = '2026-10-14T08:30:00-04:00'
        rows = [
            {'title': 'CPI m/m', 'country': 'USD', 'date': ts, 'impact': 'High', 'forecast': '0.2%', 'previous': '0.2%'},
            {'title': 'CPI y/y', 'country': 'USD', 'date': ts, 'impact': 'High', 'forecast': '2.5%', 'previous': '2.5%'},
            {'title': 'Core CPI m/m', 'country': 'USD', 'date': ts, 'impact': 'High', 'forecast': '0.2%', 'previous': '0.3%'},
            {'title': 'Core CPI y/y', 'country': 'USD', 'date': ts, 'impact': 'High', 'forecast': '3.0%', 'previous': '3.1%'},
        ]
        events = ec.normalize(rows)['events']
        bundle = ec.bundle_events_for_timestamp(events, events[0])
        self.assertEqual(len(bundle), 4)
        schedule = {'events': events, 'fetchedAt': self.now.isoformat(), 'stale': False}

        # Historical index levels: 2025-09 = 300.0, 2026-08 = 307.0 -> 0.4% MoM implies (307*1.004/300 - 1)*100 = 2.7% YoY.
        cpi_levels = [['2025-09-01', 300.0], ['2026-08-01', 307.0]]
        core_levels = [['2025-09-01', 310.0], ['2026-08-01', 318.0]]  # 0.4% MoM -> (318*1.004/310 - 1)*100 = 3.0% YoY

        def fake_cached_rows(sid, now):
            if sid == 'CPIAUCSL':
                return cpi_levels, self.now.isoformat(), False
            if sid == 'CPILFESL':
                return core_levels, self.now.isoformat(), False
            raise ValueError('not cached')

        by_title = {e['title']: e['id'] for e in events}
        joint_reply = {
            'items': [
                {'eventId': by_title['CPI m/m'], 'title': 'CPI m/m', 'abstain': False, 'predictedValue': '0.4%', 'unit': '%',
                 'confidence': 'high', 'drivers': ['Shelter'], 'risks': ['Gasoline'], 'componentBuildUp': '0.4% MoM'},
                # Intentionally inconsistent CPI y/y ('3.4%' vs implied '2.7%') so accounting enforcement adjusts it:
                {'eventId': by_title['CPI y/y'], 'title': 'CPI y/y', 'abstain': False, 'predictedValue': '3.4%', 'unit': '%',
                 'confidence': 'high', 'drivers': ['Base effects'], 'risks': ['Revisions'], 'componentBuildUp': '3.4% YoY'},
                {'eventId': by_title['Core CPI m/m'], 'title': 'Core CPI m/m', 'abstain': False, 'predictedValue': '0.4%', 'unit': '%',
                 'confidence': 'high', 'drivers': ['Shelter'], 'risks': ['Used cars'], 'componentBuildUp': '0.4% Core MoM'},
                {'eventId': by_title['Core CPI y/y'], 'title': 'Core CPI y/y', 'abstain': False, 'predictedValue': '3.0%', 'unit': '%',
                 'confidence': 'high', 'drivers': ['Core trend'], 'risks': ['Services'], 'componentBuildUp': '3.0% Core YoY'},
            ],
            'accountingCheck': 'CPI y/y aligned to MoM + trailing 11m index.',
            'goldConditional': {'ifAbove': 'Bearish (Down)', 'ifBelow': 'Bullish (Up)', 'transmission': 'Real yields'},
        }

        def fake_for_event(ev, now):
            return {
                'kind': 'cpi',
                'referencePeriod': {'period': '2026-09', 'endMonth': '2026-09', 'isQuarterly': False, 'isWeekly': False},
                'series': [],
                'used': ['CPIAUCSL', 'CPILFESL'],
            }

        open_calls = []
        def fake_open(req, timeout=None):
            open_calls.append(req.full_url)
            return self._json_resp(joint_reply)

        with patch('leading_indicators.for_event', side_effect=fake_for_event), \
                patch('leading_indicators.cached_rows', side_effect=fake_cached_rows), \
                patch.object(ec, 'calendar', return_value=schedule), \
                patch.object(ec, 'utcnow', return_value=self.now), \
                patch.object(ec, 'stamp', return_value=self.now.isoformat()), \
                patch.object(ec, 'config', return_value={'key': 'g1', 'keys': ['g1'], 'model': 'gemini-2.5-flash'}), \
                patch.object(ec, 'open_url', side_effect=fake_open), \
                patch('llm_client._cfg.LLM_STATE_FILE', self.cache / 'bnd_state.json'):
            out = ec.research(by_title['CPI m/m'], self.cache / 'data.json')

        self.assertEqual(len(open_calls), 1)  # Single joint LLM call for all 4 simultaneous releases!
        cpi_yoy_saved = ec.saved_report(by_title['CPI y/y'])
        self.assertEqual(cpi_yoy_saved['predictedValue'], '2.7%')
        self.assertEqual(cpi_yoy_saved['accountingAdjustedFrom'], '3.4%')
        self.assertTrue(cpi_yoy_saved['accountingIdentityChecked'])

        primary_id = by_title['Core CPI m/m']
        self.assertEqual(out['bundlePrimaryEventId'], primary_id)
        self.assertEqual(out['goldBasis'], 'bundle-sibling')
        self.assertEqual(out['goldDirection'], 'Neutral (Sideways)')

        primary_saved = ec.saved_report(primary_id)
        self.assertEqual(primary_saved['goldBasis'], 'bundle-composite')
        self.assertEqual(primary_saved['goldDirection'], 'Bearish (Down)')

        # Second research() call for a sibling returns saved report without another LLM call.
        with patch.object(ec, 'calendar', return_value=schedule), \
                patch.object(ec, 'utcnow', return_value=self.now), \
                patch.object(ec, 'open_url', side_effect=AssertionError('sibling should be cached')):
            sib_out = ec.research(by_title['Core CPI m/m'], self.cache / 'data.json')
        self.assertEqual(sib_out['goldBasis'], 'bundle-composite')
        self.assertEqual(len(report()['events']), 4)

    def test_frozen_lookup_preserves_frozen_prediction_alongside_rerun(self):
        from accuracy import freeze
        freeze(self.event, {'predictedValue': '110K', 'promptVersion': 4, 'goldDirection': 'Neutral (Sideways)'},
               self.now.isoformat())
        rerun = {
            'blocks': [{'kind': 'heading', 'text': 'Exact prediction value', 'citations': []},
                       {'kind': 'paragraph', 'text': '135K', 'citations': []}],
            'sources': [], 'backgroundSources': [], 'evidenceVersion': 1, 'groundingStatus': 'unverified',
            'predictedValue': '135K', 'generatedAt': (self.now + timedelta(hours=1)).isoformat(),
        }
        ec.research_path(self.event['id']).parent.mkdir(parents=True, exist_ok=True)
        ec.atomic_json(ec.research_path(self.event['id']), rerun)
        loaded = ec.saved_report(self.event['id'])
        self.assertEqual(loaded['predictedValue'], '135K')
        self.assertEqual(loaded['frozenPrediction'], '110K')
        self.assertEqual(loaded['frozenPredictedAt'], self.now.isoformat())
        self.assertIsNotNone(loaded['hoursBeforeRelease'])

    def test_blind_event_strips_forecast_and_nested_consensus_or_actual(self):
        leaky = {
            **self.event,
            'forecast': '137K',
            'actual': '155K',
            'actualValue': '155K',
            'meta': {
                'consensus': '137K',
                'forecast': '137K',
                'actual': '155K',
                'actualValue': '155K',
                'provider': 'ff',
            },
            'items': [{'consensus': '137K', 'label': 'headline'}],
        }
        blinded = ec.blind_event(leaky)
        serialized = json.dumps(blinded)
        self.assertNotIn('forecast', blinded)
        self.assertNotIn('137K', serialized)
        self.assertNotIn('155K', serialized)
        self.assertEqual(blinded['meta'], {'provider': 'ff'})
        self.assertEqual(blinded['items'], [{'label': 'headline'}])

    def test_parse_schedule_matches_normalize_event_id(self):
        import calendar_actuals as ca
        norm = ec.normalize([{
            'title': 'CPI m/m', 'country': 'USD', 'date': '2026-10-02T08:30:00-04:00',
            'impact': 'High', 'forecast': '0.2%', 'previous': '0.3%', 'actual': '',
        }])['events'][0]
        dateline = int(datetime.fromisoformat('2026-10-02T08:30:00-04:00').timestamp())
        days_json = json.dumps([{'events': [{
            'id': 12345, 'name': 'CPI m/m', 'currency': 'USD', 'dateline': dateline,
            'timeLabel': '8:30am', 'timeMasked': False, 'impactName': 'high',
            'forecast': '0.2%', 'previous': '0.3%', 'actual': '',
        }]}])
        html = f'<script>window.calendarComponentStates[1] = {{days: {days_json}}};</script>'
        parsed = ca.parse_schedule(html, '2026-09-27')['events'][0]
        self.assertEqual(parsed['id'], norm['id'])
        self.assertEqual(parsed['date'], norm['date'])
        self.assertEqual(parsed['consensus'], '0.2%')
        self.assertEqual(parsed['impact'], 'High')
        self.assertTrue(parsed['timeKnown'])

    def test_rate_limited_feed_falls_back_to_public_calendar_page_and_sets_backoff(self):
        from urllib.error import HTTPError
        import io
        now = datetime(2026, 10, 1, 14, 0, tzinfo=timezone.utc)
        dateline = int(datetime(2026, 10, 2, 12, 30, tzinfo=timezone.utc).timestamp())
        days_json = json.dumps([{'events': [{
            'id': 999, 'name': 'Non-Farm Employment Change', 'currency': 'USD', 'dateline': dateline,
            'timeLabel': '8:30am', 'timeMasked': False, 'impactName': 'high',
            'forecast': '150K', 'previous': '140K', 'actual': '',
        }]}])
        html = f'<script>window.calendarComponentStates[1] = {{days: {days_json}}};</script>'
        calls = []

        class _Resp:
            def __init__(self, payload):
                self._payload = payload.encode('utf-8')
            def read(self, _n=-1):
                return self._payload
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False

        def fake_open(req, timeout=15):
            calls.append(req.full_url)
            if 'faireconomy' in req.full_url:
                raise HTTPError(req.full_url, 429, 'Too Many Requests', {'Retry-After': '600'}, io.BytesIO(b''))
            return _Resp(html)

        with patch.object(ec, 'utcnow', return_value=now), patch.object(ec, 'open_url', side_effect=fake_open):
            res = ec.calendar()
        self.assertFalse(res['stale'])
        self.assertEqual(len(res['events']), 1)
        self.assertEqual(res['events'][0]['title'], 'Non-Farm Employment Change')
        self.assertIn('forexfactory.com/calendar?week=', res['feedUrl'])
        self.assertTrue((self.cache / 'feed-backoff.json').exists())
        self.assertEqual(len(calls), 2)
        # During backoff, expiring calendar.json skips faireconomy and goes straight to the public page.
        ec.atomic_json(self.cache / 'calendar.json', {**res, 'fetchedAt': (now - timedelta(hours=1)).isoformat()})
        with patch.object(ec, 'utcnow', return_value=now + timedelta(minutes=2)), patch.object(ec, 'open_url', side_effect=fake_open):
            res2 = ec.calendar()
        self.assertFalse(res2['stale'])
        self.assertEqual(len(calls), 3)
        self.assertNotIn('faireconomy', calls[-1])

    def test_local_crawl_grounds_pre_release_research_without_google_search(self):
        from accuracy import report
        crawled = {
            'crawledAt': self.now.isoformat(timespec='seconds'),
            'blind': True,
            'kind': 'payrolls',
            'errors': [],
            'filteredOutCount': 1,
            'docs': [
                {
                    'id': 1, 'tag': 'C1', 'agency': 'Institute for Supply Management',
                    'title': 'ISM Report On Business',
                    'url': 'https://www.ismworld.org/supply-management-news-and-reports/reports/ism-report-on-business/',
                    'published': '2026-09-29', 'kind': 'official_page',
                    'excerpt': 'ISM Manufacturing Employment index rose to 51.2 in September as factory hiring stabilized.',
                    'evidence': 'crawled source',
                },
                {
                    'id': 2, 'tag': 'C2', 'agency': 'Reuters',
                    'title': 'US auto plant rehiring lifts Midwest payroll momentum',
                    'url': 'https://news.google.com/rss/articles/reuters-auto-hiring',
                    'published': '2026-09-29', 'kind': 'news_headline',
                    'excerpt': 'Reuters headline (2026-09-29): US auto plant rehiring lifts Midwest payroll momentum.',
                    'evidence': 'crawled source',
                },
            ],
        }
        llm_reply = {
            'abstain': False, 'predictedValue': '125K', 'unit': 'K', 'rangeLow': 95.0, 'rangeHigh': 155.0,
            'confidence': 'medium',
            'citedSources': [1, 2],
            'sourcesAnalyzed': ['ISM Manufacturing Employment Index at 51.2 [1]', 'Midwest auto plant rehiring report [2]'],
            'drivers': ['ISM Manufacturing Employment index rose to 51.2 [1]', 'Midwest auto plant rehiring boosted factory payrolls [2]'],
            'risks': ['Potential benchmark revision risk in private services.'],
            'componentBuildUp': 'Starting from previous 80K, ISM employment at 51.2 [1] and Midwest auto plant rehiring [2] point to 125K.',
            'likelyVsPrevious': 'Higher than prior 80K reading.',
            'usdTransmission': 'Firmer payrolls lift front-end Treasury yields and USD.',
            'goldConditional': {'ifAbove': 'Bearish (Down)', 'ifBelow': 'Bullish (Up)', 'transmission': 'Higher real yields weigh on XAU/USD.'},
        }
        sent_bodies = []

        def fake_open(req, timeout=None):
            sent_bodies.append(json.loads(req.data.decode('utf-8')))
            return self._json_resp(llm_reply)

        schedule = {'events': [self.event], 'fetchedAt': self.now.isoformat(), 'stale': False}
        with patch('event_crawler.crawl_for_event', return_value=crawled), \
                patch('leading_indicators.for_event', return_value={'kind': 'payrolls', 'series': [], 'used': ['ICSA']}), \
                patch.object(ec, 'calendar', return_value=schedule), \
                patch.object(ec, 'utcnow', return_value=self.now), \
                patch.object(ec, 'stamp', return_value=self.now.isoformat()), \
                patch.object(ec, 'config', return_value={'key': 'g1', 'keys': ['g1'], 'model': 'gemini-2.5-flash'}), \
                patch.object(ec, 'open_url', side_effect=fake_open), \
                patch.object(ec, 'RESEARCH_ENSEMBLE_N', 1), \
                patch('llm_client._cfg.LLM_STATE_FILE', self.cache / 'crawl_pre_state.json'):
            res = ec.research(self.event['id'], self.cache / 'data.json')

        # Google Search tool must NOT be sent when local crawled sources are present (avoids 429 quota errors).
        self.assertEqual(len(sent_bodies), 1)
        self.assertNotIn('tools', sent_bodies[0])
        user_text = sent_bodies[0]['contents'][0]['parts'][0]['text']
        self.assertIn('crawledSources', user_text)
        self.assertNotIn('100K', user_text)  # Still strictly blind to consensus!

        self.assertTrue(res['crawlUsed'])
        self.assertEqual(res['crawledCount'], 2)
        self.assertFalse(res['searchUsed'])
        self.assertIsNone(res['searchUnavailable'])
        self.assertEqual(res['groundingStatus'], 'grounded')
        self.assertIsNone(res['evidenceWarning'])
        self.assertEqual(len(res['sources']), 2)
        self.assertTrue(all(s['evidence'] == 'crawled source' for s in res['sources']))
        self.assertGreaterEqual(res['check']['checked'], 2)

        row = report()['events'][0]
        self.assertTrue(row['crawlUsed'])
        self.assertEqual(row['cohort'], 'blind-grounded')

    def test_local_crawl_grounds_post_release_postmortem_without_google_search(self):
        past_now = datetime(2026, 10, 2, 13, 30, tzinfo=timezone.utc)
        released_event = {**self.event, 'actual': '142K', 'actualSource': 'Forex Factory'}
        schedule = {'events': [released_event], 'fetchedAt': past_now.isoformat(), 'stale': False}
        crawled = {
            'crawledAt': past_now.isoformat(timespec='seconds'),
            'blind': False,
            'kind': 'payrolls',
            'errors': [],
            'filteredOutCount': 0,
            'docs': [{
                'id': 1, 'tag': 'C1', 'agency': 'Reuters',
                'title': 'US payrolls rose 142K in September as gold fell 0.8%',
                'url': 'https://news.google.com/rss/articles/reuters-nfp-post',
                'published': '2026-10-02', 'kind': 'news_headline',
                'excerpt': 'Reuters headline (2026-10-02): US payrolls rose 142K in September as gold fell 0.8% and 10-year yields climbed.',
                'evidence': 'crawled source',
            }],
        }
        md_reply = (
            '## Actual released value vs prediction\n'
            '- **Official Actual Value**: 142K\n'
            '- **Prediction Outcome**: Missed by +42K\n\n'
            '## Why the prediction was wrong (or right)\n'
            'US payrolls rose 142K in September [1], stronger than expected due to private services hiring.\n\n'
            '## Realized Gold and USD market reaction\n'
            'Gold fell 0.8% as 10-year yields climbed following the 142K payrolls release [1].\n'
        )
        sent_bodies = []

        def fake_open(req, timeout=None):
            sent_bodies.append(json.loads(req.data.decode('utf-8')))
            return self._text_resp(md_reply)

        with patch('event_crawler.crawl_for_event', return_value=crawled), \
                patch.object(ec, 'calendar', return_value=schedule), \
                patch.object(ec, 'utcnow', return_value=past_now), \
                patch.object(ec, 'stamp', return_value=past_now.isoformat()), \
                patch.object(ec, 'config', return_value={'key': 'g1', 'keys': ['g1'], 'model': 'gemini-2.5-flash'}), \
                patch.object(ec, 'open_url', side_effect=fake_open), \
                patch('llm_client._cfg.LLM_STATE_FILE', self.cache / 'crawl_post_state.json'):
            res = ec.research(self.event['id'], self.cache / 'data.json')

        self.assertEqual(len(sent_bodies), 1)
        self.assertNotIn('tools', sent_bodies[0])
        self.assertTrue(res['isPostRelease'])
        self.assertTrue(res['crawlUsed'])
        self.assertEqual(res['groundingStatus'], 'grounded')
        self.assertIsNone(res['evidenceWarning'])
        self.assertEqual(res['sources'][0]['evidence'], 'crawled source')
        self.assertEqual(res['actualValue'], '142K')

    def test_cached_quota_429_report_is_bypassed_on_rerun(self):
        schedule = {'events': [self.event], 'fetchedAt': self.now.isoformat(), 'stale': False}
        stale_429 = {
            'eventId': self.event['id'], 'event': self.event, 'eventSignature': ec.event_signature(self.event),
            'generatedAt': (self.now - timedelta(seconds=30)).isoformat(),
            'isPostRelease': False, 'evidenceVersion': 1, 'groundingStatus': 'unverified',
            'searchUsed': False, 'searchUnavailable': 'quota',
            'evidenceWarning': ec.SEARCH_UNAVAILABLE['quota'],
            'blocks': [{'kind': 'paragraph', 'text': 'Old unverified'}],
        }
        ec.research_path(self.event['id']).parent.mkdir(parents=True, exist_ok=True)
        ec.atomic_json(ec.research_path(self.event['id']), stale_429)
        fresh = {
            'blocks': [{'kind': 'paragraph', 'text': 'Fresh crawled report', 'citations': [1]}],
            'sources': [{'id': 1, 'agency': 'Reuters', 'title': 'Headline', 'url': 'https://www.reuters.com/test', 'evidence': 'crawled source'}],
            'evidenceVersion': 1, 'groundingStatus': 'grounded', 'evidenceWarning': None,
            'crawlUsed': True, 'searchUsed': False, 'searchUnavailable': None, 'predictedValue': '115K',
        }
        with patch.object(ec, 'calendar', return_value=schedule), \
                patch.object(ec, 'utcnow', return_value=self.now), \
                patch.object(ec, 'stamp', return_value=self.now.isoformat()), \
                patch.object(ec, 'config', return_value={'key': 'g1'}), \
                patch('leading_indicators.for_event', return_value={'kind': 'payrolls', 'series': [], 'used': ['ICSA']}), \
                patch.object(ec, 'call_research', return_value=fresh) as mock_call:
            out = ec.research(self.event['id'], self.cache / 'data.json')
        mock_call.assert_called_once()
        self.assertTrue(out['crawlUsed'])
        self.assertEqual(out['groundingStatus'], 'grounded')

    def test_research_stream_emits_structured_lines_when_enabled(self):
        import io
        import os
        import research_stream
        buf = io.StringIO()
        with patch.dict(os.environ, {'MACRO_TERMINAL_STREAM': '1'}), patch('sys.stderr', buf):
            research_stream.emit('crawl', 'Fetching Cleveland Fed', tag='GET', detail='https://www.clevelandfed.org/')
        lines = [ln for ln in buf.getvalue().splitlines() if ln.startswith(research_stream.PREFIX)]
        self.assertEqual(len(lines), 1)
        payload = json.loads(lines[0][len(research_stream.PREFIX):])
        self.assertEqual(payload['stage'], 'crawl')
        self.assertEqual(payload['tag'], 'GET')
        self.assertEqual(payload['msg'], 'Fetching Cleveland Fed')

    def test_llm_client_streams_full_prompts_and_gemini_sse_chunks(self):
        import io
        import os
        import llm_client
        import research_stream

        class FakeSseResp:
            headers = {'Content-Type': 'text/event-stream; charset=utf-8'}
            def __init__(self, lines):
                self._lines = lines
            def __iter__(self):
                return iter(self._lines)
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False

        sse_lines = [
            b'data: {"candidates":[{"content":{"parts":[{"text":"Thinking...","thought":true}]}}]}\n',
            b'\n',
            b'data: {"candidates":[{"content":{"parts":[{"text":"{\\"predictedValue\\": "}]}}]}\n',
            b'data: {"candidates":[{"content":{"parts":[{"text":"\\"0.2%\\"}"}]},"finishReason":"STOP"}]}\n',
        ]
        seen_urls = []
        def fake_open(req, timeout=None):
            seen_urls.append(req.full_url)
            return FakeSseResp(sse_lines)

        buf = io.StringIO()
        settings = {'key': 'g1', 'keys': ['g1'], 'model': 'gemini-2.5-flash'}
        with patch.dict(os.environ, {'MACRO_TERMINAL_STREAM': '1'}), patch('sys.stderr', buf):
            raw, model, search_used, _ = llm_client.generate_content(
                contents=[{'role': 'user', 'parts': [{'text': '{"event":"CPI"}'}]}],
                system_instruction='System instructions here.',
                settings=settings,
                opener=fake_open,
            )
        self.assertIn(':streamGenerateContent?alt=sse', seen_urls[0])
        self.assertEqual(model, 'gemini-2.5-flash')
        self.assertFalse(search_used)
        out_parts = raw['candidates'][0]['content']['parts']
        self.assertEqual([p['text'] for p in out_parts if not p.get('thought')], ['{"predictedValue": "0.2%"}'])

        events = [json.loads(ln[len(research_stream.PREFIX):]) for ln in buf.getvalue().splitlines() if ln.startswith(research_stream.PREFIX)]
        block_tags = [e['tag'] for e in events if e.get('type') == 'block']
        self.assertIn('SYS', block_tags)
        self.assertIn('USER', block_tags)
        chunks = [e for e in events if e.get('type') == 'chunk']
        self.assertTrue(any(c.get('kind') == 'thought' and 'Thinking' in c.get('text', '') for c in chunks))
        self.assertEqual(''.join(c['text'] for c in chunks if c.get('kind') == 'response'), '{"predictedValue": "0.2%"}')

    def test_quant_overlay_preserves_drivers_and_renders_why_this_estimate_first(self):
        quant = {
            'available': True, 'family': 'fomc', 'targetSeries': 'DFEDTARU', 'unit': '%',
            'pointEstimate': 4.25, 'baselineMean': 4.5, 'modelType': 'fed_rule_quantized', 'oosMae': 0.12,
            'drivers': [
                {'id': 'DTB3', 'label': '3m T-bill spread vs EFFR', 'value': -0.22, 'beta': 0.50, 'contribution': -0.11},
                {'id': 'FEDTARMD', 'label': 'FOMC SEP median path', 'value': 4.125, 'beta': 0.25, 'contribution': -0.0938},
            ],
        }
        parsed = {
            'estimateRationale': 'The 4.25% estimate reflects a 25bp step lower from the 4.50% anchor as the 3m T-bill spread (-0.22pp) and SEP median (4.125%) point to a cut.',
            'componentBuildUp': 'Anchor 4.50% adjusted by market pricing and SEP signals to 4.25%.',
            'qualitativeAdjustment': 0.0, 'shockCategory': 'none', 'adjustmentRationale': '',
            'drivers': ['DTB3 trades 22bp below EFFR.'],
            'risks': ['Sticky services inflation could keep the FOMC on hold.'],
            'goldConditional': {'ifAbove': 'Bearish', 'ifBelow': 'Bullish', 'transmission': 'Real yields drive XAU.'},
        }
        qmeta = ec._apply_quant_overlay(parsed, quant)
        self.assertEqual(qmeta['quantModelType'], 'fed_rule_quantized')
        self.assertEqual(len(qmeta['quantDrivers']), 2)
        self.assertEqual(qmeta['quantDrivers'][0]['id'], 'DTB3')
        blocks = ec._render_structured_blocks(parsed, qmeta['predictedValue'], quant_meta=qmeta)
        self.assertEqual(blocks[0]['kind'], 'heading')
        self.assertEqual(blocks[0]['text'], 'Why this estimate')
        self.assertIn('25bp step lower', blocks[1]['text'])

    def test_quant_nowcast_publishes_calibrated_range_instead_of_the_model_range(self):
        quant = {
            'available': True, 'family': 'nfp', 'targetSeries': 'PAYEMS', 'pointEstimate': 140.0,
            'formatted': '140K', 'unit': 'K', 'rangeLow': 110.0, 'rangeHigh': 170.0, 'oosMae': 20.0,
            'modelType': 'ridge', 'drivers': [{'id': 'ICSA', 'contribution': 5.0}],
        }
        reply = {
            'abstain': False, 'predictedValue': '220K', 'unit': 'K', 'confidence': 'high',
            'rangeLow': 1.0, 'rangeHigh': 2.0,
            'drivers': ['ICSA'], 'risks': ['Weather'], 'componentBuildUp': 'Model range.',
            'qualitativeAdjustment': 0.0, 'shockCategory': 'none', 'adjustmentRationale': '',
            'goldConditional': {'ifAbove': 'Bearish', 'ifBelow': 'Bullish', 'transmission': 'Yields'},
        }
        ctx = {'leadingIndicators': {'kind': 'payrolls', 'used': ['ICSA']}, 'quantNowcast': quant}
        with patch.object(ec, 'open_url', return_value=self._json_resp(reply)), \
                patch('llm_client._cfg.LLM_STATE_FILE', self.cache / 'range_state.json'):
            res = ec.call_research(self.event, ctx, {'key': 'g1', 'model': 'gemini-2.5-flash'}, self.now)
        self.assertEqual(res['predictedValue'], '140K')
        self.assertEqual((res['rangeLow'], res['rangeHigh']), (110.0, 170.0))
        self.assertEqual(res['quantBaseline'], 140.0)

    def test_high_confidence_requires_quant_nowcast_and_live_inputs(self):
        reply = {
            'abstain': False, 'predictedValue': '135K', 'unit': 'K', 'confidence': 'high',
            'drivers': ['ICSA'], 'risks': ['Revisions'], 'componentBuildUp': 'Claims support payrolls.',
            'goldConditional': {'ifAbove': 'Bearish', 'ifBelow': 'Bullish', 'transmission': 'Yields'},
        }
        thin = {'leadingIndicators': {'kind': 'payrolls', 'used': ['ICSA']}}
        with patch.object(ec, 'open_url', return_value=self._json_resp(reply)), \
                patch('llm_client._cfg.LLM_STATE_FILE', self.cache / 'conf_thin.json'):
            capped = ec.call_research(self.event, thin, {'key': 'g1', 'model': 'gemini-2.5-flash'}, self.now)
        self.assertEqual(capped['predictedValue'], '135K')
        self.assertEqual(capped['confidence'], 'medium')
        self.assertEqual(capped['confidenceCappedFrom'], 'high')

        quant = {
            'available': True, 'family': 'nfp', 'targetSeries': 'PAYEMS', 'pointEstimate': 140.0,
            'formatted': '140K', 'unit': 'K', 'rangeLow': 110.0, 'rangeHigh': 170.0,
            'modelType': 'ridge', 'drivers': [],
        }
        grounded = {'leadingIndicators': {'kind': 'payrolls', 'used': ['ICSA']}, 'quantNowcast': quant}
        with patch.object(ec, 'open_url', return_value=self._json_resp(reply)), \
                patch('llm_client._cfg.LLM_STATE_FILE', self.cache / 'conf_full.json'):
            full = ec.call_research(self.event, grounded, {'key': 'g1', 'model': 'gemini-2.5-flash'}, self.now)
        self.assertEqual(full['predictedValue'], '140K')
        self.assertEqual(full['confidence'], 'high')

        missing_claims = {
            'leadingIndicators': {'kind': 'payrolls', 'used': ['PAYEMS']},
            'quantNowcast': quant,
        }
        with patch.object(ec, 'open_url', return_value=self._json_resp(reply)), \
                patch('llm_client._cfg.LLM_STATE_FILE', self.cache / 'conf_noclaims.json'):
            no_claims = ec.call_research(self.event, missing_claims, {'key': 'g1', 'model': 'gemini-2.5-flash'}, self.now)
        self.assertEqual(no_claims['confidence'], 'medium')

    def test_mapped_release_without_live_inputs_abstains_even_when_search_succeeds(self):
        reply = {
            'abstain': False, 'predictedValue': '120K', 'unit': 'K', 'confidence': 'high',
            'drivers': ['Web guess'], 'risks': ['No FRED'], 'componentBuildUp': 'Search only.',
            'goldConditional': {'ifAbove': 'Bearish', 'ifBelow': 'Bullish', 'transmission': 'Yields'},
        }
        with patch.object(ec, 'open_url', return_value=self._json_resp(reply)), \
                patch('llm_client._cfg.LLM_STATE_FILE', self.cache / 'mapped_abs.json'):
            res = ec.call_research(
                self.event,
                {'leadingIndicators': {'kind': 'payrolls', 'used': []}},
                {'key': 'g1', 'model': 'gemini-2.5-flash'},
                self.now,
            )
        self.assertTrue(res['abstained'])
        self.assertEqual(res['predictedValue'], 'Insufficient evidence')
        self.assertIn('live', (res.get('abstentionReason') or '').lower())

    def test_claims_forecast_publishes_the_quant_nowcast(self):
        claims = ec.normalize([{
            'title': 'Unemployment Claims', 'country': 'USD', 'date': '2026-10-02T08:30:00-04:00',
            'impact': 'High', 'forecast': '210K', 'previous': '218K',
        }])['events'][0]
        quant = {
            'available': True, 'family': 'claims', 'targetSeries': 'ICSA', 'pointEstimate': 205.0,
            'formatted': '205K', 'unit': 'K', 'rangeLow': 190.0, 'rangeHigh': 220.0,
            'modelType': 'claims_persistence_blend', 'drivers': [{'id': 'ICSA', 'value': 205.0}],
        }
        reply = {
            'abstain': False, 'predictedValue': '250K', 'unit': 'K', 'confidence': 'high',
            'rangeLow': 100.0, 'rangeHigh': 300.0,
            'drivers': ['Guess'], 'risks': ['Holiday'], 'componentBuildUp': 'Model guess.',
            'qualitativeAdjustment': 0.0, 'shockCategory': 'none', 'adjustmentRationale': '',
            'goldConditional': {'ifAbove': 'Bullish', 'ifBelow': 'Bearish', 'transmission': 'Yields'},
        }
        ctx = {'leadingIndicators': {'kind': 'claims', 'used': ['ICSA']}, 'quantNowcast': quant}
        with patch.object(ec, 'open_url', return_value=self._json_resp(reply)), \
                patch('llm_client._cfg.LLM_STATE_FILE', self.cache / 'claims_q.json'):
            res = ec.call_research(claims, ctx, {'key': 'g1', 'model': 'gemini-2.5-flash'}, self.now)
        self.assertEqual(res['predictedValue'], '205K')
        self.assertEqual((res['rangeLow'], res['rangeHigh']), (190.0, 220.0))
        self.assertEqual(res['confidence'], 'high')


if __name__ == '__main__':
    unittest.main()

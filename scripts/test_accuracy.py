"""Forecast integrity, cohort separation, benchmarks, and 15m/60m gold grading checks (isolated)."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import accuracy as a
import gold_call


class AccuracyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp_dir = Path(tmp.name)
        patcher = patch.object(a, 'LEDGER', self.tmp_dir / 'accuracy.json')
        patcher.start()
        self.addCleanup(patcher.stop)
        self.event = {'id': 'a' * 24, 'title': 'Payrolls', 'date': '2026-10-02T12:30:00+00:00', 'timeKnown': True,
                      'consensus': '120K', 'previous': '110K'}
        self.prediction = {'predictedValue': '100K', 'model': 'test', 'promptVersion': 2}
        self.before = '2026-10-02T12:00:00+00:00'
        self.after = datetime(2026, 10, 2, 13, tzinfo=timezone.utc)

    def freeze(self):
        return a.freeze(self.event, self.prediction, self.before)

    def actual(self, value='0.15M'):
        a.record_actual(self.event['id'], value, 'https://www.bls.gov/news.release/empsit.nr0.htm', self.after)

    def test_prediction_and_actual_are_immutable(self):
        self.assertTrue(self.freeze())
        self.assertFalse(a.freeze(self.event, {'predictedValue': '200K', 'promptVersion': 2}, self.before))
        self.actual()
        with self.assertRaisesRegex(ValueError, 'already frozen'):
            self.actual('200K')
        row = a.report()['events'][0]
        self.assertEqual(row['prediction'], '100K')
        self.assertEqual(row['actual'], '0.15M')

    def test_completion_after_release_and_tentative_are_excluded(self):
        for completion in [self.event['date'], self.after.isoformat()]:
            self.assertFalse(a.freeze(self.event, self.prediction, completion))
        self.assertFalse(a.freeze({**self.event, 'timeKnown': False}, self.prediction, self.before))
        self.assertFalse(a.freeze(self.event, {**self.prediction, 'isPostRelease': True}, self.before))
        self.assertFalse(a.freeze(self.event, {'predictedValue': 'Insufficient evidence', 'promptVersion': 4}, self.before))
        self.assertFalse(a.freeze(self.event, {'predictedValue': '120K', 'abstained': True, 'promptVersion': 4}, self.before))
        self.assertEqual(a.report()['events'], [])

    def test_unit_conversion_error_and_consensus(self):
        self.freeze(); self.actual()
        result = a.report()
        row, group = result['events'][0], result['groups'][0]
        self.assertEqual(row['error'], -50)
        self.assertEqual(row['absoluteError'], 50)
        self.assertEqual(row['consensusError'], 30)
        self.assertEqual(row['persistenceError'], 40)
        self.assertEqual(row['hoursBeforeRelease'], 0.5)
        self.assertEqual(group['unit'], 'K')
        self.assertEqual(group['bias'], -50)
        self.assertEqual(group['mae'], 50)
        self.assertEqual(group['consensusMae'], 30)
        self.assertEqual(group['persistenceMae'], 40)

    def test_missing_consensus_uses_paired_subset(self):
        self.freeze(); self.actual()
        second = {**self.event, 'id': 'b' * 24, 'consensus': ''}
        a.freeze(second, {'predictedValue': '150K', 'promptVersion': 2}, self.before)
        a.record_actual(second['id'], '150K', 'https://www.bls.gov/', self.after)
        group = a.report()['groups'][0]
        self.assertEqual(group['count'], 2)
        self.assertEqual(group['mae'], 25)
        self.assertEqual(group['pairedModelMae'], 50)
        self.assertEqual(group['consensusCount'], 1)
        self.assertEqual(group['persistenceCount'], 2)
        self.assertEqual(group['persistenceMae'], 40)

    def test_actual_validation_and_pre_release_rejection(self):
        self.freeze()
        for value, url in [('0.3%', 'https://www.bls.gov/'), ('nan', 'https://www.bls.gov/'), ('150K', 'javascript:alert(1)')]:
            with self.assertRaises(ValueError):
                a.record_actual(self.event['id'], value, url, self.after)
        with self.assertRaisesRegex(ValueError, 'after'):
            a.record_actual(self.event['id'], '150K', 'https://www.bls.gov/', datetime.fromisoformat(self.before))
        self.assertEqual(a.report()['pending'], 1)

    def test_groups_never_mix_percent_and_levels(self):
        self.freeze(); self.actual()
        second = {**self.event, 'id': 'b' * 24, 'consensus': '0.3%'}
        a.freeze(second, {'predictedValue': '0.2%', 'promptVersion': 2}, self.before)
        a.record_actual(second['id'], '0.4%', 'https://www.bls.gov/', self.after)
        self.assertEqual(len(a.report()['groups']), 2)

    def add(self, n, consensus, predicted, actual=None, version=2, grounding='grounded', **extra):
        """Freeze one prediction (and optionally record its actual) under a unique event id."""
        event = {**self.event, 'id': f'{n:024x}', 'consensus': consensus, 'previous': '80K'}
        report = {'predictedValue': predicted, 'model': 'test', 'promptVersion': version,
                  'groundingStatus': grounding, 'searchUsed': grounding == 'grounded', **extra}
        self.assertTrue(a.freeze(event, report, self.before))
        if actual is not None:
            a.record_actual(event['id'], actual, 'https://www.bls.gov/', self.after)
        return event

    def cohort(self, cohort_id):
        return next(c for c in a.report()['cohorts'] if c['id'] == cohort_id)

    def test_freeze_records_prompt_version_search_and_previous(self):
        self.add(1, '120K', '100K')
        row = a.report()['events'][0]
        self.assertEqual((row['promptVersion'], row['searchUsed'], row['previous']), (2, True, '80K'))
        self.assertEqual(row['cohort'], 'blind-grounded')
        self.assertEqual(row['hoursBeforeRelease'], 0.5)

    def test_legacy_rows_without_new_fields_are_cohort_legacy(self):
        a.freeze(self.event, {'predictedValue': '100K'}, self.before)
        self.assertEqual(a.report()['events'][0]['promptVersion'], 1)
        with a.ledger() as data:  # a row written before these fields existed
            del data['events'][self.event['id']]['promptVersion']
        self.assertEqual(a.report()['events'][0]['cohort'], 'legacy')

    def test_cohorts_split_blind_grounded_unverified_and_legacy(self):
        self.add(1, '120K', '100K', '110K', version=2, grounding='grounded')
        self.add(2, '120K', '100K', '110K', version=2, grounding='unverified')
        self.add(3, '120K', '100K', '110K', version=1, grounding='grounded')
        self.add(4, '120K', '100K', version=2, grounding='grounded')  # not released yet
        cohorts = a.report()['cohorts']
        self.assertEqual([c['id'] for c in cohorts], ['blind-grounded', 'blind-inputs', 'blind-unverified', 'legacy'])
        self.assertEqual([(c['scored'], c['pending']) for c in cohorts], [(1, 1), (0, 0), (1, 0), (1, 0)])
        self.assertEqual(a.report()['minIndependent'], 30)

    def test_echo_independent_and_direction_counts(self):
        self.add(1, '100K', '100K', '130K')   # echo: the estimate is the consensus
        self.add(2, '100K', '120K', '140K')   # leans up, actual above consensus: hit, closer
        self.add(3, '100K', '90K', '130K')    # leans down, actual above consensus: miss, further
        self.add(4, '100K', '110K', '100K')   # actual lands on the consensus: no direction, further
        self.add(5, '100K', '110K', '110K')   # leans up, actual above consensus: hit, closer
        self.add(6, '', '100K', '120K')       # no consensus: counted as scored only
        c = self.cohort('blind-grounded')
        self.assertEqual((c['scored'], c['echo'], c['independent'], c['actualEqualsConsensus']), (6, 1, 4, 1))
        self.assertEqual((c['directionN'], c['directionHits']), (3, 2))
        self.assertAlmostEqual(c['hitRate'], 2 / 3)
        self.assertEqual((c['closer'], c['further'], c['tie']), (2, 2, 1))
        self.assertFalse(c['enough'])

    def test_wilson_interval_and_evidence_gate(self):
        self.assertIsNone(a.wilson(0, 0))
        low, high = a.wilson(8, 10)
        self.assertAlmostEqual(low, 0.490, places=3)
        self.assertAlmostEqual(high, 0.943, places=3)
        for n, (cons, pred, act) in enumerate([('100K', '120K', '140K'), ('100K', '90K', '70K'), ('100K', '110K', '120K')], 1):
            self.add(n, cons, pred, act)
        self.assertFalse(self.cohort('blind-grounded')['enough'])
        with patch.object(a, 'MIN_INDEPENDENT', 3):
            self.assertTrue(self.cohort('blind-grounded')['enough'])
            self.assertEqual(a.report()['minIndependent'], 3)

    def test_estimates_with_fetched_indicators_are_their_own_cohort(self):
        self.add(1, '120K', '100K', '110K', version=3, grounding='unverified', leadingInputs=['ADPMNUSNERSA'])
        self.add(2, '120K', '100K', '110K', version=3, grounding='unverified')
        self.assertEqual((self.cohort('blind-inputs')['scored'], self.cohort('blind-unverified')['scored']), (1, 1))
        rows = {r['eventId']: r for r in a.report()['events']}
        self.assertEqual((rows[f'{1:024x}']['inputs'], rows[f'{2:024x}']['inputs']), (['ADPMNUSNERSA'], []))

    def candles(self, start, closes):
        """15-minute candles from start, one per close."""
        t = datetime.fromisoformat(start)
        return [{'time': (t + timedelta(minutes=15 * i)).isoformat(), 'close': c} for i, c in enumerate(closes)]

    def test_gold_move_is_graded_once_after_the_window_closes(self):
        self.add(1, '120K', '130K', goldDirection='Bearish (Down)', goldBasis='rule')   # released 12:30 UTC
        self.add(2, '120K', '130K', goldDirection='Bullish (Up)', goldBasis='rule')
        # Candles 11:30 to 14:00: close at 12:30 is 2000, at 12:45 is 1998 (-0.1%), at 13:30 is 1990 (-0.5%).
        candles = self.candles('2026-10-02T11:30:00+00:00', [2001, 2002, 2003, 2000, 1998, 1995, 1992, 1990, 1991, 1989])
        open_window = datetime(2026, 10, 2, 12, 40, tzinfo=timezone.utc)
        self.assertEqual(gold_call.grade_gold(open_window, fetch=lambda: candles), 0)   # 15m window still open
        early = datetime(2026, 10, 2, 13, 30, tzinfo=timezone.utc)
        self.assertEqual(gold_call.grade_gold(early, fetch=lambda: candles), 2)   # 15m window closed; 60m still open
        rows = {r['eventId']: r for r in a.report()['events']}
        self.assertEqual(rows[f'{1:024x}']['goldMove15m']['pct'], -0.1)
        self.assertNotIn('goldMove', rows[f'{1:024x}'])
        late = datetime(2026, 10, 2, 14, 0, tzinfo=timezone.utc)
        self.assertEqual(gold_call.grade_gold(late, fetch=lambda: candles), 2)   # 60m window closed
        rows = {r['eventId']: r for r in a.report()['events']}
        self.assertEqual(rows[f'{1:024x}']['goldMove']['pct'], -0.5)
        c = self.cohort('blind-grounded')
        self.assertEqual((c['goldN'], c['goldHits'], c['goldPending']), (2, 1, 0))
        self.assertEqual((c['gold15mN'], c['gold15mHits'], c['gold15mPending']), (2, 1, 0))
        self.assertAlmostEqual(c['goldHitRate'], 0.5)
        self.assertAlmostEqual(c['gold15mHitRate'], 0.5)
        self.assertFalse(c['goldEnough'])
        self.assertEqual(gold_call.grade_gold(late + timedelta(hours=1), fetch=lambda: self.fail('already graded')), 0)

    def test_gold_grading_waits_out_failures_and_ignores_old_releases(self):
        self.add(1, '120K', '130K', goldDirection='Bearish (Down)')
        calls = []
        def failing():
            calls.append(1)
            raise ValueError('feed down')
        now = datetime(2026, 10, 2, 14, 0, tzinfo=timezone.utc)
        self.assertEqual(gold_call.grade_gold(now, fetch=failing), 0)
        self.assertEqual(gold_call.grade_gold(now + timedelta(minutes=5), fetch=failing), 0)   # within the retry pause
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.cohort('blind-grounded')['goldPending'], 1)
        self.assertEqual(gold_call.grade_gold(now + timedelta(days=40), fetch=failing), 0)       # beyond the candle history
        self.assertEqual(len(calls), 1)

    def test_realistic_ledger_separates_legacy_computes_persistence_hours_bundles_and_reruns(self):
        # Fixture modeled on real .local/calendar/accuracy.json (v1 legacy + v2/v4 blind + bundle sibling + re-run research).
        legacy_id = '1' * 24
        primary_id = '2' * 24
        sibling_id = '3' * 24
        ledger_payload = {
            'version': 1,
            'events': {
                legacy_id: {
                    'eventId': legacy_id,
                    'title': 'Non-Farm Employment Change',
                    'scheduledAt': '2026-10-02T12:30:00+00:00',
                    'predictedAt': '2026-10-02T09:00:00+00:00',  # missing hoursBeforeRelease -> 3.5h computed dynamically
                    'prediction': '107K',
                    'consensus': '89K',
                    'model': 'gemini-flash-lite-latest',
                    'groundingStatus': 'unverified',
                    'actual': '150K',
                },
                primary_id: {
                    'eventId': primary_id,
                    'title': 'Core CPI m/m',
                    'scheduledAt': '2026-11-12T13:30:00+00:00',
                    'predictedAt': '2026-11-11T13:30:00+00:00',
                    'hoursBeforeRelease': 24.0,
                    'prediction': '0.3%',
                    'consensus': '0.2%',
                    'previous': '0.2%',
                    'model': 'gemini-2.5-flash',
                    'promptVersion': 4,
                    'searchUsed': False,
                    'groundingStatus': 'unverified',
                    'inputs': ['CUSR0000SAH1'],
                    'actual': '0.4%',
                    'goldDirection': 'Bearish (Down)',
                    'goldBasis': 'bundle-composite',
                    'bundlePrimaryEventId': primary_id,
                    'goldMove': {'pct': -0.45, 'window': '60m'},
                    'goldMove15m': {'pct': -0.20, 'window': '15m'},
                },
                sibling_id: {
                    'eventId': sibling_id,
                    'title': 'CPI y/y',
                    'scheduledAt': '2026-11-12T13:30:00+00:00',
                    'predictedAt': '2026-11-11T13:30:00+00:00',
                    'hoursBeforeRelease': 24.0,
                    'prediction': '2.7%',
                    'consensus': '2.6%',
                    'previous': '2.5%',
                    'model': 'gemini-2.5-flash',
                    'promptVersion': 4,
                    'searchUsed': False,
                    'groundingStatus': 'unverified',
                    'inputs': ['CPIAUCSL'],
                    'actual': '2.8%',
                    'goldDirection': 'Neutral (Sideways)',
                    'goldBasis': 'bundle-sibling',
                    'bundlePrimaryEventId': primary_id,
                },
            },
        }
        a.LEDGER.write_text(json.dumps(ledger_payload))
        research_dir = self.tmp_dir / 'research'
        research_dir.mkdir(parents=True)
        (research_dir / f'{primary_id}.json').write_text(json.dumps({
            'predictedValue': '0.2%',
            'generatedAt': '2026-11-12T01:00:00+00:00',
            'isPostRelease': False,
        }))

        rep = a.report()
        self.assertEqual((rep['scored'], rep['blindScored'], rep['legacyScored']), (3, 2, 1))
        # Legacy Non-Farm Employment Change must NOT be in groups; must be in legacyGroups.
        self.assertEqual([g['title'] for g in rep['groups']], ['CPI y/y', 'Core CPI m/m'])
        self.assertEqual([g['title'] for g in rep['legacyGroups']], ['Non-Farm Employment Change'])

        core_grp = next(g for g in rep['groups'] if g['title'] == 'Core CPI m/m')
        self.assertAlmostEqual(core_grp['mae'], 0.1)
        self.assertAlmostEqual(core_grp['consensusMae'], 0.2)
        self.assertAlmostEqual(core_grp['persistenceMae'], 0.2)
        self.assertEqual(core_grp['persistenceCount'], 1)

        by_id = {r['eventId']: r for r in rep['events']}
        self.assertEqual(by_id[legacy_id]['hoursBeforeRelease'], 3.5)
        self.assertEqual(by_id[primary_id]['latestResearchPrediction'], '0.2%')
        self.assertEqual(by_id[primary_id]['latestResearchAt'], '2026-11-12T01:00:00+00:00')

        # Bundle sibling must be excluded from both goldN and goldPending.
        bi = next(c for c in rep['cohorts'] if c['id'] == 'blind-inputs')
        self.assertEqual((bi['goldN'], bi['goldHits'], bi['goldPending']), (1, 1, 0))
        self.assertEqual((bi['gold15mN'], bi['gold15mHits'], bi['gold15mPending']), (1, 1, 0))
        self.assertEqual(bi['closerThanPrevious'], 2)


if __name__ == '__main__':
    unittest.main()

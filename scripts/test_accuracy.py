"""Forecast integrity and arithmetic checks, isolated from real saved forecasts."""
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import accuracy as a


class AccuracyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = patch.object(a, 'LEDGER', Path(tmp.name) / 'accuracy.json')
        patcher.start()
        self.addCleanup(patcher.stop)
        self.event = {'id': 'a' * 24, 'title': 'Payrolls', 'date': '2026-10-02T12:30:00+00:00', 'timeKnown': True, 'consensus': '120K'}
        self.prediction = {'predictedValue': '100K', 'model': 'test'}
        self.before = '2026-10-02T12:00:00+00:00'
        self.after = datetime(2026, 10, 2, 13, tzinfo=timezone.utc)

    def freeze(self):
        return a.freeze(self.event, self.prediction, self.before)

    def actual(self, value='0.15M'):
        a.record_actual(self.event['id'], value, 'https://www.bls.gov/news.release/empsit.nr0.htm', self.after)

    def test_prediction_and_actual_are_immutable(self):
        self.assertTrue(self.freeze())
        self.assertFalse(a.freeze(self.event, {'predictedValue': '200K'}, self.before))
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
        self.assertFalse(a.freeze(self.event, {'predictedValue': 'Insufficient evidence'}, self.before))
        self.assertEqual(a.report()['events'], [])

    def test_unit_conversion_error_and_consensus(self):
        self.freeze(); self.actual()
        result = a.report()
        row, group = result['events'][0], result['groups'][0]
        self.assertEqual(row['error'], -50)
        self.assertEqual(row['absoluteError'], 50)
        self.assertEqual(row['consensusError'], 30)
        self.assertEqual(group['unit'], 'K')
        self.assertEqual(group['bias'], -50)
        self.assertEqual(group['mae'], 50)
        self.assertEqual(group['consensusMae'], 30)

    def test_missing_consensus_uses_paired_subset(self):
        self.freeze(); self.actual()
        second = {**self.event, 'id': 'b' * 24, 'consensus': ''}
        a.freeze(second, {'predictedValue': '150K'}, self.before)
        a.record_actual(second['id'], '150K', 'https://www.bls.gov/', self.after)
        group = a.report()['groups'][0]
        self.assertEqual(group['count'], 2)
        self.assertEqual(group['mae'], 25)
        self.assertEqual(group['pairedModelMae'], 50)
        self.assertEqual(group['consensusCount'], 1)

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
        a.freeze(second, {'predictedValue': '0.2%'}, self.before)
        a.record_actual(second['id'], '0.4%', 'https://www.bls.gov/', self.after)
        self.assertEqual(len(a.report()['groups']), 2)


    def add(self, n, consensus, predicted, actual=None, version=2, grounding='grounded'):
        """Freeze one prediction (and optionally record its actual) under a unique event id."""
        event = {**self.event, 'id': f'{n:024x}', 'consensus': consensus, 'previous': '80K'}
        report = {'predictedValue': predicted, 'model': 'test', 'promptVersion': version,
                  'groundingStatus': grounding, 'searchUsed': grounding == 'grounded'}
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
        self.assertEqual([c['id'] for c in cohorts], ['blind-grounded', 'blind-unverified', 'legacy'])
        self.assertEqual([(c['scored'], c['pending']) for c in cohorts], [(1, 1), (1, 0), (1, 0)])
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


if __name__ == '__main__':
    unittest.main()

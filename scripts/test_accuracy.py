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


if __name__ == '__main__':
    unittest.main()

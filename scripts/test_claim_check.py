"""The claim check every AI feature runs before its text reaches the screen (no network)."""
from datetime import datetime, timezone
import unittest

import claim_check as c
import economic_calendar as ec


def status(text, data, cites=None):
    return [x['status'] for x in c.check_text(text, data, cites=cites)['claims']]


class NumberTests(unittest.TestCase):
    def test_quantities_are_found_and_dates_times_counts_are_not(self):
        found = c.numbers_in('In 2026 the 10-year yield hit 4.5% on Dec 4 at 14:30 [3], the 3rd time in a 60m window; '
                             'range 3-3/4 to 4 percent, $1,869.6 bn, -0.3 pp, 12 Districts, 13 districts.')
        self.assertEqual([v for _, v in found], [4.5, 3.75, 4.0, 1869.6, -0.3, 13.0])

    def test_numbers_match_after_rounding_and_unit_changes(self):
        pool = c.pool({'rate': 0.0425, 'move': -0.4512, 'jobs': '218.4K', 'z': 1.234, 'hike': 0.25})
        for raw, value in [('0.45%', 0.45), ('218K', 218), ('218.4K', 218.4), ('4.25%', 4.25), ('25 bp', 25), ('1.23', 1.23)]:
            self.assertTrue(c.number_found(raw, value, pool), raw)
        for raw, value in [('4%', 4), ('0.6%', 0.6), ('1.3', 1.3), ('3-3/4', 3.75)]:
            self.assertFalse(c.number_found(raw, value, pool), raw)


class SentenceTests(unittest.TestCase):
    DATA = {'usdScore': 12.34, 'consensus': '0.3%', 'goldReaction': -0.4512, 'actual': '218K'}

    def test_a_sentence_is_checked_only_when_every_number_is_in_the_data(self):
        self.assertEqual(status('Payrolls came in at 218K against a 0.3% consensus.', self.DATA), ['checked'])
        self.assertEqual(status('Gold fell 0.45% in the first hour, then 0.9% more.', self.DATA), ['unchecked'])

    def test_interpretation_without_a_number_is_unchecked(self):
        claim = c.check_text('The dollar should stay firm into the FOMC.', self.DATA)['claims'][0]
        self.assertEqual(claim['status'], 'unchecked')
        self.assertIn('Interpretation', claim['why'])

    def test_citations_must_point_at_real_inputs(self):
        self.assertEqual(status('USD score 12.3 [1]. Gold fell 0.45% [7].', self.DATA, cites=[1, 2]), ['checked', 'unchecked'])

    def test_bullets_labels_and_abbreviations(self):
        claims = c.check_text('Key risks:\n- U.S. score at 12.3 today.\n* **Gold** fell 0.45%.', self.DATA)['claims']
        self.assertEqual([(x['text'], x['status']) for x in claims],
                         [('Key risks:', 'label'), ('U.S. score at 12.3 today.', 'checked'), ('Gold fell 0.45%.', 'checked')])

    def test_summary_counts_and_fixed_kinds(self):
        out = c.check_text('Score 12.3.\nIt may rise.\nKey risks:', self.DATA)
        self.assertEqual((out['checked'], out['unchecked'], out['total']), (1, 1, 2))
        self.assertEqual(c.estimate('0.3%')['status'], 'estimate')
        self.assertEqual(c.opinion('Bullish for gold')['unchecked'], 1)


class ResearchReportTests(unittest.TestCase):
    def report(self, blocks, post=False):
        return {'blocks': [dict(b) for b in blocks], 'isPostRelease': post, 'predictedValue': '0.4%'}

    def test_report_paragraphs_are_marked_by_source_section_and_data(self):
        blocks = [{'kind': 'heading', 'text': 'Sources and indicators analyzed'},
                  {'kind': 'paragraph', 'text': 'Core CPI ran 0.3% last month.', 'citations': []},
                  {'kind': 'paragraph', 'text': 'BLS said shelter cooled.', 'citations': [1]},
                  {'kind': 'paragraph', 'text': 'Analysts see 0.5% next.', 'citations': []},
                  {'kind': 'heading', 'text': 'Exact prediction value'},
                  {'kind': 'paragraph', 'text': '0.4%', 'citations': [2]}]
        out = ec.check_report(self.report(blocks), {'consensus': '0.3%', 'previous': '0.2%'}, {'series': []})
        self.assertEqual([b['status'] for b in out['blocks']], ['label', 'checked', 'checked', 'unchecked', 'label', 'estimate'])
        self.assertEqual((out['check']['checked'], out['check']['unchecked'], out['check']['estimates']), (2, 1, 1))

    def test_post_release_actual_is_checked_against_the_recorded_actual(self):
        blocks = [{'kind': 'heading', 'text': 'Actual released value vs prediction'},
                  {'kind': 'paragraph', 'text': '- **Official Actual Value**: 0.4%', 'citations': []}]
        right = ec.check_report(self.report(blocks, True), {'actual': '0.4%'})
        wrong = ec.check_report(self.report(blocks, True), {'actual': '0.2%'})
        none = ec.check_report(self.report(blocks, True), {})
        self.assertEqual(right['blocks'][1]['status'], 'checked')
        self.assertEqual(wrong['blocks'][1]['status'], 'unchecked')
        self.assertIn('0.2%', wrong['blocks'][1]['why'])
        self.assertEqual(none['blocks'][1]['status'], 'unchecked')

    def test_saved_reports_from_before_checking_get_marked_on_load(self):
        saved = {'evidenceVersion': 1, 'event': {'consensus': '0.3%'}, 'blocks': [
            {'kind': 'paragraph', 'text': 'Cited claim.', 'citations': [1]}, {'kind': 'paragraph', 'text': 'Uncited claim.', 'citations': []}]}
        out = ec.safe_saved_report(saved)
        self.assertEqual([b['status'] for b in out['blocks']], ['checked', 'unchecked'])
        self.assertNotIn('status', saved['blocks'][0])     # the saved copy is not modified


class FeatureTests(unittest.TestCase):
    def test_release_summary_text_is_checked_against_its_facts(self):
        import event_summary
        from unittest import mock
        event = {'id': 'e1', 'currency': 'USD', 'title': 'CPI m/m', 'impact': 'High', 'date': '2026-12-04T13:30:00+00:00',
                 'actual': '0.4%', 'consensus': '0.3%', 'previous': '0.2%'}
        with mock.patch('ff_archive.all_events', return_value=[event]), mock.patch('surprise_index.normalised', return_value=[]):
            import tempfile
            with tempfile.TemporaryDirectory() as d:
                from pathlib import Path
                out = event_summary.build(datetime(2026, 12, 4, 15, tzinfo=timezone.utc),
                                          lambda *a: 'CPI rose 0.4% against 0.3% expected.\nGold jumped 1.2%.', Path(d))
        claims = out['items'][0]['check']['claims']
        self.assertEqual([x['status'] for x in claims], ['checked', 'unchecked'])


if __name__ == '__main__':
    unittest.main()

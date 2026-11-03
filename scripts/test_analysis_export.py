"""Read back isolated saved-analysis exports; never fetch data or run AI research."""
from copy import deepcopy
from io import BytesIO, StringIO
from pathlib import Path
import base64
import contextlib
import json
import re
import tempfile
import unittest
from unittest.mock import patch

from openpyxl import load_workbook
from pypdf import PdfReader

import analysis_export as exporter
import economic_calendar as calendar


class AnalysisExportTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.cache = Path(temporary.name)
        self.event_id = 'a' * 24
        self.event = {
            'id': self.event_id, 'title': 'Core CPI m/m', 'currency': 'USD',
            'date': '2026-10-15T12:30:00+00:00', 'impact': 'High',
            'previous': '0.2%', 'consensus': '0.3%', 'actual': '0.4%',
            'actualFetchedAt': '2026-10-15T12:31:00+00:00',
            'actualSourceUrl': 'https://www.forexfactory.com/calendar',
        }
        self.saved = {
            'event': {**self.event, 'actual': ''},
            'generatedAt': '2026-10-14T10:00:00+00:00',
            'predictedValue': '0.4%', 'actualValue': '99%',
            'predictionOutcome': 'Accurate (matched the AI estimate)',
            'goldDirection': 'Bearish', 'isPostRelease': True,
            'evidenceVersion': 1, 'groundingStatus': 'grounded',
            'blocks': [
                {'kind': 'heading', 'text': 'Inflation outlook', 'citations': []},
                {'kind': 'paragraph', 'text': 'Sticky services support the estimate.', 'citations': [1]},
            ],
            'sources': [{'id': 1, 'title': 'BLS CPI release', 'url': 'https://www.bls.gov/cpi/'}],
            'backgroundSources': [{'id': 2, 'title': 'Federal Reserve', 'url': 'https://www.federalreserve.gov/'}],
        }
        self.saved_loader = self.start_patch('economic_calendar.saved_report', return_value=self.saved)
        self.calendar_loader = self.start_patch('database.get_calendar_events', return_value=[self.event])
        self.start_patch('economic_calendar.CACHE', new=self.cache)
        # Any accidental provider refresh or research call fails the test immediately.
        self.forbidden = [self.start_patch(target, side_effect=AssertionError('Exports must use saved data only'))
                          for target in ('economic_calendar.research', 'economic_calendar.call_research',
                                         'economic_calendar.calendar', 'economic_calendar.open_url',
                                         'calendar_actuals.released_actuals')]

    def start_patch(self, target, **options):
        isolated = patch(target, **options)
        value = isolated.start()
        self.addCleanup(isolated.stop)
        return value

    def workbook(self):
        result = exporter.export_analysis(self.event_id, 'xlsx')
        return result, load_workbook(BytesIO(result['data']))

    def pdf(self):
        result = exporter.export_analysis(self.event_id, 'pdf')
        return result, PdfReader(BytesIO(result['data']))

    @staticmethod
    def workbook_text(workbook):
        return '\n'.join(str(cell.value) for row in workbook.active for cell in row if cell.value is not None)

    @staticmethod
    def pdf_text(reader):
        return '\n'.join(page.extract_text() for page in reader.pages)

    def test_export_snapshot_never_fetches_or_changes_saved_analysis(self):
        original = deepcopy(self.saved)
        snapshot = exporter.snapshot(self.event_id)
        self.assertEqual(snapshot['title'], 'Core CPI m/m')
        self.assertEqual(dict(snapshot['fields'])['Calendar actual'], '0.4%')
        self.assertEqual(snapshot['outcomeTone'], 'correct')
        self.assertEqual(self.saved, original)
        self.saved_loader.assert_called_once_with(self.event_id)
        self.calendar_loader.assert_called_once_with()
        for forbidden in self.forbidden:
            forbidden.assert_not_called()
        self.assertEqual(list(self.cache.iterdir()), [])

    def test_excel_and_pdf_have_real_formats_metadata_and_full_analysis(self):
        result, workbook = self.workbook()
        self.assertEqual(result['filename'], 'core-cpi-m-m-2026-10-15-analysis.xlsx')
        self.assertEqual(result['mime'], exporter.MIME['xlsx'])
        self.assertTrue(result['data'].startswith(b'PK'))
        self.assertEqual(workbook.sheetnames, ['Analysis'])
        self.assertEqual(workbook.active.freeze_panes, 'C5')
        self.assertEqual(workbook.active.page_setup.fitToWidth, 1)
        self.assertIn('Sticky services support the estimate. [1]', self.workbook_text(workbook))
        result, reader = self.pdf()
        self.assertEqual(result['filename'], 'core-cpi-m-m-2026-10-15-analysis.pdf')
        self.assertEqual(result['mime'], exporter.MIME['pdf'])
        self.assertTrue(result['data'].startswith(b'%PDF-'))
        self.assertEqual(reader.metadata.title, 'Core CPI m/m')
        self.assertEqual(reader.metadata.author, 'Kairos Macro Terminal')
        contents = self.pdf_text(reader)
        for expected in ('Inflation outlook', 'Sticky services support the estimate. [1]',
                         'Search-grounded reference [1]', 'Calendar actual', 'Page 1'):
            self.assertIn(expected, contents)

    def test_zero_values_and_calendar_actual_are_distinct_from_ai_actual(self):
        self.event.update(previous=0, consensus=0, actual=0)
        self.saved.update(predictedValue=0, actualValue='999K')
        fields = dict(exporter.snapshot(self.event_id)['fields'])
        self.assertEqual(fields['Previous'], '0')
        self.assertEqual(fields['Consensus'], '0')
        self.assertEqual(fields['AI estimate'], '0')
        self.assertEqual(fields['Calendar actual'], '0')
        self.assertEqual(fields['AI-reported actual'], '999K (verify source)')
        _, workbook = self.workbook()
        rows = {row[0].value: row[2].value for row in workbook.active if row[0].value}
        self.assertEqual(rows['Calendar actual'], '0')
        self.assertEqual(rows['AI-reported actual'], '999K (verify source)')
        _, reader = self.pdf()
        contents = self.pdf_text(reader)
        self.assertIn('AI-reported actual', contents)
        self.assertIn('999K (verify source)', contents)

    def test_latest_cached_calendar_actual_is_included_without_refresh(self):
        self.cache.joinpath('calendar.json').write_text(json.dumps({'events': [
            {**self.event, 'actual': '0.5%', 'actualFetchedAt': '2026-10-15T12:33:00+00:00'},
        ]}))
        fields = dict(exporter.snapshot(self.event_id)['fields'])
        self.assertEqual(fields['Calendar actual'], '0.5%')
        self.assertEqual(fields['AI-reported actual'], '99% (verify source)')
        self.assertIn('12:33 UTC', fields['Actual received'])

    def test_external_text_remains_literal_in_excel_and_pdf(self):
        formula = '=HYPERLINK("https://hostile.example", "open")'
        html = '<script>alert("literal")</script> & <b>not markup</b>'
        self.event['previous'] = formula
        self.saved['blocks'][1]['text'] = formula + '\n' + html
        _, workbook = self.workbook()
        formula_cells = [cell for row in workbook.active for cell in row
                         if cell.value and str(cell.value).startswith('=HYPERLINK')]
        self.assertGreaterEqual(len(formula_cells), 2)
        self.assertTrue(all(cell.data_type == 's' for cell in formula_cells))
        self.assertFalse(any(cell.data_type == 'f' for row in workbook.active for cell in row))
        self.assertIn(html, self.workbook_text(workbook))
        _, reader = self.pdf()
        self.assertIn(html, self.pdf_text(reader))

    def test_only_safe_https_sources_become_workbook_or_pdf_links(self):
        unsafe = ('javascript:alert(1)', 'http://www.bls.gov/', 'https://user:secret@host.example/',
                  'https:///missing-host', 'https://[invalid-ipv6')
        self.saved['sources'].extend({'id': index + 10, 'title': 'Unsafe source', 'url': value}
                                     for index, value in enumerate(unsafe))
        self.saved['blocks'][1]['citations'] = [1, 10, 11, 999]
        snapshot = exporter.snapshot(self.event_id)
        self.assertEqual(snapshot['blocks'][1]['citations'], ['1'])
        self.assertEqual(len(snapshot['sources']), 3)
        _, workbook = self.workbook()
        workbook_urls = {cell.hyperlink.target for row in workbook.active for cell in row if cell.hyperlink}
        _, reader = self.pdf()
        pdf_urls = {str(annotation.get_object()['/A']['/URI']) for page in reader.pages
                    for annotation in page.get('/Annots', []) if '/A' in annotation.get_object()}
        expected = {'https://www.bls.gov/cpi/', 'https://www.federalreserve.gov/',
                    'https://www.forexfactory.com/calendar'}
        self.assertEqual(workbook_urls, expected)
        self.assertEqual(pdf_urls, expected)
        self.assertNotIn('Unsafe source', self.workbook_text(workbook))

    def test_legacy_and_unverified_sources_never_appear_verified(self):
        for options in ({'evidenceVersion': None, 'groundingStatus': 'grounded'},
                        {'evidenceVersion': 1, 'groundingStatus': 'unverified'}):
            with self.subTest(options=options):
                self.saved.update(options)
                snapshot = exporter.snapshot(self.event_id)
                self.assertEqual(snapshot['blocks'][1]['citations'], [])
                self.assertTrue(all(source['kind'] != 'Search-grounded reference' for source in snapshot['sources']))
                self.assertIn('unverified', snapshot['warning'])
                _, workbook = self.workbook()
                self.assertNotIn('Search-grounded reference', self.workbook_text(workbook))
                self.assertNotIn('estimate. [1]', self.workbook_text(workbook))

    def test_long_paragraphs_preserve_every_word_across_excel_rows_and_pdf_pages(self):
        words = [f'paragraphword{index:04}' for index in range(1800)]
        self.saved['blocks'][1]['text'] = ' '.join(words)
        self.saved['blocks'][1]['citations'] = []
        _, workbook = self.workbook()
        contents = self.workbook_text(workbook)
        self.assertEqual(re.findall(r'paragraphword\d{4}', contents), words)
        self.assertGreater(workbook.active.max_row, 30)
        self.assertTrue(all((dimension.height or 0) <= 409 for dimension in workbook.active.row_dimensions.values()))
        _, reader = self.pdf()
        self.assertGreater(len(reader.pages), 2)
        self.assertEqual(re.findall(r'paragraphword\d{4}', self.pdf_text(reader)), words)

    def test_multiline_title_and_heading_rows_have_room_for_text(self):
        self.event['title'] = 'Long economic release title ' * 20
        self.saved['blocks'][0]['text'] = 'Long analysis section heading ' * 35
        _, workbook = self.workbook()
        for row in workbook.active:
            cell = row[0]
            if cell.value and ('Long economic release' in str(cell.value) or 'Long analysis section' in str(cell.value)):
                lines = str(cell.value).count('\n') + 1
                self.assertGreaterEqual(workbook.active.row_dimensions[cell.row].height,
                                        lines * (cell.font.sz + 4) + 9)

    def test_long_structured_outcome_can_span_pdf_pages(self):
        markers = [f'outcomeword{index:04}' for index in range(1000)]
        self.saved['predictionOutcome'] = 'Accurate ' + ' '.join(markers)
        _, reader = self.pdf()
        self.assertEqual(re.findall(r'outcomeword\d{4}', self.pdf_text(reader)), markers)

    def test_invalid_ids_formats_and_missing_saved_reports_are_actionable(self):
        for event_id in (None, [], '../private', 'a' * 23, 'g' * 24):
            with self.subTest(event_id=event_id), self.assertRaisesRegex(ValueError, 'Invalid calendar event'):
                exporter.export_analysis(event_id, 'xlsx')
        for export_format in ('csv', '', None, [], {}):
            with self.subTest(export_format=export_format), self.assertRaisesRegex(ValueError, 'Excel|PDF'):
                exporter.export_analysis(self.event_id, export_format)
        for saved in (None, {}, {'event': self.event, 'blocks': []}):
            self.saved_loader.return_value = saved
            with self.subTest(saved=saved), self.assertRaisesRegex(ValueError, 'analysis.*before exporting'):
                exporter.export_analysis(self.event_id, 'xlsx')

    def test_cli_serializes_binary_as_base64_without_files(self):
        content = b'PK\x00\xfffixture'
        result = {'filename': 'example.xlsx', 'mime': exporter.MIME['xlsx'], 'data': content}
        output = StringIO()
        with patch.object(exporter, 'export_analysis', return_value=result), \
             patch('sys.argv', ['analysis_export.py', '--event', self.event_id, '--format', 'xlsx']), \
             contextlib.redirect_stdout(output):
            exporter.main()
        encoded = json.loads(output.getvalue())
        self.assertEqual(base64.b64decode(encoded['content']), content)
        self.assertNotIn('data', encoded)
        self.assertEqual(encoded['filename'], 'example.xlsx')
        self.assertEqual(list(self.cache.iterdir()), [])


if __name__ == '__main__':
    unittest.main()

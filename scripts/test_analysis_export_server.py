"""Exercise analysis downloads with isolated requests, without generating or saving files."""
from io import BytesIO
from types import SimpleNamespace
import json
import sys
import unittest
from unittest.mock import Mock, patch

import serve_dashboard as server


class AnalysisExportRouteTests(unittest.TestCase):
    def setUp(self):
        self.event_id = 'a' * 24
        self.export = Mock(return_value={
            'data': b'%PDF-test', 'mime': 'application/pdf', 'filename': 'analysis.pdf',
        })
        modules = patch.dict(sys.modules, {'analysis_export': SimpleNamespace(export_analysis=self.export)})
        modules.start()
        self.addCleanup(modules.stop)

    def request(self, path='/api/event-analysis/export', body=None, token=server.TOKEN,
                origin=None, host='127.0.0.1:8765', method='POST'):
        handler = object.__new__(server.Handler)
        handler.path = path
        handler.server = SimpleNamespace(server_port=8765)
        encoded = json.dumps(body if body is not None else {'eventId': self.event_id, 'format': 'pdf'}).encode()
        handler.headers = {'Host': host, 'X-Macro-Token': token, 'Content-Length': str(len(encoded))}
        if origin is not None:
            handler.headers['Origin'] = origin
        handler.rfile = BytesIO(encoded)
        handler.wfile = BytesIO()
        response = {'headers': {}}
        handler.send_response = lambda status: response.update(status=status)
        handler.send_header = lambda name, value: response['headers'].update({name: value})
        handler.end_headers = lambda: None
        getattr(handler, f'do_{method}')()
        response['body'] = handler.wfile.getvalue()
        return response

    def test_download_bytes_and_security_headers(self):
        for export_format, mime, content in (
            ('pdf', 'application/pdf', b'%PDF-test'),
            ('xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', b'PK-workbook'),
        ):
            with self.subTest(export_format=export_format):
                self.export.return_value = {'data': content, 'mime': mime, 'filename': f'analysis.{export_format}'}
                response = self.request(body={'eventId': self.event_id, 'format': export_format})
                self.assertEqual(response['status'], 200)
                self.assertEqual(response['body'], content)
                headers = response['headers']
                self.assertEqual(headers['Content-Type'], mime)
                self.assertEqual(headers['Content-Length'], str(len(content)))
                self.assertEqual(headers['Content-Disposition'], f'attachment; filename="analysis.{export_format}"')
                self.assertEqual(headers['Cache-Control'], 'no-store')
                self.assertEqual(headers['X-Content-Type-Options'], 'nosniff')
                self.assertIn("frame-ancestors 'none'", headers['Content-Security-Policy'])

    def test_download_filename_cannot_inject_headers_or_paths(self):
        self.export.return_value['filename'] = '../analysis"\r\nX-Injected: 1.pdf'
        response = self.request()
        self.assertEqual(response['status'], 200)
        self.assertEqual(response['headers']['Content-Disposition'], 'attachment; filename="analysis___X-Injected__1.pdf"')
        self.assertNotIn('X-Injected', response['headers'])

    def test_request_protection_rejects_before_export(self):
        for options in ({'token': 'wrong'}, {'origin': 'https://foreign.example'}, {'host': 'foreign.example:8765'}):
            with self.subTest(options=options):
                self.assertEqual(self.request(**options)['status'], 403)
        self.export.assert_not_called()

    def test_validation_and_saved_report_failures(self):
        for body in ({'eventId': '../private', 'format': 'pdf'}, {'eventId': [], 'format': 'pdf'},
                     {'eventId': self.event_id, 'format': 'csv'}, {'eventId': self.event_id, 'format': {}}):
            with self.subTest(body=body):
                self.assertEqual(self.request(body=body)['status'], 400)
        self.export.assert_not_called()
        self.export.side_effect = ValueError('Run analysis before exporting.')
        response = self.request()
        self.assertEqual(response['status'], 400)
        self.assertEqual(json.loads(response['body'])['error'], 'Run analysis before exporting.')
        self.export.side_effect = OSError('private filesystem details')
        response = self.request()
        self.assertEqual(response['status'], 503)
        self.assertNotIn('private filesystem', response['body'].decode())

    def test_saved_research_route_returns_snapshot_without_research_call(self):
        with patch('economic_calendar.saved_report', return_value={'event': {'id': self.event_id}}) as saved, \
             patch('economic_calendar.research') as research:
            response = self.request(path=f'/api/event-research?eventId={self.event_id}', method='GET')
            self.assertEqual(response['status'], 200)
            self.assertEqual(json.loads(response['body'])['research']['event']['id'], self.event_id)
            saved.assert_called_once_with(self.event_id)
            research.assert_not_called()
        for event_id in ('', '../file'):
            response = self.request(path=f'/api/event-research?eventId={event_id}', method='GET')
            self.assertEqual(response['status'], 400)


if __name__ == '__main__':
    unittest.main()

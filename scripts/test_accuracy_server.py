"""Exercise HTTP routes and session protection without sockets or real saved data."""
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
import json
import tempfile
import unittest
from unittest.mock import patch
import workspace
import accuracy
import serve_dashboard as server


class AccuracyRouteTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        isolated = patch.object(accuracy, 'LEDGER', Path(temp.name) / 'accuracy.json')
        isolated.start(); self.addCleanup(isolated.stop)
        self.event_id = 'a' * 24
        accuracy.freeze({'id': self.event_id, 'title': 'CPI', 'date': '2020-01-02T12:30:00+00:00', 'timeKnown': True, 'consensus': '0.3%'}, {'predictedValue': '0.2%'}, '2020-01-01T12:00:00+00:00')

    def request(self, path, body=None, token=server.TOKEN):
        handler = object.__new__(server.Handler)
        handler.path = path
        handler.server = SimpleNamespace(server_port=8765)
        encoded = json.dumps(body or {}).encode()
        handler.headers = {'Host': '127.0.0.1:8765', 'X-Macro-Token': token, 'Content-Length': str(len(encoded))}
        handler.rfile = BytesIO(encoded)
        handler.reply = lambda payload, status=200, **kwargs: (status, payload)
        return handler.do_POST() if body is not None else handler.do_GET()

    def test_analytics_and_calendar_routes(self):
        with patch('serve_dashboard.current', return_value={'mode':'current','series':[]}), patch('app_accuracy.report', return_value={'calendar':{'scored':0},'indicators':{'scored':0},'technical':{'total':0}}):
            status, result = self.request('/api/analytics')
            self.assertEqual(status,200)
            self.assertIn('technical',result)
        with patch('economic_calendar.calendar', return_value={'events':[], 'source':'Test provider'}):
            status, result = self.request('/api/calendar')
            self.assertEqual(status,200)
            self.assertEqual(result['source'],'Test provider')
        with patch('economic_calendar.calendar', side_effect=ValueError('unavailable')):
            status, result = self.request('/api/calendar')
            self.assertEqual(status,503)
            self.assertIn('error',result)

    def test_workspace_routes_and_session_protection(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(workspace,'STORE',Path(temporary)/'journal.json'), patch('serve_dashboard.current',return_value={'series':[{'id':'cpi'}]}):
            status,result=self.request('/api/workspace')
            self.assertEqual(status,200)
            self.assertEqual(result['summary']['closed'],0)
            body={'action':'preferences','indicators':['cpi'],'goldTimeframe':'4h','releaseAlertMinutes':15}
            status,_=self.request('/api/workspace',body,token='wrong')
            self.assertEqual(status,403)
            status,result=self.request('/api/workspace',body)
            self.assertEqual(status,200)
            self.assertEqual(result['preferences']['goldTimeframe'],'4h')
            status,result=self.request('/api/workspace',{'action':'open','side':'long','entry':-1})
            self.assertEqual(status,400)
            self.assertIn('error',result)

    def test_read_and_record_actual(self):
        status, result = self.request('/api/accuracy')
        self.assertEqual(status, 200)
        self.assertEqual(result['pending'], 1)
        status, result = self.request('/api/accuracy/actual', {'eventId': self.event_id, 'actual': '0.4%', 'sourceUrl': 'https://www.bls.gov/cpi/'})
        self.assertEqual(status, 200)
        self.assertEqual(result['scored'], 1)
        self.assertAlmostEqual(result['events'][0]['absoluteError'], 0.2)

    def test_session_token_and_invalid_payload(self):
        status, _ = self.request('/api/accuracy/actual', {'eventId': self.event_id, 'actual': '0.4%', 'sourceUrl': 'https://www.bls.gov/'}, token='wrong')
        self.assertEqual(status, 403)
        status, result = self.request('/api/accuracy/actual', {'eventId': [], 'actual': '0.4%', 'sourceUrl': 'https://www.bls.gov/'})
        self.assertEqual(status, 400)
        self.assertIn('error', result)
        self.assertEqual(accuracy.report()['pending'], 1)


if __name__ == '__main__':
    unittest.main()

"""Dashboard HTTP errors that showed up as terminal tracebacks."""
from io import BytesIO
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
import serve_dashboard as server


class DashboardErrorTests(unittest.TestCase):
    def handler(self, path='/api/heartbeat'):
        handler = object.__new__(server.Handler)
        handler.path = path
        handler.server = SimpleNamespace(server_port=8765)
        handler.headers = {'Host': '127.0.0.1:8765'}
        handler.rfile = BytesIO()
        handler.wfile = BytesIO()
        handler.request_version = 'HTTP/1.1'
        handler.requestline = f'GET {path} HTTP/1.1'
        handler.client_address = ('127.0.0.1', 0)
        handler.close_connection = True
        return handler

    def test_heartbeat_returns_json_when_the_check_prints_nothing(self):
        handler = self.handler()
        captured = {}

        def reply(payload, status=200, **kwargs):
            captured['status'] = status
            captured['payload'] = payload
            return status, payload

        handler.reply = reply
        handler.do_GET()
        self.assertEqual(captured['status'], 200)
        self.assertTrue(captured['payload']['ok'])
        self.assertEqual(captured['payload']['checks'], {'dataDir': True, 'imports': True})

    def test_reply_ignores_a_client_that_already_disconnected(self):
        handler = self.handler('/api/release-tape')
        handler.wfile = Mock()
        handler.wfile.write.side_effect = BrokenPipeError(32, 'Broken pipe')
        handler.reply({'events': {}})


if __name__ == '__main__':
    unittest.main()

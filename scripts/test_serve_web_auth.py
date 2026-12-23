"""Password gate and health routes for Cloud Run web mode."""
from io import BytesIO
from types import SimpleNamespace
import json
import unittest
from unittest.mock import patch
import serve_dashboard as server


class WebAuthTests(unittest.TestCase):
    def setUp(self):
        patches = [
            patch.object(server, 'WEB_MODE', True),
            patch.object(server, 'SITE_PASSWORD', 'test-password'),
            patch.object(server, 'SESSION_SECRET', 'session-secret'),
            patch.object(server, 'TOKEN', 'csrf-secret'),
            patch.object(server, 'public_hosts', lambda: {'macro.finhubkh.com', '127.0.0.1', 'localhost'}),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def request(self, path, body=None, host='macro.finhubkh.com', cookie=None, token=None, origin=None):
        handler = object.__new__(server.Handler)
        handler.path = path
        handler.server = SimpleNamespace(server_port=8080)
        headers = {'Host': host}
        if cookie:
            headers['Cookie'] = cookie
        if token is not None:
            headers['X-Macro-Token'] = token
        if origin is not None:
            headers['Origin'] = origin
        encoded = b''
        if body is not None:
            encoded = json.dumps(body).encode()
            headers['Content-Length'] = str(len(encoded))
        handler.headers = headers
        handler.rfile = BytesIO(encoded)
        captured = {}

        def reply(payload, status=200, **kwargs):
            captured['status'] = status
            captured['payload'] = payload
            captured['extra'] = kwargs.get('extra_headers')
            return status, payload

        handler.reply = reply
        if body is not None or path in ('/api/login', '/api/logout'):
            result = handler.do_POST()
        else:
            result = handler.do_GET()
        if 'status' not in captured and result:
            return result[0], result[1], None
        return captured['status'], captured['payload'], captured.get('extra')

    def test_health_open_without_auth(self):
        status, payload, _ = self.request('/api/health')
        self.assertEqual(status, 200)
        self.assertTrue(payload.get('ok'))

    def test_index_shows_login_without_cookie(self):
        status, payload, _ = self.request('/')
        self.assertEqual(status, 200)
        self.assertIn('Site password', payload)

    def test_api_status_requires_auth(self):
        status, payload, _ = self.request('/api/status')
        self.assertEqual(status, 401)
        self.assertIn('error', payload)

    def test_login_sets_cookie_and_status_works(self):
        status, payload, extra = self.request(
            '/api/login',
            body={'password': 'test-password'},
            origin='https://macro.finhubkh.com',
        )
        self.assertEqual(status, 200)
        self.assertTrue(payload.get('success'))
        self.assertTrue(any(h.startswith('Set-Cookie: macro_auth=') for h in (extra or [])))
        cookie = extra[0].split(';', 1)[0].replace('Set-Cookie: ', '')
        with patch.object(server, 'config', return_value={'key': 'x', 'model': 'm'}), \
             patch.object(server, 'current', return_value={'mode': 'current', 'refreshedAt': None}):
            status, payload, _ = self.request('/api/status', cookie=cookie)
            self.assertEqual(status, 200)
            self.assertEqual(payload['csrf'], 'csrf-secret')

    def test_wrong_password_rejected(self):
        status, payload, _ = self.request(
            '/api/login',
            body={'password': 'nope'},
            origin='https://macro.finhubkh.com',
        )
        self.assertEqual(status, 401)


if __name__ == '__main__':
    unittest.main()

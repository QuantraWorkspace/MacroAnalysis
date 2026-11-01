import unittest

import serve_dashboard as server


class OriginAllowListTests(unittest.TestCase):
    def test_allow_list_is_fixed_loopback_for_port(self):
        self.assertEqual(server.allowed_origins(8765), ('http://127.0.0.1:8765', 'http://localhost:8765'))
        self.assertEqual(server.loopback_hosts(9000), ('127.0.0.1:9000', 'localhost:9000'))

    def test_spoofed_host_origin_pair_is_not_in_allow_list(self):
        # Before, Origin was compared with "http://" + Host, so a matching spoofed pair passed the origin check.
        self.assertNotIn('http://evil.example:8765', server.allowed_origins(8765))


if __name__ == '__main__':
    unittest.main()

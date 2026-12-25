"""Background refresh must keep Fed and other TTL feeds current without a click."""
import unittest
from unittest.mock import patch

import serve_dashboard as server


class LiveRefreshTests(unittest.TestCase):
    def test_refresh_cycle_rebuilds_fed_and_fx(self):
        kicked = []
        with patch.object(server, 'kick_fx_scorecards_refresh', side_effect=lambda: kicked.append('fx')), \
             patch.object(server, 'kick_macro_refresh', side_effect=lambda: kicked.append('macro')), \
             patch.object(server, '_macro_snapshot_stale', return_value=True), \
             patch.object(server, '_feed_cache_stale', return_value=True), \
             patch.object(server, 'kick_feed_refresh', side_effect=lambda name: kicked.append(name)):
            server.refresh_live_feeds()
        self.assertIn('fx', kicked)
        self.assertIn('macro', kicked)
        self.assertIn('fed', kicked)
        self.assertIn('liquidity', kicked)
        self.assertIn('gold-drivers', kicked)
        self.assertIn('cme-gold', kicked)


if __name__ == '__main__':
    unittest.main()

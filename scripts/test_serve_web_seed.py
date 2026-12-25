"""Cloud Run seed hydration must keep the original savedAt so stale books are not treated as fresh."""
from datetime import datetime, timezone
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import serve_web


class SeedHydrationTests(unittest.TestCase):
    def test_fed_seed_keeps_original_saved_at(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            seed_dir = root / 'data' / 'seed'
            seed_dir.mkdir(parents=True)
            (root / '.local' / 'cache').mkdir(parents=True)
            original = '2026-12-09T16:19:07+00:00'
            (seed_dir / 'fed.json').write_text(json.dumps({
                'savedAt': original,
                'payload': {'generatedAt': original, 'policy': {'upper': 4.0, 'lower': 3.75}},
            }))
            (seed_dir / 'fx-scorecards.json').write_text(json.dumps({
                'savedAt': '2026-12-19T16:10:06+00:00',
                'payload': {'builtAt': '2026-12-19T16:10:06+00:00'},
            }))
            with patch.object(serve_web, 'ROOT', root):
                serve_web.seed_cache_files()
            cached = json.loads((root / '.local' / 'cache' / 'fed.json').read_text())
            self.assertEqual(cached['savedAt'], original)
            self.assertNotEqual(cached['savedAt'][:10], datetime.now(timezone.utc).date().isoformat())

    def test_fx_series_seed_keeps_original_saved_at(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            seed_dir = root / 'data' / 'seed' / 'fx'
            seed_dir.mkdir(parents=True)
            (root / '.local' / 'cache').mkdir(parents=True)
            original = '2026-12-19T17:39:04+00:00'
            (seed_dir / 'fx-bis-WS_CBPOL_D_AU.json').write_text(json.dumps({
                'savedAt': original,
                'payload': [['2026-12-10', 4.85]],
            }))
            with patch.object(serve_web, 'ROOT', root):
                serve_web.seed_cache_files()
            cached = json.loads((root / '.local' / 'cache' / 'fx-bis-WS_CBPOL_D_AU.json').read_text())
            self.assertEqual(cached['savedAt'], original)
            self.assertEqual(cached['payload'][-1], ['2026-12-10', 4.85])


if __name__ == '__main__':
    unittest.main()

"""Renderer embedding checks using temporary files and mocked builds/database writes."""
from copy import deepcopy
from io import StringIO
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch
import contextlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

import build_dashboard as dashboard


class RendererBuildTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.out = self.root / 'electron' / 'ui'
        self.bundle = self.out / 'dist' / 'renderer.js'
        self.sources = [
            'electron/ui/app.ts', 'electron/ui/features/calendar/research.ts',
            'scripts/build_renderer.ts', 'tsconfig.json',
            'tsconfig.renderer.json', 'package.json', 'package-lock.json',
        ]
        for source in self.sources:
            self.write(source, 'fixture source', 10)
        self.write('electron/ui/template.html', '<style>/*__STYLE__*/</style>'
                   '<script>const DATA = /*__DATA__*/;</script><script>/*__SCRIPT__*/</script>')
        self.write('electron/ui/style.css', 'body { color: navy; }')
        self.write('electron/ui/index.html', 'previous dashboard')
        self.database = ModuleType('database')
        self.database.save_macro_snapshot = Mock()
        self.database.checkpoint_db = Mock()
        for replacement in (
            patch.object(dashboard, 'ROOT', self.root),
            patch.object(dashboard, 'OUT', self.out),
            patch.dict(sys.modules, {'database': self.database}),
        ):
            replacement.start()
            self.addCleanup(replacement.stop)

    def write(self, relative, contents, timestamp=None):
        file = self.root / relative
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(contents)
        if timestamp is not None:
            os.utime(file, (timestamp, timestamp))
        return file

    def successful_build(self, *_args, **_options):
        self.write('electron/ui/dist/renderer.js', 'window.fixture = "rebuilt";', 40)
        return SimpleNamespace(stdout='Built fixture renderer\n')

    def test_current_bundle_needs_no_node_process(self):
        self.write('electron/ui/dist/renderer.js', 'window.fixture = "current";', 20)
        with patch.object(dashboard.subprocess, 'run') as build:
            self.assertEqual(dashboard.ensure_renderer_bundle(), self.bundle)
        build.assert_not_called()

    def test_missing_bundle_and_changed_nested_source_or_build_inputs_rebuild(self):
        with contextlib.redirect_stderr(StringIO()), \
             patch.object(dashboard.subprocess, 'run', side_effect=self.successful_build) as build:
            self.assertEqual(dashboard.ensure_renderer_bundle(), self.bundle)
            build.assert_called_once_with(
                ['node', '--experimental-strip-types', str(self.root / 'scripts' / 'build_renderer.ts')],
                cwd=self.root, check=True, capture_output=True, text=True,
            )
            for changed in self.sources:
                with self.subTest(changed=changed):
                    for source in self.sources:
                        os.utime(self.root / source, (10, 10))
                    self.write('electron/ui/dist/renderer.js', 'old renderer', 20)
                    os.utime(self.root / changed, (30, 30))
                    build.reset_mock()
                    self.assertEqual(dashboard.ensure_renderer_bundle(), self.bundle)
                    build.assert_called_once()
                    self.assertIn('rebuilt', self.bundle.read_text())
                    dashboard.ensure_renderer_bundle()
                    build.assert_called_once()

    def test_render_rebuilds_and_preserves_exact_data_with_script_escaping(self):
        payload = {
            'mode': 'current', 'fingerprint': 'unchanged fixture',
            'series': [{'id': 'cpi', 'name': 'Literal </script><img> & text',
                        'points': [['2026-09-01', 3.72, None]]}],
        }
        original = deepcopy(payload)
        output = StringIO()
        diagnostics = StringIO()
        with contextlib.redirect_stdout(output), \
             contextlib.redirect_stderr(diagnostics), \
             patch.object(dashboard.subprocess, 'run', side_effect=self.successful_build):
            dashboard.render(payload)
        html = (self.out / 'index.html').read_text()
        embedded = re.search(r'const DATA = (.*?);</script>', html).group(1)
        self.assertEqual(json.loads(embedded), original)
        self.assertEqual(payload, original)
        self.assertIn(r'\u003c/script>', embedded)
        self.assertEqual(html.count('</script>'), 2)
        self.assertIn('<script>window.fixture = "rebuilt";</script>', html)
        self.assertNotIn('Built fixture renderer', html)
        self.assertNotIn('Built fixture renderer', output.getvalue())
        self.assertIn('Built fixture renderer', diagnostics.getvalue())
        self.assertFalse((self.out / 'index.html.tmp').exists())
        self.database.save_macro_snapshot.assert_called_once_with('current', original)
        self.database.checkpoint_db.assert_called_once_with()

    def test_failed_or_missing_builder_preserves_previous_dashboard_and_data(self):
        errors = [
            (FileNotFoundError('node'), 'Node.js is unavailable'),
            (subprocess.CalledProcessError(1, ['node'], stderr='Fixture compile failure'),
             'Fixture compile failure'),
            (None, 'did not produce'),
        ]
        for error, message in errors:
            with self.subTest(error=message), \
                 patch.object(dashboard.subprocess, 'run', side_effect=error,
                              return_value=SimpleNamespace(stdout='')):
                with self.assertRaisesRegex(RuntimeError, message):
                    dashboard.render({'series': []})
                self.assertEqual((self.out / 'index.html').read_text(), 'previous dashboard')
                self.assertFalse((self.out / 'index.html.tmp').exists())
                self.database.save_macro_snapshot.assert_not_called()
                self.database.checkpoint_db.assert_not_called()


if __name__ == '__main__':
    unittest.main()

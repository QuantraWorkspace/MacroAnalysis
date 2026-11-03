"""The renderer reaches the local web API only through electron/ui/data/api.ts (one client, one place for headers)."""
import re
from pathlib import Path

UI = Path(__file__).resolve().parents[1] / 'electron' / 'ui'


def test_only_the_api_client_calls_fetch():
    offenders = []
    for path in sorted(UI.rglob('*.ts')):
        rel = path.relative_to(UI).as_posix()
        if rel.startswith('dist/') or rel == 'data/api.ts' or rel.endswith('.d.ts'):
            continue
        for n, line in enumerate(path.read_text().splitlines(), 1):
            if re.search(r'(?<![\w.])fetch\(', line):
                offenders.append(f'{rel}:{n}')
    assert offenders == []

"""Validate and run a whitelisted feed script (see feeds.json) as a subprocess with argv, never a shell."""
import json
import re
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[3] / 'scripts'      # feeds.json and the whitelisted entry scripts
REGISTRY = json.loads((SCRIPTS / 'feeds.json').read_text())


def argv_for(name, args):
    spec = REGISTRY.get(name)
    if not spec or name.startswith('_'):
        raise ValueError('Unknown feed.')
    args = [str(a) for a in (args or [])]
    allowed = []
    for a in args:
        if a in spec.get('flags', []) or a in spec.get('commands', []) or (spec.get('series') and re.fullmatch(r'[A-Z0-9]{2,20}', a)):
            allowed.append(a)
        else:
            raise ValueError('Argument not allowed for this feed.')
    return [sys.executable, str(SCRIPTS / spec['script']), *allowed], spec['timeoutMs'] / 1000


def run(name, args=None, stdin=None):
    cmd, timeout = argv_for(name, args)
    out = subprocess.run(cmd, input=json.dumps(stdin) if stdin is not None else '', capture_output=True, text=True, timeout=timeout).stdout
    return json.loads(out)

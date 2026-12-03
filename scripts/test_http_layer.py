"""Every backend network call goes through http_util (open_url / http_get): no other module uses urlopen."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_only_http_util_uses_urlopen():
    files = [*ROOT.joinpath('py', 'macro_terminal').rglob('*.py'), *ROOT.joinpath('scripts').glob('*.py')]
    offenders = [p.relative_to(ROOT).as_posix() for p in files
                 if p.name != 'http_util.py' and not p.name.startswith('test_') and 'urlopen' in p.read_text()]
    assert offenders == []

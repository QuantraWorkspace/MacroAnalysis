"""cross_asset.build publishes COMEX GC=F beside XAUS gold so the desk can pick the fresher daily quote."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))

import cross_asset


def test_build_includes_gold_futures_quote_and_changes():
    spot = [('2026-12-17', 3734.6), ('2026-12-18', 3677.9)]
    futures = [('2026-12-23', 3618.6), ('2026-12-24', 3668.6)]
    out = cross_asset.build({}, spot, gold_futures=futures)
    fut = out['goldFutures']
    assert out['gold']['date'] == '2026-12-18'
    assert out['gold']['value'] == 3677.9
    assert fut['available'] is True
    assert fut['date'] == '2026-12-24'
    assert fut['value'] == 3668.6
    assert fut['source'] == 'GC=F'
    assert fut['changes']['1d'] == round((3668.6 / 3618.6 - 1) * 100, 3)


def test_build_marks_missing_gold_futures_unavailable():
    out = cross_asset.build({}, [('2026-12-18', 3677.9)], gold_futures=[])
    assert out['goldFutures']['available'] is False

from log_util import warn
from datetime import datetime, date
from collections import Counter
import json
import math
import subprocess
import sys
import openpyxl
from indicators import SPECS
from config import ROOT
SOURCE = ROOT / "data/Endogenous_Driver_Analysis - USD.xlsx"
OUT = ROOT / "web"

def ensure_renderer_bundle():
    """Rebuild changed renderer sources before embedding them, including live refreshes."""
    bundle = OUT / "dist" / "renderer.js"
    sources = list(OUT.rglob("*.ts")) + [
        ROOT / "scripts" / "build_renderer.ts",
        ROOT / "tsconfig.json",
        ROOT / "tsconfig.renderer.json",
        ROOT / "package.json",
        ROOT / "package-lock.json",
    ]
    newest_source = max((source.stat().st_mtime_ns for source in sources if source.exists()), default=0)  # none in an install
    if bundle.exists() and bundle.stat().st_mtime_ns >= newest_source:
        return bundle
    try:
        result = subprocess.run(
            ["node", "--experimental-strip-types", str(ROOT / "scripts" / "build_renderer.ts")],
            cwd=ROOT, check=True, capture_output=True, text=True,
        )
    except FileNotFoundError as error:
        raise RuntimeError("The renderer needs rebuilding, but Node.js is unavailable. Install Node.js, run npm install, then retry.") from error
    except subprocess.CalledProcessError as error:
        detail = (error.stderr or error.stdout or "Unknown renderer build error").strip()
        raise RuntimeError(f"The dashboard was not updated because the renderer build failed:\n{detail}") from error
    if not bundle.exists():
        raise RuntimeError("The renderer build did not produce web/dist/renderer.js; the dashboard was not updated.")
    if result.stdout.strip():
        print(result.stdout.strip(), file=sys.stderr)
    return bundle

def build_archive():
    wb = openpyxl.load_workbook(SOURCE, read_only=True, data_only=True)
    def offset_month(d, offset):
        ordinal = d.year * 12 + d.month - 1 + offset
        return date(ordinal // 12, ordinal % 12 + 1, 1).isoformat()

    extracted = {}
    for sheet in dict.fromkeys(spec[3] for spec in SPECS):
        entries = []
        skipped = 0
        for a, b in wb[sheet].iter_rows(max_col=2):
            if not isinstance(a.value, datetime):
                continue
            if not isinstance(b.value, (int, float)) or isinstance(b.value, bool) or not math.isfinite(b.value):
                skipped += 1
                continue
            entries.append((a.value.date().isoformat(), float(b.value), b.coordinate))
        counts = Counter(x[0][:7] for x in entries)
        assert all(n == 1 for n in counts.values()), f'Duplicate dates in {sheet}'
        extracted[sheet] = (sorted(entries), skipped)

    wb.close()
    series = []
    for sid, group, name, sheet, transform, unit, decimals, url, note in SPECS:
        rows, skipped = extracted[sheet]
        lookup = {d: v for d, v, cell in rows}
        points = []
        for d, value, cell in rows:
            comparison = None
            if transform in ('yoy', 'change'):
                comparison = offset_month(date.fromisoformat(d), -12 if transform == 'yoy' else -1)
                prior = lookup.get(comparison)
                if prior is None or (transform == 'yoy' and prior == 0):
                    continue
                result = (value / prior - 1) * 100 if transform == 'yoy' else value - prior
            else:
                result = value * {'level': 1, 'percent': 100, 'millions': .001, 'trillions': .000001}[transform]
            points.append([d, round(result, 9), cell, value, comparison])
        assert points, sid
        step = 3 if sid in ('gdp', 'fedassets') else 1
        gaps = [points[i][0] for i in range(1, len(points)) if offset_month(date.fromisoformat(points[i-1][0]), step)[:7] != points[i][0][:7]]
        series.append(dict(id=sid, group=group, name=name, sheet=sheet, transform=transform,
            unit=unit, decimals=decimals, url=url, note=note, points=points, step=step,
            skipped=skipped, gaps=gaps, rawStart=rows[0][0], rawEnd=rows[-1][0]))

    return dict(source=SOURCE.name, mode="archive", built=date.today().isoformat(), series=series, latest=max(s["points"][-1][0] for s in series), earliest=min(s["points"][0][0] for s in series))

def render(payload):
    OUT.mkdir(exist_ok=True)
    renderer = ensure_renderer_bundle().read_text()
    html = (OUT / "template.html").read_text().replace("/*__DATA__*/", json.dumps(payload, separators=(",", ":")).replace("<", "\\u003c"))
    html = html.replace("/*__STYLE__*/", (OUT / "style.css").read_text()).replace("/*__SCRIPT__*/", renderer)
    temp = OUT / "index.html.tmp"
    temp.write_text(html)
    temp.replace(OUT / "index.html")
    try:
        from database import save_macro_snapshot, checkpoint_db
        save_macro_snapshot('current', payload)
        checkpoint_db()
    except Exception as error:
        warn('build_dashboard', error)
    print(f"Built {len(payload['series'])} indicators")

if __name__ == "__main__":
    try:
        from database import get_macro_snapshot, save_macro_snapshot, checkpoint_db
        db_current = get_macro_snapshot('current')
    except Exception:
        db_current = None

    if "--archive" in sys.argv:
        payload = build_archive()
    elif db_current:
        payload = db_current
    else:
        current_file = OUT / "current.json"
        payload = json.loads(current_file.read_text()) if current_file.exists() else build_archive()

    if payload.get("mode") == "archive":
        try:
            save_macro_snapshot('archive', payload)
            checkpoint_db()
        except Exception as error:
            warn('build_dashboard', error)

    try:
        from vintages import attach
        attach(payload, fetch=False)
    except Exception as error:
        warn('vintages', error)
    render(payload)
    current_tmp = OUT / "current.json.tmp"
    current_tmp.write_text(json.dumps(payload, indent=2, allow_nan=False))
    current_tmp.replace(OUT / "current.json")

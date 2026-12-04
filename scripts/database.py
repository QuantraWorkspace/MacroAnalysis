"""Institutional SQLite Database Engine for Quantra Terminal (quantra.db).

Provides high-performance, single-file ACID persistence for:
1. Economic calendar events and schedules
2. Event research, predictions, and post-release forensic analyses
3. Econometric forecast runs and indicator predictions
4. Macro series and time-series observations
5. User settings and state
"""

from log_util import warn
import os
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from config import DATA_HOME, LOCAL_DIR, ROOT
# QUANTRA_DB_PATH lets tests and demo captures use a scratch database instead of data/quantra.db.
DB_PATH = Path(os.environ['QUANTRA_DB_PATH']) if os.environ.get('QUANTRA_DB_PATH') else DATA_HOME / 'data' / 'quantra.db'


_INITIALIZED = set()


def get_connection(db_path=None, _skip_init=False):
    path = Path(db_path) if db_path else DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    # Create the schema the first time a database is opened in this process, so a
    # fresh clone (no data/quantra.db) works without a separate setup step.
    if not _skip_init and str(path.resolve()) not in _INITIALIZED:
        init_db(path)
    conn = sqlite3.connect(str(path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    # High-concurrency WAL mode configuration
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


def init_db(db_path=None):
    """Initialize database schema with all required tables and indexes."""
    path = Path(db_path) if db_path else DB_PATH
    _INITIALIZED.add(str(path.resolve()))
    with get_connection(path, _skip_init=True) as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS calendar_events (
            id TEXT PRIMARY KEY,
            date TEXT NOT NULL,
            date_et TEXT,
            time_known INTEGER DEFAULT 1,
            country TEXT NOT NULL DEFAULT 'USD',
            currency TEXT NOT NULL DEFAULT 'USD',
            title TEXT NOT NULL,
            impact TEXT,
            consensus TEXT,
            previous TEXT,
            actual TEXT,
            source_url TEXT,
            fetched_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_calendar_date ON calendar_events(date);
        CREATE INDEX IF NOT EXISTS idx_calendar_title ON calendar_events(title);

        CREATE TABLE IF NOT EXISTS event_research (
            event_id TEXT PRIMARY KEY,
            event_signature TEXT,
            generated_at TEXT NOT NULL,
            research_started_at TEXT,
            model TEXT,
            predicted_value TEXT,
            gold_direction TEXT,
            actual_value TEXT,
            prediction_outcome TEXT,
            why_wrong TEXT,
            is_post_release INTEGER DEFAULT 0,
            blocks_json TEXT NOT NULL,
            sources_json TEXT NOT NULL,
            search_queries_json TEXT,
            search_suggestions_html TEXT,
            pre_release_blocks_json TEXT,
            data_fingerprint TEXT,
            kind TEXT,
            FOREIGN KEY (event_id) REFERENCES calendar_events(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_research_outcome ON event_research(prediction_outcome);
        CREATE INDEX IF NOT EXISTS idx_research_post_release ON event_research(is_post_release);

        CREATE TABLE IF NOT EXISTS forecast_runs (
            run_id TEXT PRIMARY KEY,
            generated_at TEXT NOT NULL,
            model TEXT NOT NULL,
            outlook TEXT NOT NULL,
            kind TEXT,
            range_label TEXT,
            data_fingerprint TEXT,
            summary_json TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_forecast_runs_date ON forecast_runs(generated_at);

        CREATE TABLE IF NOT EXISTS forecast_predictions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id TEXT NOT NULL,
            indicator_id TEXT NOT NULL,
            name TEXT NOT NULL,
            unit TEXT,
            decimals INTEGER,
            target_date TEXT NOT NULL,
            last_date TEXT,
            last_value REAL,
            estimate REAL NOT NULL,
            low REAL,
            high REAL,
            baseline REAL,
            baseline_mae REAL,
            baseline_count INTEGER,
            reason TEXT,
            risk TEXT,
            derived INTEGER DEFAULT 0,
            FOREIGN KEY (run_id) REFERENCES forecast_runs(run_id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_forecast_ind ON forecast_predictions(indicator_id, target_date);

        CREATE TABLE IF NOT EXISTS macro_series (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            group_name TEXT,
            unit TEXT,
            decimals INTEGER,
            frequency TEXT,
            source_sheet TEXT,
            transform TEXT,
            provider TEXT,
            series_id TEXT,
            updated_at TEXT
        );

        CREATE TABLE IF NOT EXISTS macro_observations (
            series_id TEXT NOT NULL,
            observation_date TEXT NOT NULL,
            value REAL NOT NULL,
            PRIMARY KEY (series_id, observation_date),
            FOREIGN KEY (series_id) REFERENCES macro_series(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_obs_date ON macro_observations(observation_date);

        CREATE TABLE IF NOT EXISTS user_settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS macro_snapshots (
            id TEXT PRIMARY KEY,
            payload_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """)
        conn.commit()


# -----------------------------------------------------------------------------
# CALENDAR REPOSITORY
# -----------------------------------------------------------------------------
def upsert_calendar_events(events, fetched_at=None, db_path=None):
    if not events:
        return
    now_iso = (fetched_at or datetime.now(timezone.utc)).isoformat() if isinstance(fetched_at, datetime) else (fetched_at or datetime.now(timezone.utc).isoformat())
    with get_connection(db_path) as conn:
        for ev in events:
            conn.execute("""
            INSERT INTO calendar_events (
                id, date, date_et, time_known, country, currency, title, impact, consensus, previous, actual, source_url, fetched_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                date=excluded.date,
                date_et=excluded.date_et,
                time_known=excluded.time_known,
                impact=excluded.impact,
                consensus=excluded.consensus,
                previous=excluded.previous,
                actual=CASE WHEN COALESCE(excluded.actual, '') <> '' THEN excluded.actual ELSE calendar_events.actual END,
                source_url=excluded.source_url,
                fetched_at=excluded.fetched_at,
                updated_at=excluded.updated_at
            """, (
                ev['id'],
                ev.get('date', ''),
                ev.get('dateET', ''),
                1 if ev.get('timeKnown', True) else 0,
                ev.get('country', 'USD'),
                ev.get('currency', 'USD'),
                ev.get('title', ''),
                ev.get('impact', ''),
                ev.get('consensus', ''),
                ev.get('previous', ''),
                ev.get('actual', ''),
                ev.get('sourceUrl', ''),
                now_iso,
                now_iso
            ))
        conn.commit()


def get_calendar_events(db_path=None):
    with get_connection(db_path) as conn:
        rows = conn.execute("SELECT id, date, date_et, time_known, country, currency, title, impact, consensus, previous, actual, source_url, fetched_at, updated_at FROM calendar_events ORDER BY date ASC").fetchall()
        events = []
        for r in rows:
            events.append({
                'id': r['id'],
                'date': r['date'],
                'dateET': r['date_et'],
                'timeKnown': bool(r['time_known']),
                'country': r['country'],
                'currency': r['currency'],
                'title': r['title'],
                'impact': r['impact'],
                'consensus': r['consensus'],
                'previous': r['previous'],
                'actual': r['actual'],
                'sourceUrl': r['source_url']
            })
        return events


# -----------------------------------------------------------------------------
# EVENT RESEARCH & POST-MORTEM REPOSITORY
# -----------------------------------------------------------------------------
def save_event_research(research, db_path=None):
    event_id = research.get('eventId')
    if not event_id:
        return
    ev = research.get('event')
    if ev:
        upsert_calendar_events([ev], fetched_at=research.get('calendarFetchedAt'), db_path=db_path)

    now_iso = datetime.now(timezone.utc).isoformat()
    blocks_json = json.dumps(research.get('blocks') or [])
    sources_json = json.dumps(research.get('sources') or [])
    queries_json = json.dumps(research.get('searchQueries') or [])
    pre_blocks_json = json.dumps(research.get('preReleaseBlocks') or []) if research.get('preReleaseBlocks') else None

    with get_connection(db_path) as conn:
        conn.execute("""
        INSERT INTO event_research (
            event_id, event_signature, generated_at, research_started_at, model,
            predicted_value, gold_direction, actual_value, prediction_outcome, why_wrong,
            is_post_release, blocks_json, sources_json, search_queries_json, search_suggestions_html,
            pre_release_blocks_json, data_fingerprint, kind
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(event_id) DO UPDATE SET
            event_signature=coalesce(excluded.event_signature, event_research.event_signature),
            generated_at=excluded.generated_at,
            research_started_at=coalesce(excluded.research_started_at, event_research.research_started_at),
            model=coalesce(excluded.model, event_research.model),
            predicted_value=coalesce(excluded.predicted_value, event_research.predicted_value),
            gold_direction=coalesce(excluded.gold_direction, event_research.gold_direction),
            actual_value=coalesce(excluded.actual_value, event_research.actual_value),
            prediction_outcome=coalesce(excluded.prediction_outcome, event_research.prediction_outcome),
            why_wrong=coalesce(excluded.why_wrong, event_research.why_wrong),
            is_post_release=max(excluded.is_post_release, event_research.is_post_release),
            blocks_json=excluded.blocks_json,
            sources_json=excluded.sources_json,
            search_queries_json=coalesce(excluded.search_queries_json, event_research.search_queries_json),
            search_suggestions_html=coalesce(excluded.search_suggestions_html, event_research.search_suggestions_html),
            pre_release_blocks_json=coalesce(excluded.pre_release_blocks_json, event_research.pre_release_blocks_json),
            data_fingerprint=coalesce(excluded.data_fingerprint, event_research.data_fingerprint),
            kind=excluded.kind
        """, (
            event_id,
            research.get('eventSignature'),
            research.get('generatedAt') or now_iso,
            research.get('researchStartedAt'),
            research.get('model'),
            research.get('predictedValue'),
            research.get('goldDirection'),
            research.get('actualValue'),
            research.get('predictionOutcome'),
            research.get('whyWrong'),
            1 if research.get('isPostRelease') else 0,
            blocks_json,
            sources_json,
            queries_json,
            research.get('searchSuggestionsHtml', ''),
            pre_blocks_json,
            research.get('dataFingerprint'),
            research.get('kind', 'Intelligent Engine analysis')
        ))
        conn.commit()


def get_event_research(event_id, db_path=None):
    with get_connection(db_path) as conn:
        r = conn.execute("""
            SELECT er.*, ce.title, ce.date, ce.impact, ce.consensus, ce.previous, ce.source_url
            FROM event_research er
            LEFT JOIN calendar_events ce ON er.event_id = ce.id
            WHERE er.event_id = ?
        """, (event_id,)).fetchone()
        if not r:
            return None
        return {
            'eventId': r['event_id'],
            'eventSignature': r['event_signature'],
            'generatedAt': r['generated_at'],
            'researchStartedAt': r['research_started_at'],
            'model': r['model'],
            'predictedValue': r['predicted_value'],
            'goldDirection': r['gold_direction'],
            'actualValue': r['actual_value'],
            'predictionOutcome': r['prediction_outcome'],
            'whyWrong': r['why_wrong'],
            'isPostRelease': bool(r['is_post_release']),
            'blocks': json.loads(r['blocks_json']) if r['blocks_json'] else [],
            'sources': json.loads(r['sources_json']) if r['sources_json'] else [],
            'searchQueries': json.loads(r['search_queries_json']) if r['search_queries_json'] else [],
            'searchSuggestionsHtml': r['search_suggestions_html'],
            'preReleaseBlocks': json.loads(r['pre_release_blocks_json']) if r['pre_release_blocks_json'] else None,
            'dataFingerprint': r['data_fingerprint'],
            'kind': r['kind'],
            'event': {
                'id': r['event_id'],
                'title': r['title'],
                'date': r['date'],
                'impact': r['impact'],
                'consensus': r['consensus'],
                'previous': r['previous'],
                'sourceUrl': r['source_url']
            } if r['title'] else None
        }


def get_trailing_post_mortems_from_db(event_title, exclude_event_id=None, limit=3, db_path=None):
    """Retrieve historical post-mortems using SQL keyword matching for adaptive auto-calibration."""
    import re
    title_clean = (event_title or '').lower().strip()
    tokens = [t for t in re.findall(r'\b[a-z]{3,}\b', title_clean) if t not in {'usd', 'the', 'and', 'for', 'release'}]

    with get_connection(db_path) as conn:
        query = """
            SELECT er.predicted_value, er.actual_value, er.prediction_outcome, er.why_wrong,
                   ce.title, ce.date, ce.date_et, er.event_id
            FROM event_research er
            JOIN calendar_events ce ON er.event_id = ce.id
            WHERE (er.is_post_release = 1 OR er.actual_value IS NOT NULL OR er.why_wrong IS NOT NULL)
        """
        params = []
        if exclude_event_id:
            query += " AND er.event_id != ?"
            params.append(exclude_event_id)
        query += " ORDER BY ce.date DESC"

        rows = conn.execute(query, params).fetchall()
        matches = []
        for r in rows:
            hist_title = (r['title'] or '').lower().strip()
            hist_tokens = set(re.findall(r'\b[a-z]{3,}\b', hist_title))
            overlap = sum(1 for t in tokens if t in hist_tokens)
            if overlap >= 2 or (title_clean and title_clean == hist_title):
                date_str = r['date_et'] or (r['date'][:10] if r['date'] else '')
                matches.append({
                    'date': date_str,
                    'title': r['title'],
                    'predicted': r['predicted_value'],
                    'actual': r['actual_value'],
                    'outcome': r['prediction_outcome'],
                    'whyWrong': r['why_wrong']
                })
                if len(matches) >= limit:
                    break
        return matches


# -----------------------------------------------------------------------------
# FORECAST RUNS REPOSITORY
# -----------------------------------------------------------------------------
def save_forecast_run(run_id, forecast_data, db_path=None):
    clean_summary = {
        'outlook': forecast_data.get('outlook'),
        'predictions': forecast_data.get('predictions'),
        'generatedAt': forecast_data.get('generatedAt'),
        'model': forecast_data.get('model'),
        'kind': forecast_data.get('kind', 'Intelligent Engine estimates'),
        'rangeLabel': forecast_data.get('rangeLabel', 'Uncalibrated scenario range'),
        'dataFingerprint': forecast_data.get('dataFingerprint'),
        'check': forecast_data.get('check')
    }

    with get_connection(db_path) as conn:
        conn.execute("""
        INSERT INTO forecast_runs (
            run_id, generated_at, model, outlook, kind, range_label, data_fingerprint, summary_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(run_id) DO UPDATE SET
            generated_at=excluded.generated_at,
            model=excluded.model,
            outlook=excluded.outlook,
            kind=excluded.kind,
            summary_json=excluded.summary_json
        """, (
            run_id,
            forecast_data.get('generatedAt', datetime.now(timezone.utc).isoformat()),
            forecast_data.get('model', 'Intelligent Engine'),
            forecast_data.get('outlook', ''),
            forecast_data.get('kind', 'Intelligent Engine estimates'),
            forecast_data.get('rangeLabel', 'Uncalibrated scenario range'),
            forecast_data.get('dataFingerprint', ''),
            json.dumps(clean_summary)
        ))

        # Insert predictions
        conn.execute("DELETE FROM forecast_predictions WHERE run_id = ?", (run_id,))
        for p in forecast_data.get('predictions', []):
            conn.execute("""
            INSERT INTO forecast_predictions (
                run_id, indicator_id, name, unit, decimals, target_date, last_date,
                last_value, estimate, low, high, baseline, baseline_mae, baseline_count,
                reason, risk, derived
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                run_id,
                p['id'],
                p.get('name', ''),
                p.get('unit', ''),
                p.get('decimals', 2),
                p.get('target_date', ''),
                p.get('last_date', ''),
                p.get('last_value'),
                p.get('estimate', 0.0),
                p.get('low', 0.0),
                p.get('high', 0.0),
                p.get('baseline', 0.0),
                p.get('baseline_mae', 0.0),
                p.get('baseline_count', 0),
                p.get('reason', ''),
                p.get('risk', ''),
                1 if p.get('derived') else 0
            ))
        conn.commit()


def get_latest_forecast_run(db_path=None):
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT summary_json FROM forecast_runs ORDER BY generated_at DESC LIMIT 1").fetchone()
        if row:
            return json.loads(row['summary_json'])
    return None


# -----------------------------------------------------------------------------
# MACRO TIME-SERIES REPOSITORY
# -----------------------------------------------------------------------------
def sync_macro_series_to_db(data_payload, db_path=None):
    """Synchronize full macro series metadata and observations into SQLite."""
    if not data_payload or 'series' not in data_payload:
        return 0
    now_iso = datetime.now(timezone.utc).isoformat()
    total_obs = 0
    with get_connection(db_path) as conn:
        for s in data_payload['series']:
            conn.execute("""
            INSERT INTO macro_series (
                id, name, group_name, unit, decimals, frequency, source_sheet, transform, provider, series_id, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name=excluded.name,
                group_name=excluded.group_name,
                unit=excluded.unit,
                decimals=excluded.decimals,
                frequency=excluded.frequency,
                updated_at=excluded.updated_at
            """, (
                s['id'],
                s.get('name', ''),
                s.get('group', ''),
                s.get('unit', ''),
                s.get('decimals', 2),
                s.get('frequency', 'Monthly'),
                s.get('sheet', ''),
                s.get('transform', ''),
                s.get('provider', 'FRED'),
                s.get('seriesId', s['id']),
                now_iso
            ))

            obs_rows = []
            for pt in s.get('points', []):
                if len(pt) >= 2 and pt[0] and pt[1] is not None:
                    obs_rows.append((s['id'], pt[0], float(pt[1])))

            if obs_rows:
                conn.executemany("""
                INSERT INTO macro_observations (series_id, observation_date, value)
                VALUES (?, ?, ?)
                ON CONFLICT(series_id, observation_date) DO UPDATE SET value=excluded.value
                """, obs_rows)
                total_obs += len(obs_rows)
        conn.commit()
    return total_obs


def save_macro_snapshot(snapshot_id, payload, db_path=None):
    """Store complete macro dataset snapshot and sync observations into SQLite."""
    if not payload:
        return
    now_iso = datetime.now(timezone.utc).isoformat()
    payload_str = json.dumps(payload, separators=(',', ':')) if not isinstance(payload, str) else payload
    with get_connection(db_path) as conn:
        conn.execute("""
        INSERT INTO macro_snapshots (id, payload_json, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            payload_json=excluded.payload_json,
            updated_at=excluded.updated_at
        """, (snapshot_id, payload_str, now_iso))
        conn.commit()

    if isinstance(payload, dict) and 'series' in payload:
        try:
            sync_macro_series_to_db(payload, db_path=db_path)
        except Exception as error:
            warn('database', error)


def get_macro_snapshot(snapshot_id='current', db_path=None):
    """Retrieve full macro dataset snapshot directly from SQLite."""
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT payload_json FROM macro_snapshots WHERE id = ?", (snapshot_id,)).fetchone()
        if row:
            try:
                return json.loads(row['payload_json'])
            except Exception:
                return None
    return None


def get_user_setting(key, db_path=None):
    """Retrieve user setting from SQLite."""
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT value FROM user_settings WHERE key = ?", (key,)).fetchone()
        if row:
            try:
                return json.loads(row['value'])
            except Exception:
                return row['value']
    return None


def save_user_setting(key, value, db_path=None):
    """Save user setting in SQLite."""
    now_iso = datetime.now(timezone.utc).isoformat()
    val_str = json.dumps(value) if not isinstance(value, str) else value
    with get_connection(db_path) as conn:
        conn.execute("""
        INSERT INTO user_settings (key, value, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET
            value=excluded.value,
            updated_at=excluded.updated_at
        """, (key, val_str, now_iso))
        conn.commit()


def get_all_user_settings(db_path=None):
    """Retrieve all user settings from SQLite."""
    with get_connection(db_path) as conn:
        rows = conn.execute("SELECT key, value FROM user_settings").fetchall()
        settings = {}
        for r in rows:
            try:
                settings[r['key']] = json.loads(r['value'])
            except Exception:
                settings[r['key']] = r['value']
        return settings


def checkpoint_db(db_path=None):
    """Flush WAL write buffer into the main SQLite database file."""
    with get_connection(db_path) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")


# -----------------------------------------------------------------------------
# AUTOMATED MIGRATION FROM EXISTING JSON FILES
# -----------------------------------------------------------------------------
def migrate_existing_data(db_path=None):
    """Scan existing .local and data JSON files and ingest them into quantra.db."""
    init_db(db_path)
    count_events = 0
    count_research = 0
    count_forecasts = 0
    count_observations = 0

    # 1. Migrate Macro Series & Snapshots
    for sid, rel_path in [('current', ROOT / 'electron' / 'ui' / 'current.json'),
                         ('current_data', ROOT / 'electron' / 'ui' / 'data.json'),
                         ('archive', ROOT / 'electron' / 'ui' / 'archive.json')]:
        if rel_path.exists():
            try:
                data_json = json.loads(rel_path.read_text(encoding='utf-8'))
                save_macro_snapshot(sid, data_json, db_path=db_path)
                if sid == 'current':
                    count_observations = sync_macro_series_to_db(data_json, db_path=db_path)
            except Exception as e:
                print(f"[Migration] Note: {rel_path.name} migration skipped: {e}")

    # 2. Migrate Calendar
    cal_file = LOCAL_DIR / 'calendar' / 'calendar.json'
    if cal_file.exists():
        try:
            cal_data = json.loads(cal_file.read_text(encoding='utf-8'))
            events = cal_data.get('events', [])
            upsert_calendar_events(events, fetched_at=cal_data.get('fetchedAt'), db_path=db_path)
            count_events += len(events)
        except Exception as e:
            print(f"[Migration] Note: calendar.json migration skipped: {e}")

    # 3. Migrate Researched Events & Post-Mortems
    research_dir = LOCAL_DIR / 'calendar' / 'research'
    if research_dir.exists():
        for f in research_dir.glob('*.json'):
            try:
                r_data = json.loads(f.read_text(encoding='utf-8'))
                if isinstance(r_data, dict) and r_data.get('eventId'):
                    save_event_research(r_data, db_path=db_path)
                    count_research += 1
            except Exception:
                continue

    # 4. Migrate Forecasts
    forecast_ui = ROOT / 'electron' / 'ui' / 'forecast.json'
    if forecast_ui.exists():
        try:
            f_data = json.loads(forecast_ui.read_text(encoding='utf-8'))
            if isinstance(f_data, dict) and f_data.get('predictions'):
                run_id = 'initial-baseline'
                save_forecast_run(run_id, f_data, db_path=db_path)
                count_forecasts += 1
        except Exception as error:
            warn('database', error)

    forecasts_dir = LOCAL_DIR / 'forecasts'
    if forecasts_dir.exists():
        for f in forecasts_dir.glob('*.json'):
            try:
                f_data = json.loads(f.read_text(encoding='utf-8'))
                if isinstance(f_data, dict) and f_data.get('predictions'):
                    save_forecast_run(f.stem, f_data, db_path=db_path)
                    count_forecasts += 1
            except Exception:
                continue

    checkpoint_db(db_path)
    return {
        'events': count_events,
        'research': count_research,
        'forecasts': count_forecasts,
        'observations': count_observations
    }


if __name__ == '__main__':
    import sys
    if len(sys.argv) > 1:
        cmd = sys.argv[1]
        if cmd == 'get-macro-snapshot':
            sid = sys.argv[2] if len(sys.argv) > 2 else 'current'
            res = get_macro_snapshot(sid)
            print(json.dumps(res) if res else '{}')
            sys.exit(0)
        elif cmd == 'save-macro-snapshot':
            sid = sys.argv[2] if len(sys.argv) > 2 else 'current'
            raw = sys.stdin.read()
            if raw:
                try:
                    payload = json.loads(raw)
                    save_macro_snapshot(sid, payload)
                    checkpoint_db()
                    print(json.dumps({"success": True}))
                except Exception as e:
                    print(json.dumps({"success": False, "error": str(e)}))
            sys.exit(0)
        elif cmd == 'get-forecast':
            res = get_latest_forecast_run()
            print(json.dumps(res) if res else '{}')
            sys.exit(0)
        elif cmd == 'get-setting':
            key = sys.argv[2] if len(sys.argv) > 2 else ''
            res = get_user_setting(key)
            print(json.dumps(res))
            sys.exit(0)
        elif cmd == 'save-setting':
            key = sys.argv[2] if len(sys.argv) > 2 else ''
            val = sys.argv[3] if len(sys.argv) > 3 else ''
            save_user_setting(key, val)
            checkpoint_db()
            print(json.dumps({"success": True}))
            sys.exit(0)
        elif cmd == 'get-all-settings':
            res = get_all_user_settings()
            print(json.dumps(res))
            sys.exit(0)
        elif cmd == 'migrate':
            stats = migrate_existing_data()
            print(json.dumps(stats))
            sys.exit(0)

    print(f"Initializing Quantra SQLite Database at: {DB_PATH}")
    stats = migrate_existing_data()
    print(f"Migration completed successfully! Ingested into {DB_PATH}:")
    print(f" - Macro Series Observations: {stats['observations']}")
    print(f" - Calendar Events: {stats['events']}")
    print(f" - Research & Post-Mortems: {stats['research']}")
    print(f" - Forecast Runs: {stats['forecasts']}")

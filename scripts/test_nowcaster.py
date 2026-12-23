"""Tests for pure-NumPy quantitative nowcasters, sklearn Ridge equivalence, walk-forward backtests, and zero look-ahead leakage."""
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from sklearn.linear_model import Ridge

import leading_indicators as li
import nowcaster as nc


def _monthly_dates(start_year, count):
    return [f'{start_year + (i // 12):04d}-{(i % 12) + 1:02d}-01' for i in range(count)]


def _quarterly_dates(start_year, count):
    return [f'{start_year + (i // 4):04d}-{((i % 4) * 3) + 1:02d}-01' for i in range(count)]


def _weekly_dates(start_date, count):
    d0 = date.fromisoformat(start_date)
    return [(d0 + timedelta(days=7 * i)).isoformat() for i in range(count)]


def _build_family_fixtures(family):
    """Build deterministic offline FRED/ALFRED-vintage fixtures for all 7 Tier-1 families."""
    months = _monthly_dates(2021, 60)

    if family == 'cpi':
        # Monthly index series driven by shelter, used cars, food, gas, crude
        cpi, shelter, used, food, gas, wti = [260.0], [330.0], [150.0], [270.0], [], []
        for i in range(1, 60):
            s_chg = 0.003 + 0.001 * np.sin(i / 4.0)
            u_chg = 0.002 * np.cos(i / 3.0)
            f_chg = 0.002 + 0.0005 * np.sin(i / 5.0)
            shelter.append(round(shelter[-1] * (1.0 + s_chg), 4))
            used.append(round(used[-1] * (1.0 + u_chg), 4))
            food.append(round(food[-1] * (1.0 + f_chg), 4))
            cpi_chg = 0.001 + 0.55 * s_chg + 0.15 * u_chg + 0.25 * f_chg + 0.0002 * np.sin(i)
            cpi.append(round(cpi[-1] * (1.0 + cpi_chg), 4))
        for i, d in enumerate(months):
            gas.append([d, round(3.0 + 0.3 * np.sin(i / 4.0), 4)])
            wti.append([d, round(72.0 + 6.0 * np.sin(i / 4.0), 4)])
        target = [{'date': d, 'value': v, 'realtime_start': (date.fromisoformat(d) + timedelta(days=43)).isoformat()}
                  for d, v in zip(months, cpi)]
        feats = {
            'CUSR0000SAH1': [{'date': d, 'value': v, 'realtime_start': (date.fromisoformat(d) + timedelta(days=43)).isoformat()}
                             for d, v in zip(months, shelter)],
            'CUSR0000SETA02': [{'date': d, 'value': v, 'realtime_start': (date.fromisoformat(d) + timedelta(days=43)).isoformat()}
                               for d, v in zip(months, used)],
            'CPIUFDSL': [{'date': d, 'value': v, 'realtime_start': (date.fromisoformat(d) + timedelta(days=43)).isoformat()}
                         for d, v in zip(months, food)],
            'GASREGW': [{'date': d, 'value': v, 'realtime_start': (date.fromisoformat(d) + timedelta(days=2)).isoformat()}
                        for d, v in gas],
            'DCOILWTICO': [{'date': d, 'value': v, 'realtime_start': (date.fromisoformat(d) + timedelta(days=2)).isoformat()}
                           for d, v in wti],
        }
        cons = [[d, round(0.25 + 0.05 * np.sin(i), 3)] for i, d in enumerate(months)]
        return target, feats, cons

    if family == 'pce':
        core_cpi, core_ppi, core_pce = [270.0], [130.0], [115.0]
        for i in range(1, 60):
            c_chg = 0.0025 + 0.0012 * np.sin(i / 3.5)
            p_chg = 0.0020 + 0.0010 * np.cos(i / 4.0)
            core_cpi.append(round(core_cpi[-1] * (1.0 + c_chg), 4))
            core_ppi.append(round(core_ppi[-1] * (1.0 + p_chg), 4))
            core_pce.append(round(core_pce[-1] * (1.0 + 0.65 * c_chg + 0.25 * p_chg), 4))
        target = [{'date': d, 'value': v, 'realtime_start': (date.fromisoformat(d) + timedelta(days=58)).isoformat()}
                  for d, v in zip(months, core_pce)]
        feats = {
            'CPILFESL': [{'date': d, 'value': v, 'realtime_start': (date.fromisoformat(d) + timedelta(days=43)).isoformat()}
                         for d, v in zip(months, core_cpi)],
            'WPSFD4131': [{'date': d, 'value': v, 'realtime_start': (date.fromisoformat(d) + timedelta(days=44)).isoformat()}
                          for d, v in zip(months, core_ppi)],
        }
        cons = [[d, round(0.22 + 0.04 * np.cos(i), 3)] for i, d in enumerate(months)]
        return target, feats, cons

    if family == 'nfp':
        payems, adp = [150000.0], [125000.0]
        for i in range(1, 60):
            gain = 160.0 + 40.0 * np.sin(i / 4.0)
            payems.append(round(payems[-1] + gain, 2))
            adp.append(round(adp[-1] + gain * 0.9, 2))
        wdates = _weekly_dates('2021-01-02', 265)
        icsa = [[d, round(220.0 - 15.0 * np.sin(i / 17.0), 2)] for i, d in enumerate(wdates)]
        ccsa = [[d, round(1800.0 - 40.0 * np.sin(i / 17.0), 2)] for i, d in enumerate(wdates)]
        target = [[d, v] for d, v in zip(months, payems)]
        feats = {'ICSA': icsa, 'CCSA': ccsa, 'ADPMNUSNERSA': [[d, v] for d, v in zip(months, adp)]}
        cons = [[d, 155.0] for d in months]
        return target, feats, cons

    if family == 'retail':
        rs, total_sa, sent, gas = [600.0], [15.5], [70.0], []
        for i in range(1, 60):
            t_chg = 0.015 * np.sin(i / 3.0)
            g_chg = 0.02 * np.cos(i / 4.0)
            total_sa.append(round(total_sa[-1] * (1.0 + t_chg), 4))
            sent.append(round(70.0 + 3.0 * np.sin(i / 5.0), 3))
            rs.append(round(rs[-1] * (1.0 + 0.003 + 0.4 * t_chg + 0.15 * g_chg), 4))
        for i, d in enumerate(months):
            gas.append([d, round(3.2 * (1.0 + 0.05 * np.sin(i / 4.0)), 4)])
        target = [[d, v] for d, v in zip(months, rs)]
        feats = {
            'TOTALSA': [[d, v] for d, v in zip(months, total_sa)],
            'UMCSENT': [[d, v] for d, v in zip(months, sent)],
            'GASREGW': gas,
        }
        cons = [[d, 0.3] for d in months]
        return target, feats, cons

    if family == 'ism':
        emp = [[d, round(5.0 + 12.0 * np.sin(i / 4.0), 3)] for i, d in enumerate(months)]
        phi = [[d, round(4.0 + 10.0 * np.sin(i / 4.0 + 0.2), 3)] for i, d in enumerate(months)]
        indpro = [100.0]
        for i in range(1, 60):
            indpro.append(round(indpro[-1] * (1.0 + 0.002 + 0.002 * np.sin(i / 4.0)), 4))
        target = [[d, round(50.0 + 0.25 * emp[i][1] + 0.15 * phi[i][1], 2)] for i, d in enumerate(months)]
        feats = {
            'GACDINA066MNFRBNY': emp,
            'GACDFSA066MSFRBPHI': phi,
            'INDPRO': [[d, v] for d, v in zip(months, indpro)],
        }
        cons = [[d, 51.0] for d in months]
        return target, feats, cons

    if family == 'gdp':
        qdates = _quarterly_dates(2016, 40)
        gdpnow = [[d, round(2.4 + 0.9 * np.sin(i / 2.5), 3)] for i, d in enumerate(qdates)]
        target = [{'date': d, 'value': round(gdpnow[i][1] + 0.15 * np.cos(i), 3),
                   'realtime_start': (date.fromisoformat(d) + timedelta(days=118)).isoformat()}
                  for i, d in enumerate(qdates)]
        q_feats = {
            'GDPNOW': [{'date': d, 'value': v, 'realtime_start': (date.fromisoformat(d) + timedelta(days=115)).isoformat()}
                       for d, v in gdpnow],
        }
        cons = [[nc._quarter_end_ym(d), 2.3] for d in qdates]
        return target, q_feats, cons

    if family == 'fomc':
        target = [[d, round(4.50 - 0.25 * (i // 15), 2)] for i, d in enumerate(months)]
        feats = {
            'DFEDTARL': [[d, round(v - 0.25, 2)] for d, v in target],
            'DFF': [[d, round(v - 0.12, 2)] for d, v in target],
            'DTB3': [[d, round(v - 0.20, 2)] for d, v in target],
            'DGS2': [[d, round(v - 0.35, 2)] for d, v in target],
            'FEDTARMD': [[d, round(v - 0.25, 2)] for d, v in target],
            'PCEPILFE': [[d, round(110.0 * (1.0022 ** i), 4)] for i, d in enumerate(months)],
            'UNRATE': [[d, 4.2] for d in months],
            'NROU': [[d, 4.2] for d in months],
        }
        cons = [[d, v] for d, v in target]
        return target, feats, cons

    raise ValueError(family)


class NowcasterTests(unittest.TestCase):
    def test_pure_numpy_ridge_matches_sklearn_and_exact_contributions(self):
        rng = np.random.default_rng(42)
        X = rng.normal(size=(60, 4))
        X[:, 0] = X[:, 0] * 10.0 + 50.0  # different feature scales
        X[:, 2] = X[:, 2] * 0.01 - 2.0
        true_beta = np.array([0.3, -1.2, 5.0, 0.8])
        y = 2.5 + X @ true_beta + rng.normal(scale=0.1, size=60)
        x_pred = np.array([55.0, 0.5, -1.99, -0.4])

        alpha = 2.5
        res = nc.ridge_fit_predict(X, y, x_pred, alpha=alpha, min_train=6)
        self.assertEqual(res['model_type'], 'ridge')
        self.assertEqual(res['valid_indices'], [0, 1, 2, 3])
        self.assertEqual(res['n_train'], 60)

        # Compare against sklearn.linear_model.Ridge on identically standardized features.
        mu = np.mean(X, axis=0)
        sd = np.std(X, axis=0, ddof=0)
        sk = Ridge(alpha=alpha, fit_intercept=True)
        sk.fit((X - mu) / sd, y)
        sk_pred = float(sk.predict(((x_pred - mu) / sd).reshape(1, -1))[0])
        self.assertAlmostEqual(res['point'], sk_pred, places=10)

        # Exact driver-contribution additive identity: y_mean + sum(contributions) == point.
        self.assertAlmostEqual(res['y_mean'] + sum(res['driver_contributions']), res['point'], places=10)

        # Dynamic missing / NaN feature subsetting drops invalid columns cleanly.
        X_missing = X.copy()
        X_missing[:56, 2] = np.nan  # < min_train finite rows in column 2
        x_missing = [55.0, np.nan, -1.99, -0.4]  # column 1 missing in x_pred
        res_sub = nc.ridge_fit_predict(X_missing, y, x_missing, alpha=alpha, min_train=6)
        self.assertEqual(res_sub['model_type'], 'ridge')
        self.assertEqual(res_sub['valid_indices'], [0, 3])
        self.assertTrue(np.isfinite(res_sub['point']))
        self.assertAlmostEqual(res_sub['y_mean'] + sum(res_sub['driver_contributions']), res_sub['point'], places=10)

        # When 0 columns survive, falls back cleanly to AR(1) / mean without NaN.
        res_ar1 = nc.ridge_fit_predict(X, y, [np.nan, None, np.nan, None], alpha=alpha, min_train=6)
        self.assertEqual(res_ar1['model_type'], 'ar1')
        self.assertTrue(np.isfinite(res_ar1['point']))
        res_mean = nc.ridge_fit_predict([[1.0], [2.0], [3.0]], [10.0, 12.0, 14.0], [np.nan], min_train=6)
        self.assertEqual(res_mean['model_type'], 'mean')
        self.assertAlmostEqual(res_mean['point'], 12.0)

    def test_walk_forward_backtest_all_families_and_strict_zero_lookahead(self):
        for fam in ('cpi', 'pce', 'nfp', 'retail', 'ism', 'gdp', 'fomc'):
            target, feats, cons = _build_family_fixtures(fam)
            min_tr = 16 if fam == 'gdp' else 30
            bt = nc.walk_forward_backtest(fam, target, feats, min_train=min_tr, consensus_series=cons)
            self.assertEqual(bt['family'], fam, fam)
            self.assertGreater(bt['nObs'], 0, fam)
            for key in ('mae', 'rmse', 'persistenceMae', 'persistenceRmse', 'consensusMae', 'directionalAccuracy'):
                self.assertIsNotNone(bt[key], f'{fam} missing {key}')
                self.assertTrue(np.isfinite(bt[key]), f'{fam} non-finite {key}')
            for p in bt['predictions']:
                self.assertLessEqual(p['rangeLow'], p['predicted'] + 1e-9)
                self.assertLessEqual(p['predicted'], p['rangeHigh'] + 1e-9)

            # Strict zero look-ahead check: corrupt all observations & ALFRED revisions released at or after probe_rel.
            probe = bt['predictions'][0]
            probe_rel = probe['releaseDate']
            target_sid = nc.FAMILY_SPECS[fam]['targets'][nc.FAMILY_SPECS[fam]['default_target']]['series_id']

            def _corrupt(sid, rows):
                mut = []
                for row in rows:
                    if isinstance(row, dict):
                        d, v, rel = row['date'], row['value'], row.get('realtime_start') or nc._default_release_date(sid, row['date'])
                        if rel >= probe_rel:
                            mut.append({**row, 'value': v * 9.0 + 123.0})
                        else:
                            mut.append(dict(row))
                            # Add a later revision for the same observation date with realtime_start > probe_rel.
                            mut.append({'date': d, 'value': v * 5.0 + 77.0,
                                        'realtime_start': (date.fromisoformat(probe_rel) + timedelta(days=30)).isoformat()})
                    else:
                        d, v = row[0], row[1]
                        rel = nc._default_release_date(sid, d)
                        mut.append([d, v * 9.0 + 123.0 if rel >= probe_rel else v])
                return mut

            mut_target = _corrupt(target_sid, target)
            mut_feats = {sid: _corrupt(sid, rows) for sid, rows in feats.items()}
            bt_mut = nc.walk_forward_backtest(fam, mut_target, mut_feats, min_train=min_tr, consensus_series=cons)
            self.assertEqual(bt_mut['predictions'][0]['predicted'], probe['predicted'],
                             f'{fam}: future mutation leaked into past OOS prediction!')

    def test_ism_short_history_falls_back_to_diffusion_bridge(self):
        target, feats, _ = _build_family_fixtures('ism')
        short_target = target[-8:]
        bt = nc.walk_forward_backtest('ism', short_target, feats, min_train=36)
        self.assertGreater(bt['nObs'], 0)
        self.assertTrue(all(p['modelType'] == 'diffusion_bridge' for p in bt['predictions']))
        self.assertTrue(all(25.0 <= p['predicted'] <= 75.0 for p in bt['predictions']))

    def test_nowcast_event_loads_full_history_via_cached_rows_and_cleveland_blend(self):
        target, feats, _ = _build_family_fixtures('cpi')
        now = datetime(2026, 1, 10, 12, tzinfo=timezone.utc)
        stamp = now.isoformat(timespec='seconds')
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp) / 'leading'
            cache_dir.mkdir(parents=True)
            series_to_save = {
                'CPIAUCSL': [[r['date'], r['value']] for r in target],
                **{sid: [[r['date'], r['value']] for r in rows] for sid, rows in feats.items()},
            }
            for sid, rows in series_to_save.items():
                (cache_dir / f'{sid}.json').write_text(json.dumps({
                    'seriesId': sid,
                    'fetchedAt': stamp,
                    'rows': rows,
                }))

            # Supply only a short 6-reading snippet in leading_context; nowcast_event must load full 60m history via cached_rows.
            short_ctx = {
                'kind': 'cpi',
                'referencePeriod': {'period': '2025-12', 'endMonth': '2025-12', 'isQuarterly': False, 'isWeekly': False},
                'series': [{'id': 'CPIAUCSL', 'available': True, 'readings': [['2025-11-01', 310.0, 0.2]]}],
                'used': ['CPIAUCSL'],
                'officialNowcasts': {
                    'clevelandFed': {
                        'available': True,
                        'latestMonth': '2025-12',
                        'monthOverMonth': {'2025-12': {'cpi': 0.30}},
                    },
                },
            }
            with patch.object(li, 'CACHE', cache_dir):
                res = nc.nowcast_event(
                    {'title': 'CPI m/m', 'date': '2026-01-13T13:30:00+00:00'},
                    leading_context=short_ctx,
                    now=now,
                )
        self.assertTrue(res['available'])
        self.assertEqual(res['family'], 'cpi')
        self.assertEqual(res['modelType'], 'ridge+cleveland_blend')
        self.assertTrue(any(d['id'] == 'CLEVELAND_FED' for d in res['drivers']))
        self.assertGreater(len(res['drivers']), 1)
        self.assertIsNotNone(res['oosMae'])
        self.assertLessEqual(res['rangeLow'], res['pointEstimate'])
        self.assertLessEqual(res['pointEstimate'], res['rangeHigh'])

    def test_claims_nowcast_ignores_the_week_released_on_the_event_date(self):
        # Week ending Saturday releases the following Thursday (obs date + 5 days).
        rows = []
        start = date(2026, 8, 1)
        for i in range(16):
            week = start + timedelta(days=7 * i)
            rows.append([week.isoformat(), 200000.0 + (i % 3) * 1000.0])
        # This week is released on the event date and must not enter the nowcast.
        rows.append(['2026-11-28', 999000.0])
        event = {'title': 'Unemployment Claims', 'date': '2026-12-03T13:30:00+00:00'}
        res = nc.nowcast_event(
            event,
            leading_context={'kind': 'claims', 'used': ['ICSA']},
            historical_series={'ICSA': rows},
            now=datetime(2026, 12, 2, 12, tzinfo=timezone.utc),
        )
        self.assertTrue(res['available'])
        self.assertEqual(res['family'], 'claims')
        self.assertEqual(res['unit'], 'K')
        self.assertEqual(res['targetSeries'], 'ICSA')
        published = [v / 1000.0 for d, v in rows if (date.fromisoformat(d) + timedelta(days=5)).isoformat() < '2026-12-03']
        expected = round(0.7 * published[-1] + 0.3 * (sum(published[-4:]) / 4.0), 4)
        self.assertAlmostEqual(res['pointEstimate'], expected, places=3)
        self.assertLess(res['pointEstimate'], 250.0)
        self.assertTrue(str(res['formatted']).endswith('K'))
        self.assertLessEqual(res['rangeLow'], res['pointEstimate'])
        self.assertLessEqual(res['pointEstimate'], res['rangeHigh'])

        continuing = nc.nowcast_event(
            {'title': 'Continuing Claims', 'date': '2026-12-03T13:30:00+00:00'},
            historical_series={'CCSA': [['2026-11-14', 1686000.0], ['2026-11-21', 1730000.0], ['2026-11-28', 1900000.0]]},
            now=datetime(2026, 12, 2, 12, tzinfo=timezone.utc),
        )
        self.assertTrue(continuing['available'])
        self.assertEqual(continuing['targetSeries'], 'CCSA')
        self.assertLess(continuing['pointEstimate'], 1800.0)
        self.assertGreater(continuing['pointEstimate'], 1600.0)


if __name__ == '__main__':
    unittest.main()

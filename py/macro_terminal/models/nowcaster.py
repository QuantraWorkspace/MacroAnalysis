"""Deterministic, walk-forward backtestable pure-NumPy quantitative nowcasters for Tier-1 US releases.

Supports the seven Tier-1 release families:
  cpi, pce, nfp, retail, ism, gdp, fomc

Implements closed-form standardized Ridge regression (`ridge_fit_predict`) using pure NumPy so
packaged builds require no scipy/scikit-learn dependency, dynamically subsets to valid finite
features at prediction time, falls back cleanly to AR(1) / sample mean (or regional diffusion
bridge for short ISM histories), and enforces strict zero look-ahead leakage in walk-forward
evaluations (`walk_forward_backtest`) and live event nowcasts (`nowcast_event`).
"""
import argparse
from datetime import date, datetime, timedelta, timezone
import json
import math
import re

import numpy as np

from config import CALENDAR_DIR, ROOT
from dates import shift_ym
import event_parsing
import fed
import leading_indicators

# Default publication lag (days from observation date YYYY-MM-01 / YYYY-MM-DD to release date)
# used only when ALFRED realtime_start vintage dates are not supplied.
DEFAULT_LAG_DAYS = {
    'CPIAUCSL': 43,
    'CPILFESL': 43,
    'CUSR0000SAH1': 43,
    'CUSR0000SETA02': 43,
    'CPIUFDSL': 43,
    'PCEPI': 58,
    'PCEPILFE': 58,
    'WPSFD49207': 44,
    'WPSFD4131': 44,
    'PAYEMS': 35,
    'UNRATE': 35,
    'CES0500000003': 35,
    'ADPMNUSNERSA': 33,
    'ICSA': 5,
    'IC4WSA': 5,
    'CCSA': 12,
    'RSAFS': 45,
    'RSFSXMV': 45,
    'TOTALSA': 34,
    'UMCSENT': 28,
    'GASREGW': 1,
    'DCOILWTICO': 1,
    'GACDINA066MNFRBNY': 18,
    'GACDFSA066MSFRBPHI': 18,
    'PPCDINA066MNFRBNY': 18,
    'PPCDFSA066MSFRBPHI': 18,
    'INDPRO': 46,
    'SRVPRD': 35,
    'ISM_MFG': 32,
    'ISM_SVC': 34,
    'ISM_PRICES': 32,
    'A191RL1Q225SBEA': 118,
    'GDPNOW': 115,
    'DFEDTARU': 0,
    'DFEDTARL': 0,
    'FEDTARMD': 0,
    'DFF': 1,
    'DTB3': 1,
    'DGS2': 1,
    'NROU': 0,
}

# Family target and feature definitions with explicit transforms so levels are never mixed with changes.
FAMILY_SPECS = {
    'cpi': {
        'default_target': 'cpi_mom',
        'targets': {
            'cpi_mom': {
                'name': 'CPI m/m',
                'pattern': r'^(?!.*core).*(?:\bcpi\b|consumer\s+price).*m/m',
                'series_id': 'CPIAUCSL',
                'transform': 'mom_pct',
                'unit': '%',
                'decimals': 1,
                'alpha': 2.0,
                'cleveland_kind': ('monthOverMonth', 'cpi'),
                'features': [
                    ('__target__', 'mom_pct', 1, 'Prior CPI MoM %'),
                    ('__target__', 'mom_pct_3m_avg', 1, '3m avg CPI MoM %'),
                    ('CUSR0000SAH1', 'mom_pct', 1, 'CPI Shelter (lag 1m MoM %)'),
                    ('CUSR0000SETA02', 'mom_pct', 1, 'CPI Used Cars (lag 1m MoM %)'),
                    ('CPIUFDSL', 'mom_pct', 1, 'CPI Food (lag 1m MoM %)'),
                    ('GASREGW', 'mom_pct', 0, 'Retail Gasoline (MoM %)'),
                    ('DCOILWTICO', 'mom_pct', 0, 'WTI Crude (MoM %)'),
                ],
            },
            'core_cpi_mom': {
                'name': 'Core CPI m/m',
                'pattern': r'core\s+(?:cpi|consumer\s+price).*m/m',
                'series_id': 'CPILFESL',
                'transform': 'mom_pct',
                'unit': '%',
                'decimals': 1,
                'alpha': 2.0,
                'cleveland_kind': ('monthOverMonth', 'coreCpi'),
                'features': [
                    ('__target__', 'mom_pct', 1, 'Prior Core CPI MoM %'),
                    ('__target__', 'mom_pct_3m_avg', 1, '3m avg Core CPI MoM %'),
                    ('CUSR0000SAH1', 'mom_pct', 1, 'CPI Shelter (lag 1m MoM %)'),
                    ('CUSR0000SETA02', 'mom_pct', 1, 'CPI Used Cars (lag 1m MoM %)'),
                    ('DCOILWTICO', 'mom_pct', 0, 'WTI Crude (MoM %)'),
                ],
            },
            'cpi_yoy': {
                'name': 'CPI y/y',
                'pattern': r'^(?!.*core).*(?:\bcpi\b|consumer\s+price).*y/y',
                'series_id': 'CPIAUCSL',
                'transform': 'yoy_pct',
                'unit': '%',
                'decimals': 1,
                'alpha': 2.0,
                'cleveland_kind': ('yearOverYear', 'cpi'),
                'features': [
                    ('__target__', 'yoy_pct', 1, 'Prior CPI YoY %'),
                    ('__target__', 'mom_pct', 1, 'Prior CPI MoM %'),
                    ('CUSR0000SAH1', 'yoy_pct', 1, 'CPI Shelter (lag 1m YoY %)'),
                    ('GASREGW', 'yoy_pct', 0, 'Retail Gasoline (YoY %)'),
                    ('DCOILWTICO', 'yoy_pct', 0, 'WTI Crude (YoY %)'),
                ],
            },
            'core_cpi_yoy': {
                'name': 'Core CPI y/y',
                'pattern': r'core\s+(?:cpi|consumer\s+price).*y/y',
                'series_id': 'CPILFESL',
                'transform': 'yoy_pct',
                'unit': '%',
                'decimals': 1,
                'alpha': 2.0,
                'cleveland_kind': ('yearOverYear', 'coreCpi'),
                'features': [
                    ('__target__', 'yoy_pct', 1, 'Prior Core CPI YoY %'),
                    ('__target__', 'mom_pct', 1, 'Prior Core CPI MoM %'),
                    ('CUSR0000SAH1', 'yoy_pct', 1, 'CPI Shelter (lag 1m YoY %)'),
                    ('CUSR0000SETA02', 'yoy_pct', 1, 'CPI Used Cars (lag 1m YoY %)'),
                ],
            },
        },
    },
    'pce': {
        'default_target': 'core_pce_mom',
        'targets': {
            'core_pce_mom': {
                'name': 'Core PCE Price Index m/m',
                'pattern': r'core\s+pce.*m/m|\bcore\s+pce\b(?!.*y/y)',
                'series_id': 'PCEPILFE',
                'transform': 'mom_pct',
                'unit': '%',
                'decimals': 1,
                'alpha': 1.5,
                'cleveland_kind': ('monthOverMonth', 'corePce'),
                'features': [
                    ('CPILFESL', 'mom_pct', 0, 'Core CPI (same-month MoM %)'),
                    ('WPSFD4131', 'mom_pct', 0, 'Core PPI (same-month MoM %)'),
                    ('__target__', 'mom_pct', 1, 'Prior Core PCE MoM %'),
                ],
            },
            'pce_mom': {
                'name': 'PCE Price Index m/m',
                'pattern': r'^(?!.*core).*\bpce\b.*m/m|^(?!.*core).*\bpce\s+price\b(?!.*y/y)',
                'series_id': 'PCEPI',
                'transform': 'mom_pct',
                'unit': '%',
                'decimals': 1,
                'alpha': 1.5,
                'cleveland_kind': ('monthOverMonth', 'pce'),
                'features': [
                    ('CPIAUCSL', 'mom_pct', 0, 'Headline CPI (same-month MoM %)'),
                    ('WPSFD49207', 'mom_pct', 0, 'Headline PPI (same-month MoM %)'),
                    ('__target__', 'mom_pct', 1, 'Prior PCE MoM %'),
                ],
            },
            'core_pce_yoy': {
                'name': 'Core PCE Price Index y/y',
                'pattern': r'core\s+pce.*y/y',
                'series_id': 'PCEPILFE',
                'transform': 'yoy_pct',
                'unit': '%',
                'decimals': 1,
                'alpha': 1.5,
                'cleveland_kind': ('yearOverYear', 'corePce'),
                'features': [
                    ('CPILFESL', 'yoy_pct', 0, 'Core CPI (same-month YoY %)'),
                    ('WPSFD4131', 'yoy_pct', 0, 'Core PPI (same-month YoY %)'),
                    ('__target__', 'yoy_pct', 1, 'Prior Core PCE YoY %'),
                    ('__target__', 'mom_pct', 1, 'Prior Core PCE MoM %'),
                ],
            },
        },
    },
    'nfp': {
        'default_target': 'nfp_change',
        'targets': {
            'nfp_change': {
                'name': 'Non-Farm Employment Change',
                'pattern': r'non-?farm|payrolls',
                'series_id': 'PAYEMS',
                'transform': 'mom_diff',
                'unit': 'K',
                'decimals': 0,
                'alpha': 2.0,
                'features': [
                    ('ICSA', 'avg4w', 0, 'Initial Claims 4w avg'),
                    ('ICSA', 'ref_week_diff', 0, 'Initial Claims BLS ref-week diff'),
                    ('CCSA', 'ref_week_diff', 0, 'Continuing Claims BLS ref-week diff'),
                    ('ADPMNUSNERSA', 'yoy_diff', 0, 'ADP Private Payrolls (YoY diff, NSA)'),
                    ('__target__', 'mom_diff', 1, 'Prior Payrolls change (K)'),
                    ('__target__', 'mom_diff_3m_avg', 1, '3m avg Payrolls change (K)'),
                ],
            },
            'unrate': {
                'name': 'Unemployment Rate',
                'pattern': r'unemployment\s+rate',
                'series_id': 'UNRATE',
                'transform': 'level',
                'unit': '%',
                'decimals': 1,
                'alpha': 1.5,
                'features': [
                    ('__target__', 'level', 1, 'Prior Unemployment Rate (%)'),
                    ('ICSA', 'avg4w', 0, 'Initial Claims 4w avg'),
                    ('ICSA', 'ref_week_diff', 0, 'Initial Claims BLS ref-week diff'),
                    ('CCSA', 'ref_week_diff', 0, 'Continuing Claims BLS ref-week diff'),
                    ('PAYEMS', 'mom_diff', 1, 'Prior Payrolls change (K)'),
                ],
            },
            'ahe_mom': {
                'name': 'Average Hourly Earnings m/m',
                'pattern': r'average\s+hourly\s+earnings',
                'series_id': 'CES0500000003',
                'transform': 'mom_pct',
                'unit': '%',
                'decimals': 1,
                'alpha': 2.0,
                'features': [
                    ('__target__', 'mom_pct', 1, 'Prior AHE MoM %'),
                    ('__target__', 'mom_pct_3m_avg', 1, '3m avg AHE MoM %'),
                    ('UNRATE', 'level', 1, 'Prior Unemployment Rate (%)'),
                ],
            },
        },
    },
    'retail': {
        'default_target': 'retail_mom',
        'targets': {
            'core_retail_mom': {
                'name': 'Core Retail Sales m/m',
                'pattern': r'core\s+retail\s+sales',
                'series_id': 'RSFSXMV',
                'transform': 'mom_pct',
                'unit': '%',
                'decimals': 1,
                'alpha': 2.0,
                'features': [
                    ('__target__', 'mom_pct', 1, 'Prior Core Retail Sales MoM %'),
                    ('__target__', 'mom_pct_3m_avg', 1, '3m avg Core Retail Sales MoM %'),
                    ('GASREGW', 'mom_pct', 0, 'Retail Gasoline (MoM %)'),
                    ('UMCSENT', 'mom_diff', 0, 'Michigan Sentiment (MoM diff)'),
                    ('PAYEMS', 'mom_diff', 1, 'Prior Payrolls change (K)'),
                ],
            },
            'retail_mom': {
                'name': 'Retail Sales m/m',
                'pattern': r'retail\s+sales',
                'series_id': 'RSAFS',
                'transform': 'mom_pct',
                'unit': '%',
                'decimals': 1,
                'alpha': 2.0,
                'features': [
                    ('__target__', 'mom_pct', 1, 'Prior Retail Sales MoM %'),
                    ('__target__', 'mom_pct_3m_avg', 1, '3m avg Retail Sales MoM %'),
                    ('TOTALSA', 'mom_pct', 0, 'Light Vehicle Sales (MoM %)'),
                    ('GASREGW', 'mom_pct', 0, 'Retail Gasoline (MoM %)'),
                    ('UMCSENT', 'mom_diff', 0, 'Michigan Sentiment (MoM diff)'),
                    ('PAYEMS', 'mom_diff', 1, 'Prior Payrolls change (K)'),
                ],
            },
        },
    },
    'ism': {
        'default_target': 'ism_mfg',
        'targets': {
            'ism_prices': {
                'name': 'ISM Manufacturing Prices',
                'pattern': r'ism.*(?:prices|price\s+index)|manufacturing\s+prices',
                'series_id': 'ISM_PRICES',
                'transform': 'level',
                'unit': '',
                'decimals': 1,
                'alpha': 2.0,
                'features': [
                    ('PPCDINA066MNFRBNY', 'level', 0, 'Empire State Prices Paid'),
                    ('PPCDFSA066MSFRBPHI', 'level', 0, 'Philly Fed Prices Paid'),
                    ('DCOILWTICO', 'mom_pct', 0, 'WTI Crude (MoM %)'),
                    ('GASREGW', 'mom_pct', 0, 'Retail Gasoline (MoM %)'),
                    ('__target__', 'level', 1, 'Prior ISM Prices'),
                ],
            },
            'ism_svc': {
                'name': 'ISM Services PMI',
                'pattern': r'ism\s+(?:services|non-?manufacturing)',
                'series_id': 'ISM_SVC',
                'transform': 'level',
                'unit': '',
                'decimals': 1,
                'alpha': 2.0,
                'features': [
                    ('SRVPRD', 'mom_pct', 1, 'Service-Providing Employment (lag 1m MoM %)'),
                    ('RSAFS', 'mom_pct', 1, 'Retail Sales (lag 1m MoM %)'),
                    ('UMCSENT', 'level', 0, 'Michigan Sentiment'),
                    ('__target__', 'level', 1, 'Prior ISM Services PMI'),
                ],
            },
            'ism_mfg': {
                'name': 'ISM Manufacturing PMI',
                'pattern': r'ism\s+manufacturing',
                'series_id': 'ISM_MFG',
                'transform': 'level',
                'unit': '',
                'decimals': 1,
                'alpha': 2.0,
                'features': [
                    ('GACDINA066MNFRBNY', 'level', 0, 'Empire State Manufacturing'),
                    ('GACDFSA066MSFRBPHI', 'level', 0, 'Philly Fed Manufacturing'),
                    ('GACDINA066MNFRBNY', 'mom_diff', 0, 'Empire State MoM diff'),
                    ('GACDFSA066MSFRBPHI', 'mom_diff', 0, 'Philly Fed MoM diff'),
                    ('INDPRO', 'mom_pct', 1, 'Industrial Production (lag 1m MoM %)'),
                    ('__target__', 'level', 1, 'Prior ISM Manufacturing PMI'),
                ],
            },
        },
    },
    'gdp': {
        'default_target': 'gdp_qoq',
        'targets': {
            'gdp_qoq': {
                'name': 'Real GDP q/q',
                'pattern': r'(?:advance|prelim(?:inary)?|final|real)?\s*\bgdp\b(?!\s*(?:price|deflator))',
                'series_id': 'A191RL1Q225SBEA',
                'transform': 'level',
                'unit': '%',
                'decimals': 1,
                'alpha': 1.0,
                'quarterly': True,
                'features': [
                    ('GDPNOW', 'level', 0, 'Atlanta Fed GDPNow (%)'),
                    ('__target__', 'level', 1, 'Prior Quarter Real GDP (%)'),
                    ('RSAFS', 'q_avg_mom_pct', 0, 'Quarterly avg Retail Sales MoM %'),
                    ('INDPRO', 'q_avg_mom_pct', 0, 'Quarterly avg Industrial Production MoM %'),
                ],
            },
        },
    },
    'fomc': {
        'default_target': 'fed_rate',
        'targets': {
            'fed_rate': {
                'name': 'Federal Funds Rate',
                'pattern': r'federal\s+funds\s+rate|\bfomc\b(?!.*\b(?:statement|minutes|speaks|press)\b)',
                'series_id': 'DFEDTARU',
                'transform': 'level',
                'unit': '%',
                'decimals': 2,
                'alpha': 1.0,
                'features': [],
            },
        },
    },
}

_ROUTE_ORDER = [
    ('cpi', 'core_cpi_yoy'),
    ('cpi', 'core_cpi_mom'),
    ('cpi', 'cpi_yoy'),
    ('cpi', 'cpi_mom'),
    ('pce', 'core_pce_yoy'),
    ('pce', 'core_pce_mom'),
    ('pce', 'pce_mom'),
    ('nfp', 'unrate'),
    ('nfp', 'ahe_mom'),
    ('nfp', 'nfp_change'),
    ('retail', 'core_retail_mom'),
    ('retail', 'retail_mom'),
    ('ism', 'ism_prices'),
    ('ism', 'ism_svc'),
    ('ism', 'ism_mfg'),
    ('gdp', 'gdp_qoq'),
    ('fomc', 'fed_rate'),
]


def resolve_target(title):
    """Map an event title to (family, target_key, target_spec), or (None, None, None) if not Tier-1."""
    t = (title or '').strip().lower()
    if not t:
        return None, None, None
    for family, target_key in _ROUTE_ORDER:
        spec = FAMILY_SPECS[family]['targets'][target_key]
        if re.search(spec['pattern'], t):
            return family, target_key, spec
    return None, None, None


def _to_float_matrix(arr):
    rows = []
    for row in arr:
        vals = []
        for v in row:
            if v is None:
                vals.append(np.nan)
            else:
                try:
                    fv = float(v)
                    vals.append(fv if math.isfinite(fv) else np.nan)
                except (TypeError, ValueError):
                    vals.append(np.nan)
        rows.append(vals)
    return np.array(rows, dtype=float) if rows else np.empty((0, 0), dtype=float)


def _to_float_vector(vec):
    vals = []
    for v in vec:
        if v is None:
            vals.append(np.nan)
        else:
            try:
                fv = float(v)
                vals.append(fv if math.isfinite(fv) else np.nan)
            except (TypeError, ValueError):
                vals.append(np.nan)
    return np.array(vals, dtype=float)


def _ar1_fallback(y_vals, alpha=1.0):
    n = len(y_vals)
    if n == 0:
        return {
            'point': 0.0,
            'intercept': 0.0,
            'betas': [],
            'driver_contributions': [],
            'valid_indices': [],
            'y_mean': 0.0,
            'n_train': 0,
            'model_type': 'mean',
        }
    y_mean = float(np.mean(y_vals))
    if n < 6:
        return {
            'point': y_mean,
            'intercept': y_mean,
            'betas': [],
            'driver_contributions': [],
            'valid_indices': [],
            'y_mean': y_mean,
            'n_train': n,
            'model_type': 'mean',
        }
    y_prev = y_vals[:-1]
    y_next = y_vals[1:]
    mu_p = float(np.mean(y_prev))
    mu_n = float(np.mean(y_next))
    denom = float(np.sum((y_prev - mu_p) ** 2)) + max(float(alpha), 1e-6)
    phi = float(np.clip(np.sum((y_prev - mu_p) * (y_next - mu_n)) / denom, -0.95, 0.95))
    intercept = float(mu_n - phi * mu_p)
    point = float(intercept + phi * y_vals[-1])
    return {
        'point': point,
        'intercept': intercept,
        'betas': [phi],
        'driver_contributions': [],
        'valid_indices': [],
        'y_mean': y_mean,
        'n_train': n,
        'model_type': 'ar1',
    }


def ridge_fit_predict(X_train, y_train, x_pred, alpha=1.0, min_train=6):
    """Pure-NumPy standardized Ridge regression with dynamic valid-column subsetting and AR(1)/mean fallback.

    Drops any feature column `j` where `x_pred[j]` is None/NaN or `< min_train` finite rows exist in
    `X_train`, then filters to complete rows across the surviving columns. Exact algebraic identity:
      `point == y_mean + sum(driver_contributions) == intercept + x_pred_valid @ betas`
    """
    y_arr = _to_float_vector(y_train)
    x_pred_arr = _to_float_vector(x_pred) if x_pred is not None else np.empty(0, dtype=float)
    X_arr = _to_float_matrix(X_train) if X_train is not None and len(X_train) > 0 else np.empty((len(y_arr), len(x_pred_arr)), dtype=float)

    finite_y_mask = np.isfinite(y_arr)
    y_finite = y_arr[finite_y_mask]

    if X_arr.ndim != 2 or X_arr.shape[0] != len(y_arr) or X_arr.shape[1] == 0 or len(x_pred_arr) != X_arr.shape[1]:
        return _ar1_fallback(y_finite, alpha=alpha)

    # Keep only columns finite in x_pred and having >= min_train finite observations alongside finite y_train.
    valid_cols = []
    for j in range(X_arr.shape[1]):
        if not np.isfinite(x_pred_arr[j]):
            continue
        col_ok = int(np.sum(finite_y_mask & np.isfinite(X_arr[:, j])))
        if col_ok >= min_train:
            valid_cols.append(j)

    if not valid_cols:
        return _ar1_fallback(y_finite, alpha=alpha)

    X_sub = X_arr[:, valid_cols]
    row_ok = finite_y_mask & np.all(np.isfinite(X_sub), axis=1)

    # Iteratively prune the sparsest column if complete-case intersection drops below min_train.
    while int(np.sum(row_ok)) < min_train and len(valid_cols) > 1:
        counts = [int(np.sum(finite_y_mask & np.isfinite(X_arr[:, j]))) for j in valid_cols]
        worst_idx = int(np.argmin(counts))
        valid_cols.pop(worst_idx)
        X_sub = X_arr[:, valid_cols]
        row_ok = finite_y_mask & np.all(np.isfinite(X_sub), axis=1)

    if int(np.sum(row_ok)) < min_train:
        return _ar1_fallback(y_finite, alpha=alpha)

    X_v = X_sub[row_ok]
    y_v = y_arr[row_ok]
    x_p = x_pred_arr[valid_cols]

    mu = np.mean(X_v, axis=0)
    sd = np.std(X_v, axis=0, ddof=0)
    sd = np.where(sd > 1e-12, sd, 1.0)
    X_s = (X_v - mu) / sd

    y_mean = float(np.mean(y_v))
    y_c = y_v - y_mean

    p = X_s.shape[1]
    gram = X_s.T @ X_s + float(alpha) * np.eye(p)
    rhs = X_s.T @ y_c
    beta_s = np.linalg.solve(gram, rhs)

    betas = beta_s / sd
    intercept = float(y_mean - np.sum(betas * mu))
    point = float(intercept + x_p @ betas)
    contributions = [float(betas[j] * (x_p[j] - mu[j])) for j in range(p)]

    return {
        'point': point,
        'intercept': intercept,
        'betas': [float(b) for b in betas],
        'driver_contributions': contributions,
        'valid_indices': valid_cols,
        'y_mean': y_mean,
        'n_train': int(len(y_v)),
        'model_type': 'ridge',
    }


def _default_release_date(series_id, obs_date, lag_override=None):
    lag = lag_override if lag_override is not None else DEFAULT_LAG_DAYS.get(series_id, 35)
    return (date.fromisoformat(obs_date[:10]) + timedelta(days=int(lag))).isoformat()


def _normalize_vintage_map(vintage_dates):
    """Normalize vintage_dates into {series_id_or_'__all__': {obs_date: earliest_release_date}}."""
    if not vintage_dates:
        return {}
    out = {}
    if isinstance(vintage_dates, dict):
        # Detect flat {obs_date: rel_date} vs nested {series_id: ...}
        sample_key = next(iter(vintage_dates), '')
        if re.match(r'^\d{4}-\d{2}-\d{2}', str(sample_key)):
            flat = {}
            for d, rel in vintage_dates.items():
                if isinstance(rel, str):
                    flat[str(d)[:10]] = rel[:10]
                elif isinstance(rel, list) and rel:
                    flat[str(d)[:10]] = min(str(r[0] if isinstance(r, (list, tuple)) else r.get('realtime_start', r))[:10] for r in rel)
            out['__all__'] = flat
            return out

        for sid, sub in vintage_dates.items():
            if isinstance(sub, dict):
                out[sid] = {str(d)[:10]: str(v)[:10] for d, v in sub.items() if v}
            elif isinstance(sub, list):
                m = {}
                for row in sub:
                    if isinstance(row, dict) and row.get('date') and (row.get('realtime_start') or row.get('released')):
                        d = str(row['date'])[:10]
                        rel = str(row.get('realtime_start') or row.get('released'))[:10]
                        if d not in m or rel < m[d]:
                            m[d] = rel
                out[sid] = m
    return out


def _normalize_series_rows(rows, series_id, vintage_map=None, lag_override=None):
    """Return sorted list of (obs_date, value, release_date) tuples."""
    if not rows:
        return []
    v_sid = (vintage_map or {}).get(series_id) or (vintage_map or {}).get('__all__') or {}
    parsed = {}
    for row in rows:
        if isinstance(row, dict):
            d = row.get('date')
            v = row.get('value')
            rel = row.get('realtime_start') or row.get('released')
        elif isinstance(row, (list, tuple)) and len(row) >= 2:
            d, v = row[0], row[1]
            rel = row[2] if len(row) >= 3 else None
        else:
            continue
        if not d or v is None or v == '.':
            continue
        try:
            fv = float(v)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(fv):
            continue
        obs_d = str(d)[:10]
        rel_d = str(rel)[:10] if rel else v_sid.get(obs_d) or _default_release_date(series_id, obs_d, lag_override=lag_override)
        # Keep earliest release if duplicate observation dates exist in vintage history.
        if obs_d not in parsed or rel_d < parsed[obs_d][1]:
            parsed[obs_d] = (fv, rel_d)
    return [(d, parsed[d][0], parsed[d][1]) for d in sorted(parsed)]


def _monthly_avg_map(triples):
    """Average observations by YYYY-MM -> {ym: float}."""
    buckets = {}
    for d, v, _ in triples:
        buckets.setdefault(d[:7], []).append(v)
    return {ym: sum(vs) / len(vs) for ym, vs in sorted(buckets.items())}


def _monthly_last_map(triples):
    """Last observation in each YYYY-MM -> {ym: float}."""
    out = {}
    for d, v, _ in triples:
        out[d[:7]] = v
    return out


def _is_daily_or_weekly_monthly_avg(series_id):
    return leading_indicators.SERIES.get(series_id, ('', '', False))[2]


def _quarter_end_ym_from_ym(ym):
    year = int(ym[:4])
    mon = int(ym[5:7])
    q_end_mon = ((mon - 1) // 3 + 1) * 3
    return f'{year:04d}-{q_end_mon:02d}'


def _series_ym_map(triples, series_id):
    if _is_daily_or_weekly_monthly_avg(series_id):
        return _monthly_avg_map(triples)
    if leading_indicators.SERIES_CADENCE.get(series_id) == 'quarterly':
        out = {}
        for d, v, _ in triples:
            out[_quarter_end_ym_from_ym(d[:7])] = v
        return out
    return _monthly_last_map(triples)


def _compute_transform_for_ym(triples, series_id, transform, target_ym):
    """Compute a single explicit feature/target value at `target_ym` from strictly filtered `triples`."""
    if not triples:
        return math.nan

    if transform == 'avg4w':
        eligible = [v for d, v, _ in triples if d[:7] <= target_ym]
        if len(eligible) < 4:
            return math.nan
        return sum(eligible[-4:]) / 4.0

    if transform == 'ref_week_diff':
        pairs = [(d, v) for d, v, _ in triples]
        comp = leading_indicators.bls_reference_week_comparison(pairs, target_ym)
        return float(comp['delta']) if comp and comp.get('delta') is not None else math.nan

    if transform == 'q_avg_mom_pct':
        ym_map = _series_ym_map(triples, series_id)
        q_months = [shift_ym(target_ym, -2), shift_ym(target_ym, -1), target_ym]
        vals = []
        for m in q_months:
            cur = ym_map.get(m)
            prev = ym_map.get(shift_ym(m, -1))
            if cur is not None and prev:
                vals.append((cur / prev - 1.0) * 100.0)
        return sum(vals) / len(vals) if vals else math.nan

    ym_map = _series_ym_map(triples, series_id)
    cur = ym_map.get(target_ym)
    if cur is None:
        return math.nan

    if transform == 'level':
        return float(cur)
    if transform == 'mom_pct':
        prev = ym_map.get(shift_ym(target_ym, -1))
        return (cur / prev - 1.0) * 100.0 if prev else math.nan
    if transform == 'mom_diff':
        prev = ym_map.get(shift_ym(target_ym, -1))
        return float(cur - prev) if prev is not None else math.nan
    if transform == 'yoy_pct':
        prev12 = ym_map.get(shift_ym(target_ym, -12))
        return (cur / prev12 - 1.0) * 100.0 if prev12 else math.nan
    if transform == 'yoy_diff':
        prev12 = ym_map.get(shift_ym(target_ym, -12))
        return float(cur - prev12) if prev12 is not None else math.nan
    if transform == 'mom_pct_3m_avg':
        vals = []
        for k in range(3):
            m = shift_ym(target_ym, -k)
            c_m = ym_map.get(m)
            p_m = ym_map.get(shift_ym(m, -1))
            if c_m is not None and p_m:
                vals.append((c_m / p_m - 1.0) * 100.0)
        return sum(vals) / 3.0 if len(vals) == 3 else math.nan
    if transform == 'mom_diff_3m_avg':
        vals = []
        for k in range(3):
            m = shift_ym(target_ym, -k)
            c_m = ym_map.get(m)
            p_m = ym_map.get(shift_ym(m, -1))
            if c_m is not None and p_m is not None:
                vals.append(c_m - p_m)
        return sum(vals) / 3.0 if len(vals) == 3 else math.nan

    raise ValueError(f'Unknown transform: {transform}')


def _filter_triples_before(triples, cutoff_rel_date):
    return [t for t in triples if t[2] < cutoff_rel_date]


def _quarter_end_ym(obs_date):
    """Map quarterly FRED date (e.g. '2026-01-01') to quarter-end YYYY-MM ('2026-03')."""
    return shift_ym(obs_date[:7], 2)


def _target_ym_for_obs(obs_date, quarterly=False):
    return _quarter_end_ym(obs_date) if quarterly else obs_date[:7]


def _feature_ym_for_target(target_ym, lag_periods, quarterly=False):
    step = 3 if quarterly else 1
    return shift_ym(target_ym, -lag_periods * step)


def _build_feature_vector(target_ym, target_triples, feature_triples, target_spec, cutoff_rel_date=None):
    """Build feature vector for `target_ym`; when `cutoff_rel_date` is set, strictly filter < cutoff_rel_date."""
    quarterly = bool(target_spec.get('quarterly'))
    t_filt = _filter_triples_before(target_triples, cutoff_rel_date) if cutoff_rel_date else target_triples
    f_filt = {
        sid: (_filter_triples_before(rows, cutoff_rel_date) if cutoff_rel_date else rows)
        for sid, rows in feature_triples.items()
    }
    vec = []
    for sid, transform, lag, _label in target_spec['features']:
        if sid == '__target__':
            src_id = target_spec['series_id']
            src_triples = t_filt
        else:
            src_id = sid
            src_triples = f_filt.get(sid, [])
        feat_ym = _feature_ym_for_target(target_ym, lag, quarterly=quarterly)
        vec.append(_compute_transform_for_ym(src_triples, src_id, transform, feat_ym))
    return vec


def load_ism_history(target_id, cutoff=None):
    """Load ISM target history from data/ism_verified.json + CALENDAR_DIR/history.json."""
    by_month = {}
    if target_id in ('ISM_MFG', 'ISM_SVC'):
        key = 'services' if target_id == 'ISM_SVC' else 'ism'
        try:
            raw = json.loads((ROOT / 'data' / 'ism_verified.json').read_text(encoding='utf-8'))
            for d, v in ((raw.get('series') or {}).get(key) or {}).get('values', []):
                ym = str(d)[:7]
                if not cutoff or f'{ym}-01' <= cutoff[:10]:
                    by_month[f'{ym}-01'] = float(v)
        except (OSError, ValueError, TypeError):
            pass

    title_want = {
        'ISM_MFG': 'ism manufacturing pmi',
        'ISM_SVC': 'ism services pmi',
        'ISM_PRICES': 'ism manufacturing prices',
    }.get(target_id, '')
    try:
        hist = json.loads((CALENDAR_DIR / 'history.json').read_text(encoding='utf-8'))
        entries = list(hist.values()) if isinstance(hist, dict) else (hist if isinstance(hist, list) else [])
        for row in entries:
            if not isinstance(row, dict):
                continue
            if re.sub(r'\s+', ' ', str(row.get('title') or '').strip().lower()) != title_want:
                continue
            val = event_parsing.parse_number(row.get('actual'))
            day = str(row.get('dateET') or row.get('date') or '')[:10]
            if val is None or not day:
                continue
            if cutoff and day > cutoff[:10]:
                continue
            # Release in early month M corresponds to reference month M-1.
            obs_ym = shift_ym(day[:7], -1)
            by_month.setdefault(f'{obs_ym}-01', float(val))
    except (OSError, ValueError, TypeError):
        pass

    return [[d, by_month[d]] for d in sorted(by_month)]


def _ism_diffusion_bridge(target_id, target_ym, feature_triples, cutoff_rel_date=None):
    """Deterministic regional-Fed / activity diffusion bridge when ISM target history < min_train."""
    f_filt = {
        sid: (_filter_triples_before(rows, cutoff_rel_date) if cutoff_rel_date else rows)
        for sid, rows in feature_triples.items()
    }
    if target_id == 'ISM_MFG':
        vals = []
        drivers = []
        for sid, label in (('GACDINA066MNFRBNY', 'Empire State Manufacturing'),
                           ('GACDFSA066MSFRBPHI', 'Philly Fed Manufacturing')):
            v = _compute_transform_for_ym(f_filt.get(sid, []), sid, 'level', target_ym)
            if math.isfinite(v):
                vals.append(v)
                drivers.append({'id': sid, 'label': label, 'value': round(v, 4), 'beta': round(0.25 / 2, 4), 'contribution': 0.0})
        if vals:
            avg_d = sum(vals) / len(vals)
            point = max(25.0, min(75.0, 50.0 + 0.25 * avg_d))
            for d in drivers:
                d['beta'] = round(0.25 / len(vals), 4)
                d['contribution'] = round(d['value'] * d['beta'], 4)
            return point, drivers, 'diffusion_bridge'
    elif target_id == 'ISM_PRICES':
        vals = []
        drivers = []
        for sid, label in (('PPCDINA066MNFRBNY', 'Empire State Prices Paid'),
                           ('PPCDFSA066MSFRBPHI', 'Philly Fed Prices Paid')):
            v = _compute_transform_for_ym(f_filt.get(sid, []), sid, 'level', target_ym)
            if math.isfinite(v):
                vals.append(v)
                drivers.append({'id': sid, 'label': label, 'value': round(v, 4), 'beta': 0.35, 'contribution': 0.0})
        if vals:
            avg_d = sum(vals) / len(vals)
            point = max(20.0, min(90.0, 50.0 + 0.35 * avg_d))
            for d in drivers:
                d['beta'] = round(0.35 / len(vals), 4)
                d['contribution'] = round(d['value'] * d['beta'], 4)
            return point, drivers, 'diffusion_bridge'
    elif target_id == 'ISM_SVC':
        lag1_ym = shift_ym(target_ym, -1)
        z_terms = []
        drivers = []
        for sid, label in (('SRVPRD', 'Service-Providing Employment (MoM %)'),
                           ('RSAFS', 'Retail Sales (MoM %)')):
            triples = f_filt.get(sid, [])
            m_vals = []
            for k in range(1, 25):
                mv = _compute_transform_for_ym(triples, sid, 'mom_pct', shift_ym(lag1_ym, -k + 1))
                if math.isfinite(mv):
                    m_vals.append(mv)
            cur = _compute_transform_for_ym(triples, sid, 'mom_pct', lag1_ym)
            if math.isfinite(cur) and len(m_vals) >= 6:
                mu = sum(m_vals) / len(m_vals)
                sd = math.sqrt(sum((x - mu) ** 2 for x in m_vals) / len(m_vals)) or 1.0
                z = (cur - mu) / sd
                z_terms.append(z)
                drivers.append({'id': sid, 'label': label, 'value': round(cur, 4), 'beta': 0.15, 'contribution': round(0.15 * z, 4)})
        if z_terms:
            point = max(30.0, min(70.0, 50.0 + 1.5 * (sum(z_terms) / len(z_terms))))
            return point, drivers, 'diffusion_bridge'
    return None, [], 'diffusion_bridge'


def _fomc_nowcast(series_rows, cutoff, fed_context=None):
    """Quantized 25bp FOMC target rate prediction bounded +/-0.50% from current DFEDTARU."""
    ctx = fed_context if (fed_context and not series_rows) else fed.fed_macro_context(series_rows, cutoff=cutoff)
    pol = ctx.get('policy') or {}
    pr = ctx.get('pricing') or {}
    rls = ctx.get('rules') or {}
    sep = ctx.get('sep') or {}

    current_upper = pol.get('upper')
    if current_upper is None:
        upper_rows = [r for r in (series_rows or {}).get('DFEDTARU', []) if str(r[0])[:10] <= cutoff[:10]]
        if upper_rows:
            current_upper = float(upper_rows[-1][1])
    if current_upper is None:
        return None

    signals = []
    drivers = []
    spread_3m = pr.get('spread3m')
    if spread_3m is not None:
        implied_3m = current_upper + spread_3m
        signals.append((0.50, implied_3m))
        drivers.append({'id': 'DTB3', 'label': '3m T-bill spread vs EFFR', 'value': round(spread_3m, 4), 'beta': 0.50, 'contribution': round(0.50 * spread_3m, 4)})

    sep_med = sep.get('median')
    if sep_med is not None:
        signals.append((0.25, float(sep_med)))
        drivers.append({'id': 'FEDTARMD', 'label': 'FOMC SEP median path', 'value': round(float(sep_med), 4), 'beta': 0.25, 'contribution': round(0.25 * (float(sep_med) - current_upper), 4)})

    rule_vals = [v for v in (rls.get('taylorRate'), rls.get('balancedRate')) if v is not None]
    if rule_vals:
        rule_avg = sum(rule_vals) / len(rule_vals)
        signals.append((0.15, rule_avg))
        drivers.append({'id': 'TAYLOR', 'label': 'Taylor / Balanced rules avg', 'value': round(rule_avg, 4), 'beta': 0.15, 'contribution': round(0.15 * (rule_avg - current_upper), 4)})

    spread_2y = pr.get('spread2y')
    if spread_2y is not None:
        implied_2y = current_upper + 0.5 * spread_2y
        signals.append((0.10, implied_2y))
        drivers.append({'id': 'DGS2', 'label': '2y Treasury spread vs EFFR', 'value': round(spread_2y, 4), 'beta': 0.10, 'contribution': round(0.05 * spread_2y, 4)})

    if signals:
        w_sum = sum(w for w, _ in signals)
        raw_target = sum(w * val for w, val in signals) / w_sum
    else:
        raw_target = current_upper

    raw_step = raw_target - current_upper
    bounded_step = max(-0.50, min(0.50, raw_step))
    quantized = max(0.0, round((current_upper + bounded_step) * 4.0) / 4.0)
    return {
        'point': float(quantized),
        'current_upper': float(current_upper),
        'raw_target': float(raw_target),
        'drivers': drivers,
        'model_type': 'fed_rule_quantized',
    }


def _select_target_spec(family, target_name=None):
    fam = (family or '').strip().lower()
    if fam not in FAMILY_SPECS:
        raise ValueError(f'Unknown nowcaster family: {family}')
    spec_group = FAMILY_SPECS[fam]
    if target_name:
        for key, tspec in spec_group['targets'].items():
            if key == target_name or tspec['name'].lower() == target_name.strip().lower():
                return key, tspec
        _, _, resolved = resolve_target(target_name)
        if resolved and resolved in spec_group['targets'].values():
            for key, tspec in spec_group['targets'].items():
                if tspec is resolved:
                    return key, tspec
        raise ValueError(f'Unknown target "{target_name}" for family "{fam}"')
    dkey = spec_group['default_target']
    return dkey, spec_group['targets'][dkey]


def _format_estimate(value, unit, decimals):
    if unit == 'K':
        return f'{round(value):.0f}K'
    if unit == '%':
        return f'{value:.{decimals}f}%'
    return f'{value:.{decimals}f}'


def _metrics_from_predictions(preds):
    n = len(preds)
    if n == 0:
        return {
            'nObs': 0,
            'mae': None,
            'rmse': None,
            'persistenceMae': None,
            'persistenceRmse': None,
            'theilU': None,
            'consensusMae': None,
            'directionalAccuracy': None,
            'beatsPersistence': None,
            'beatsConsensus': None,
        }
    errs = [p['actual'] - p['predicted'] for p in preds]
    perrs = [p['actual'] - p['persistence'] for p in preds]
    mae = sum(abs(e) for e in errs) / n
    rmse = math.sqrt(sum(e * e for e in errs) / n)
    p_mae = sum(abs(e) for e in perrs) / n
    p_rmse = math.sqrt(sum(e * e for e in perrs) / n)
    theil_u = rmse / p_rmse if p_rmse > 1e-12 else None

    cons_pairs = [(abs(p['actual'] - p['predicted']), abs(p['actual'] - p['consensus'])) for p in preds if p['consensus'] is not None]
    cons_mae = sum(c for _, c in cons_pairs) / len(cons_pairs) if cons_pairs else None
    paired_model_mae = sum(m for m, _ in cons_pairs) / len(cons_pairs) if cons_pairs else None

    dir_hits = []
    for p in preds:
        da = p['actual'] - p['persistence']
        dp = p['predicted'] - p['persistence']
        if abs(da) > 1e-12:
            dir_hits.append(int((da > 0) == (dp > 0) and abs(dp) > 1e-12))
    dir_acc = sum(dir_hits) / len(dir_hits) if dir_hits else None

    return {
        'nObs': n,
        'mae': round(mae, 4),
        'rmse': round(rmse, 4),
        'persistenceMae': round(p_mae, 4),
        'persistenceRmse': round(p_rmse, 4),
        'theilU': round(theil_u, 4) if theil_u is not None else None,
        'consensusMae': round(cons_mae, 4) if cons_mae is not None else None,
        'directionalAccuracy': round(dir_acc, 4) if dir_acc is not None else None,
        'beatsPersistence': bool(mae < p_mae),
        'beatsConsensus': bool(paired_model_mae < cons_mae) if (cons_mae is not None and paired_model_mae is not None) else None,
    }


def walk_forward_backtest(
    family,
    target_series,
    feature_series,
    vintage_dates=None,
    min_train=36,
    step=1,
    alpha=1.0,
    consensus_series=None,
    target_name=None,
    target_lag_days=None,
    feature_lag_days=None,
):
    """Out-of-sample walk-forward evaluation with strict zero look-ahead leakage."""
    fam = (family or '').strip().lower()
    _, tspec = _select_target_spec(fam, target_name=target_name)
    vmap = _normalize_vintage_map(vintage_dates)
    t_id = tspec['series_id']
    t_triples = _normalize_series_rows(target_series, t_id, vintage_map=vmap, lag_override=target_lag_days)
    f_triples = {
        sid: _normalize_series_rows(rows, sid, vintage_map=vmap, lag_override=(feature_lag_days or {}).get(sid) if isinstance(feature_lag_days, dict) else feature_lag_days)
        for sid, rows in (feature_series or {}).items()
    }

    cons_map = {}
    if isinstance(consensus_series, dict):
        cons_map = {str(d)[:7]: float(v) for d, v in consensus_series.items() if v is not None and math.isfinite(float(v))}
    elif isinstance(consensus_series, list):
        for r in consensus_series:
            if isinstance(r, (list, tuple)) and len(r) >= 2 and r[1] is not None:
                cons_map[str(r[0])[:7]] = float(r[1])
            elif isinstance(r, dict) and r.get('date') and r.get('value') is not None:
                cons_map[str(r['date'])[:7]] = float(r['value'])

    quarterly = bool(tspec.get('quarterly'))
    # Compute ground-truth target series values (actuals) for each observation date.
    target_points = []
    for obs_d, _val, rel_d in t_triples:
        tym = _target_ym_for_obs(obs_d, quarterly=quarterly)
        y_val = _compute_transform_for_ym(t_triples, t_id, tspec['transform'], tym)
        if math.isfinite(y_val):
            target_points.append((obs_d, tym, rel_d, y_val))

    if fam == 'fomc':
        preds = []
        oos_errors = []
        raw_feat_rows = {sid: [[d, v] for d, v, _ in rows] for sid, rows in f_triples.items()}
        raw_feat_rows[t_id] = [[d, v] for d, v, _ in t_triples]
        for idx in range(max(1, min_train), len(target_points), max(1, step)):
            obs_d, tym, rel_d, y_act = target_points[idx]
            y_pers = target_points[idx - 1][3]
            # Strict zero look-ahead: only observations with release_date < rel_d.
            strict_rows = {
                sid: [[d, v] for d, v, r in rows if r < rel_d]
                for sid, rows in ({**f_triples, t_id: t_triples}).items()
            }
            cutoff_strict = (date.fromisoformat(rel_d) - timedelta(days=1)).isoformat()
            res = _fomc_nowcast(strict_rows, cutoff_strict)
            y_hat = res['point'] if res else y_pers
            model_type = res['model_type'] if res else 'persistence'
            scale_rmse = math.sqrt(sum(e * e for e in oos_errors) / len(oos_errors)) if len(oos_errors) >= 3 else 0.25
            half = 1.28 * scale_rmse
            err = y_act - y_hat
            oos_errors.append(err)
            preds.append({
                'date': obs_d,
                'releaseDate': rel_d,
                'actual': round(y_act, 4),
                'predicted': round(y_hat, 4),
                'persistence': round(y_pers, 4),
                'consensus': round(cons_map[tym], 4) if tym in cons_map else None,
                'rangeLow': round(max(0.0, y_hat - half), 4),
                'rangeHigh': round(y_hat + half, 4),
                'error': round(err, 4),
                'modelType': model_type,
            })
        return {
            'family': fam,
            'target': tspec['name'],
            'unit': tspec['unit'],
            **_metrics_from_predictions(preds),
            'predictions': preds,
        }

    preds = []
    oos_errors = []
    start_idx = 1 if (fam == 'ism' and len(target_points) <= min_train) else max(1, min_train)
    for idx in range(start_idx, len(target_points), max(1, step)):
        obs_d, tym, rel_d, y_act = target_points[idx]
        y_pers = target_points[idx - 1][3]

        # Strict zero look-ahead: build training rows ONLY from target points released < rel_d,
        # and feature vectors ONLY from observations released < rel_d (and < rel_k for row k).
        X_train = []
        y_train = []
        for k in range(idx):
            obs_k, tym_k, rel_k, y_k = target_points[k]
            if rel_k >= rel_d:
                continue
            X_train.append(_build_feature_vector(tym_k, t_triples, f_triples, tspec, cutoff_rel_date=rel_k))
            y_train.append(y_k)

        x_pred = _build_feature_vector(tym, t_triples, f_triples, tspec, cutoff_rel_date=rel_d)

        if fam == 'ism' and len(y_train) < max(12, min_train):
            b_pt, _, b_type = _ism_diffusion_bridge(t_id, tym, f_triples, cutoff_rel_date=rel_d)
            if b_pt is not None:
                y_hat, model_type = b_pt, b_type
            else:
                fit = ridge_fit_predict(X_train, y_train, x_pred, alpha=alpha, min_train=min(6, min_train))
                y_hat, model_type = fit['point'], fit['model_type']
        else:
            fit = ridge_fit_predict(X_train, y_train, x_pred, alpha=alpha, min_train=min(min_train, len(y_train)) if len(y_train) >= min_train else min_train)
            y_hat, model_type = fit['point'], fit['model_type']

        if len(oos_errors) >= 3:
            scale_rmse = math.sqrt(sum(e * e for e in oos_errors) / len(oos_errors))
        elif len(y_train) >= 3:
            scale_rmse = float(np.std(y_train, ddof=0))
        else:
            scale_rmse = 0.25
        half = 1.28 * scale_rmse
        err = y_act - y_hat
        oos_errors.append(err)
        preds.append({
            'date': obs_d,
            'releaseDate': rel_d,
            'actual': round(y_act, 4),
            'predicted': round(y_hat, 4),
            'persistence': round(y_pers, 4),
            'consensus': round(cons_map[tym], 4) if tym in cons_map else None,
            'rangeLow': round(y_hat - half, 4),
            'rangeHigh': round(y_hat + half, 4),
            'error': round(err, 4),
            'modelType': model_type,
        })

    return {
        'family': fam,
        'target': tspec['name'],
        'unit': tspec['unit'],
        **_metrics_from_predictions(preds),
        'predictions': preds,
    }


def _cleveland_nowcast_for(tspec, leading_context, ref_month):
    if not leading_context or not tspec.get('cleveland_kind'):
        return None
    clev = (leading_context.get('officialNowcasts') or {}).get('clevelandFed') or {}
    if not clev.get('available'):
        return None
    table_key, metric_key = tspec['cleveland_kind']
    table = clev.get(table_key) or {}
    entry = table.get(ref_month) or (table.get(clev.get('latestMonth')) if clev.get('latestMonth') == ref_month else None)
    if not isinstance(entry, dict):
        # Allow latestMonth if ref_month is missing and latestMonth is within 1 month of ref_month.
        lm = clev.get('latestMonth')
        if lm and lm in (ref_month, shift_ym(ref_month, 1), shift_ym(ref_month, -1)):
            entry = table.get(lm)
    if isinstance(entry, dict) and entry.get(metric_key) is not None:
        val = float(entry[metric_key])
        return val if math.isfinite(val) else None
    return None


def _claims_spec(title):
    text = (title or '').strip().lower()
    if 'continuing claims' in text:
        return {'series_id': 'CCSA', 'name': 'Continuing Claims', 'lag': DEFAULT_LAG_DAYS['CCSA'], 'floor': 20.0}
    if re.search(r'unemployment claims|jobless claims', text) and 'continuing' not in text:
        return {'series_id': 'ICSA', 'name': 'Unemployment Claims', 'lag': DEFAULT_LAG_DAYS['ICSA'], 'floor': 8.0}
    return None


def _claims_nowcast(event, spec, historical_series=None, now=None):
    """Weekly claims nowcast from prints already released before the event date."""
    now = now or datetime.now(timezone.utc)
    event_day = ((event or {}).get('date') or now.isoformat())[:10]
    sid = spec['series_id']
    rows = None
    if historical_series is not None and sid in historical_series:
        rows = historical_series[sid]
    else:
        try:
            rows, _, _ = leading_indicators.cached_rows(sid, now)
        except Exception:
            rows = None
    triples = _normalize_series_rows(rows or [], sid, lag_override=spec['lag'])
    published = []
    for obs_d, value, rel_d in triples:
        if rel_d >= event_day:
            continue
        level = float(value)
        if level >= 10000:
            level = level / 1000.0
        published.append((obs_d, level, rel_d))
    if not published:
        return {'available': False, 'family': 'claims', 'target': spec['name'], 'reason': 'No released claims print is available yet.'}

    levels = [item[1] for item in published]
    window = levels[-4:]
    point = 0.7 * levels[-1] + 0.3 * (sum(window) / len(window))
    diffs = [abs(levels[i] - levels[i - 1]) for i in range(1, len(levels))]
    scale = float(np.std(diffs, ddof=0)) if len(diffs) >= 3 else spec['floor']
    half = 1.28 * max(scale, spec['floor'] / 2.0)
    persist_errs = [abs(levels[i] - levels[i - 1]) for i in range(max(1, len(levels) - 12), len(levels))]
    oos_mae = round(sum(persist_errs) / len(persist_errs), 4) if persist_errs else None
    return {
        'available': True,
        'family': 'claims',
        'target': spec['name'],
        'targetSeries': sid,
        'pointEstimate': round(float(point), 4),
        'formatted': _format_estimate(float(point), 'K', 0),
        'unit': 'K',
        'rangeLow': round(point - half, 4),
        'rangeHigh': round(point + half, 4),
        'oosMae': oos_mae,
        'oosRmse': None,
        'modelType': 'claims_persistence_blend',
        'drivers': [{
            'id': sid,
            'label': 'Latest released claims print (thousands)',
            'value': round(levels[-1], 4),
            'beta': 0.7,
            'contribution': round(0.7 * levels[-1], 4),
        }],
        'baselineMean': round(float(sum(window) / len(window)), 4),
    }


def nowcast_event(event, leading_context=None, historical_series=None, now=None):
    """Produce a calibrated quantitative nowcast for a Tier-1 event using full 4-year series history."""
    title = (event or {}).get('title')
    claims = _claims_spec(title)
    if claims:
        return _claims_nowcast(event, claims, historical_series=historical_series, now=now)
    family, _tkey, tspec = resolve_target(title)
    if not family:
        return {'available': False, 'reason': 'Event is not mapped to a Tier-1 quantitative nowcast family.'}

    now = now or datetime.now(timezone.utc)
    cutoff = ((event or {}).get('date') or now.isoformat())[:10]
    ref_period = (leading_context or {}).get('referencePeriod') or leading_indicators.infer_reference_period(title, cutoff)
    ref_month = ref_period['endMonth']
    quarterly = bool(tspec.get('quarterly'))

    t_id = tspec['series_id']
    needed_ids = {t_id} | {sid for sid, _, _, _ in tspec['features'] if sid != '__target__'}
    if family == 'fomc':
        needed_ids |= set(leading_indicators._FED_CONTEXT_IDS)
    elif family == 'ism':
        if t_id == 'ISM_MFG':
            needed_ids |= {'GACDINA066MNFRBNY', 'GACDFSA066MSFRBPHI'}
        elif t_id == 'ISM_PRICES':
            needed_ids |= {'PPCDINA066MNFRBNY', 'PPCDFSA066MSFRBPHI'}
        elif t_id == 'ISM_SVC':
            needed_ids |= {'SRVPRD', 'RSAFS'}

    raw_series = {}
    if historical_series is not None:
        for sid in needed_ids:
            if sid in historical_series:
                raw_series[sid] = [
                    [str(r[0])[:10], float(r[1])]
                    for r in historical_series[sid]
                    if r and len(r) >= 2 and r[1] is not None and str(r[0])[:10] <= cutoff
                ]
    else:
        for sid in needed_ids:
            if sid.startswith('ISM_'):
                continue
            try:
                rows, _, _ = leading_indicators.cached_rows(sid, now)
                raw_series[sid] = [
                    [str(r[0])[:10], float(r[1])]
                    for r in rows
                    if r and len(r) >= 2 and r[1] is not None and str(r[0])[:10] <= cutoff
                ]
            except Exception:
                continue

    if family == 'ism' and t_id not in raw_series:
        raw_series[t_id] = load_ism_history(t_id, cutoff=cutoff)

    if family == 'fomc':
        fomc_res = _fomc_nowcast(raw_series, cutoff, fed_context=(leading_context or {}).get('fedContext'))
        if not fomc_res:
            return {'available': False, 'family': family, 'target': tspec['name'], 'reason': 'Insufficient Fed policy/rate series.'}
        point = fomc_res['point']
        oos_mae = oos_rmse = None
        if len(raw_series.get(t_id, [])) >= 18:
            bt = walk_forward_backtest('fomc', raw_series[t_id], raw_series, min_train=min(24, max(6, len(raw_series[t_id]) // 2)))
            oos_mae, oos_rmse = bt['mae'], bt['rmse']
        half = 1.28 * oos_rmse if oos_rmse is not None else 0.25
        range_low = round(max(0.0, point - half), 4)
        range_high = round(point + half, 4)
        return {
            'available': True,
            'family': family,
            'target': tspec['name'],
            'targetSeries': t_id,
            'referencePeriod': ref_period,
            'pointEstimate': round(point, 4),
            'formatted': _format_estimate(point, tspec['unit'], tspec['decimals']),
            'unit': tspec['unit'],
            'rangeLow': range_low,
            'rangeHigh': range_high,
            'oosMae': oos_mae,
            'oosRmse': oos_rmse,
            'modelType': fomc_res['model_type'],
            'drivers': fomc_res['drivers'],
            'baselineMean': round(fomc_res['current_upper'], 4),
        }

    t_rows = raw_series.get(t_id, [])
    t_triples = _normalize_series_rows(t_rows, t_id)
    f_triples = {sid: _normalize_series_rows(rows, sid) for sid, rows in raw_series.items() if sid != t_id}

    # Build training samples strictly from already-completed reference periods (< ref_month).
    train_targets = []
    for obs_d, _v, _rel in t_triples:
        tym = _target_ym_for_obs(obs_d, quarterly=quarterly)
        if tym >= ref_month:
            continue
        yv = _compute_transform_for_ym(t_triples, t_id, tspec['transform'], tym)
        if math.isfinite(yv):
            train_targets.append((obs_d, tym, yv))

    X_train = [_build_feature_vector(tym, t_triples, f_triples, tspec) for _, tym, _ in train_targets]
    y_train = [yv for _, _, yv in train_targets]
    x_pred = _build_feature_vector(ref_month, t_triples, f_triples, tspec)

    if family == 'ism' and len(y_train) < 12:
        b_pt, b_drivers, b_type = _ism_diffusion_bridge(t_id, ref_month, f_triples)
        if b_pt is not None:
            point = b_pt
            drivers = b_drivers
            model_type = b_type
            y_mean = float(np.mean(y_train)) if y_train else point
        else:
            fit = ridge_fit_predict(X_train, y_train, x_pred, alpha=tspec['alpha'], min_train=6)
            point, model_type, y_mean = fit['point'], fit['model_type'], fit['y_mean']
            drivers = []
    else:
        fit = ridge_fit_predict(X_train, y_train, x_pred, alpha=tspec['alpha'], min_train=6)
        point = fit['point']
        model_type = fit['model_type']
        y_mean = fit['y_mean']
        drivers = []
        for idx_pos, feat_idx in enumerate(fit['valid_indices']):
            sid, _tr, _lag, label = tspec['features'][feat_idx]
            drivers.append({
                'id': t_id if sid == '__target__' else sid,
                'label': label,
                'value': round(float(x_pred[feat_idx]), 4),
                'beta': round(fit['betas'][idx_pos], 4),
                'contribution': round(fit['driver_contributions'][idx_pos], 4),
            })

    if not y_train and not drivers:
        return {'available': False, 'family': family, 'target': tspec['name'], 'reason': 'Insufficient historical data.'}

    # Optional Cleveland Fed blend on CPI / PCE families.
    clev_val = _cleveland_nowcast_for(tspec, leading_context, ref_month)
    if clev_val is not None:
        ridge_pt = point
        point = 0.5 * clev_val + 0.5 * ridge_pt
        model_type = f'{model_type}+cleveland_blend'
        drivers.append({
            'id': 'CLEVELAND_FED',
            'label': 'Cleveland Fed Inflation Nowcast (50% blend)',
            'value': round(clev_val, 4),
            'beta': 0.5,
            'contribution': round(0.5 * (clev_val - ridge_pt), 4),
        })

    # Clamping physical bounds where applicable.
    if family == 'ism':
        point = max(0.0, min(100.0, point))
    elif t_id == 'UNRATE':
        point = max(0.0, point)

    # Walk-forward OOS error calibration on available history.
    oos_mae = oos_rmse = None
    if len(train_targets) >= 18:
        bt_min = min(36, max(12, len(train_targets) // 2))
        bt = walk_forward_backtest(
            family,
            t_rows,
            {k: v for k, v in raw_series.items() if k != t_id},
            min_train=bt_min,
            alpha=tspec['alpha'],
            target_name=tspec['name'],
        )
        oos_mae, oos_rmse = bt['mae'], bt['rmse']

    if oos_rmse is not None and oos_rmse > 0:
        half = 1.28 * oos_rmse
    elif len(y_train) >= 3:
        half = 1.28 * max(float(np.std(y_train, ddof=0)), 0.05)
    else:
        half = 1.5 if family == 'ism' else 0.25

    range_low = round(point - half, 4)
    range_high = round(point + half, 4)
    if family == 'ism':
        range_low = max(0.0, range_low)
        range_high = min(100.0, range_high)
    elif t_id == 'UNRATE':
        range_low = max(0.0, range_low)

    return {
        'available': True,
        'family': family,
        'target': tspec['name'],
        'targetSeries': t_id,
        'referencePeriod': ref_period,
        'pointEstimate': round(float(point), 4),
        'formatted': _format_estimate(float(point), tspec['unit'], tspec['decimals']),
        'unit': tspec['unit'],
        'rangeLow': range_low,
        'rangeHigh': range_high,
        'oosMae': oos_mae,
        'oosRmse': oos_rmse,
        'modelType': model_type,
        'drivers': drivers,
        'baselineMean': round(float(y_mean), 4),
    }


def _evaluate_cli(family, target_name=None, min_train=24):
    now = datetime.now(timezone.utc)
    _, tspec = _select_target_spec(family, target_name=target_name)
    t_id = tspec['series_id']
    needed = {sid for sid, _, _, _ in tspec['features'] if sid != '__target__'}
    if family == 'fomc':
        needed |= set(leading_indicators._FED_CONTEXT_IDS)
    elif family == 'ism':
        needed |= {'GACDINA066MNFRBNY', 'GACDFSA066MSFRBPHI', 'PPCDINA066MNFRBNY', 'PPCDFSA066MSFRBPHI', 'SRVPRD', 'RSAFS'}

    if family == 'ism':
        target_rows = load_ism_history(t_id)
    else:
        target_rows, _, _ = leading_indicators.cached_rows(t_id, now)

    feature_rows = {}
    for sid in sorted(needed):
        try:
            feature_rows[sid] = leading_indicators.cached_rows(sid, now)[0]
        except Exception:
            continue

    eff_min = min(min_train, max(6, len(target_rows) // 2)) if target_rows else min_train
    return walk_forward_backtest(family, target_rows, feature_rows, min_train=eff_min, target_name=target_name)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Walk-forward quantitative nowcaster evaluator.')
    parser.add_argument('--family', required=True, choices=sorted(FAMILY_SPECS))
    parser.add_argument('--target', default=None)
    parser.add_argument('--min-train', type=int, default=24)
    args = parser.parse_args()
    print(json.dumps(_evaluate_cli(args.family, target_name=args.target, min_train=args.min_train), indent=2))

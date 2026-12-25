"""COMEX gold quotes and settlements from frozen CME payloads. No network."""
import json

import pytest

import cme_gold

QUOTES = {
    'quoteDelayed': True,
    'quoteDelay': '10 minutes',
    'tradeDate': '24 Dec 2026',
    'quotes': [
        {'quoteCode': 'GCZ6', 'expirationMonth': 'DEC 2026', 'last': '3655.9', 'priorSettle': '3602.6',
         'volume': '12', 'lastTradeDate': '2026-12-29T06:00:00Z', 'isFrontMonth': False, 'updated': '2026-12-24T06:52:25.146Z'},
        {'quoteCode': 'GCF7', 'expirationMonth': 'JAN 2027', 'last': '3656.1', 'priorSettle': '3605.6',
         'volume': '222', 'lastTradeDate': '2027-01-27T06:00:00Z', 'isFrontMonth': False},
        {'quoteCode': 'GCG7', 'expirationMonth': 'FEB 2027', 'last': '3669.6', 'priorSettle': '3618.6',
         'volume': '23278', 'lastTradeDate': '2027-02-24T06:00:00Z', 'isFrontMonth': True},
        {'quoteCode': 'GCK7', 'expirationMonth': 'MAY 2027', 'last': '-', 'priorSettle': '3664.5',
         'volume': '0', 'lastTradeDate': '2027-05-26T05:00:00Z', 'isFrontMonth': False},
    ],
}

SETTLEMENTS = {
    'tradeDate': '12/22/2026',
    'empty': False,
    'settlements': [
        {'month': 'DEC 26', 'settle': '3589.1', 'volume': '31', 'openInterest': '91', 'change': '-28.2'},
        {'month': 'JAN 27', 'settle': '3594.6', 'volume': '393', 'openInterest': '2,252', 'change': '-28.5'},
        {'month': 'FEB 27', 'settle': '3607.3', 'volume': '106,151', 'openInterest': '266,867', 'change': '-28.6'},
        {'month': 'MAY 27', 'settle': '3664.5', 'volume': '0', 'openInterest': '120', 'change': 'UNCH'},
        {'month': 'Total', 'settle': '', 'volume': '106,575', 'openInterest': '269,330'},
    ],
}


def test_parse_quotes_keeps_dash_last_unavailable():
    rows = cme_gold.parse_quotes(QUOTES)
    by = {r['code']: r for r in rows}
    assert by['GCG7']['monthKey'] == '2027-02'
    assert by['GCG7']['last'] == 3669.6
    assert by['GCG7']['volume'] == 23278
    assert by['GCG7']['frontMonth'] is True
    assert by['GCK7']['last'] is None
    assert by['GCK7']['volume'] == 0


def test_parse_settlements_reads_commas_and_skips_total():
    rows = cme_gold.parse_settlements(SETTLEMENTS)
    by = {r['monthKey']: r for r in rows}
    assert 'Total' not in {r['month'] for r in rows}
    assert by['2027-02']['settle'] == 3607.3
    assert by['2027-02']['volume'] == 106151
    assert by['2027-02']['openInterest'] == 266867
    assert by['2027-01']['openInterest'] == 2252


def test_build_picks_highest_open_interest_and_flags_roll():
    out = cme_gold.build(QUOTES, SETTLEMENTS)
    assert out['available'] is True
    assert out['liquid']['code'] == 'GCG7'
    assert out['liquid']['openInterest'] == 266867
    assert out['liquid']['last'] == 3669.6
    assert out['liquid']['settle'] == 3607.3
    assert out['liquid']['volume'] == 106151
    assert out['nearest']['code'] == 'GCG7' or out['nearest']['monthKey'] == '2027-02'
    # Fixture marks GCG7 as front month, so roll is false here.
    assert out['roll'] is False
    curve_by = {r['monthKey']: r for r in out['curve']}
    assert curve_by['2027-02']['volume'] == 106151
    months = [r['monthKey'] for r in out['curve']]
    assert '2027-02' in months
    assert '2027-05' in months  # open interest keeps May on the curve even with last '-'
    assert all(r['last'] is not None or r['volume'] is not None or r['openInterest'] is not None for r in out['curve'])


def test_build_flags_roll_when_nearest_month_is_not_liquid():
    quotes = {
        **QUOTES,
        'quotes': [
            {**QUOTES['quotes'][0], 'isFrontMonth': True},
            QUOTES['quotes'][1],
            {**QUOTES['quotes'][2], 'isFrontMonth': False},
            QUOTES['quotes'][3],
        ],
    }
    out = cme_gold.build(quotes, SETTLEMENTS)
    assert out['nearest']['code'] == 'GCZ6'
    assert out['liquid']['code'] == 'GCG7'
    assert out['roll'] is True


def test_build_liquid_is_highest_oi_not_highest_settlement_volume():
    settlements = {
        **SETTLEMENTS,
        'settlements': [
            SETTLEMENTS['settlements'][0],
            {'month': 'JAN 27', 'settle': '3594.6', 'volume': '9,999,999', 'openInterest': '2,252', 'change': '-28.5'},
            SETTLEMENTS['settlements'][2],
            SETTLEMENTS['settlements'][3],
            SETTLEMENTS['settlements'][4],
        ],
    }
    out = cme_gold.build(QUOTES, settlements)
    assert out['liquid']['code'] == 'GCG7'
    assert out['liquid']['monthKey'] == '2027-02'
    assert out['liquid']['openInterest'] == 266867
    assert out['liquid']['volume'] == 106151


def test_build_falls_back_to_quote_volume_when_settlements_missing():
    out = cme_gold.build(QUOTES, None)
    assert out['settlementsAvailable'] is False
    assert out['liquid']['code'] == 'GCG7'
    assert out['liquid']['openInterest'] is None
    assert out['liquid']['last'] == 3669.6
    assert out['liquid']['volume'] == 23278


def test_build_keeps_settlements_when_quotes_missing():
    out = cme_gold.build(None, SETTLEMENTS)
    assert out['quotesAvailable'] is False
    assert out['liquid']['monthKey'] == '2027-02'
    assert out['liquid']['last'] is None
    assert out['liquid']['settle'] == 3607.3
    assert out['liquid']['openInterest'] == 266867


def test_build_settlements_only_leaves_nearest_and_roll_unknown():
    out = cme_gold.build(None, SETTLEMENTS)
    assert out['quotesAvailable'] is False
    assert out['liquid']['monthKey'] == '2027-02'
    assert out['nearest'] is None
    assert out['roll'] is not True
    assert out['roll'] is None


def test_build_unavailable_when_both_missing():
    out = cme_gold.build(None, None)
    assert out['available'] is False
    assert 'unavailable' in (out['reason'] or '').lower()


def test_fetch_walks_back_empty_settlement_dates(monkeypatch, tmp_path):
    calls = []

    def getter(url):
        calls.append(url)
        if url == cme_gold.QUOTES_URL:
            return json.dumps(QUOTES)
        if 'tradeDate=12/24/2026' in url or 'tradeDate=12/23/2026' in url:
            return json.dumps({'tradeDate': url[-10:], 'empty': True, 'settlements': []})
        if 'tradeDate=12/22/2026' in url:
            return json.dumps(SETTLEMENTS)
        raise AssertionError(url)

    monkeypatch.setattr(cme_gold, 'SNAPSHOT', tmp_path / 'cme-gold.json')
    out = cme_gold.fetch_all(today=__import__('datetime').date(2026, 12, 24), get=getter)
    assert out['available'] is True
    assert out['settlementTradeDate'] == '12/22/2026'
    assert out['liquid']['code'] == 'GCG7'
    assert any('quotes/v2/437' in u for u in calls)


def test_fetch_keeps_snapshot_when_live_download_fails(monkeypatch, tmp_path):
    snap = tmp_path / 'cme-gold.json'
    good = cme_gold.build(QUOTES, SETTLEMENTS)
    snap.write_text(json.dumps(good))
    monkeypatch.setattr(cme_gold, 'SNAPSHOT', snap)

    def getter(url):
        raise OSError('blocked')

    out = cme_gold.fetch_all(today=__import__('datetime').date(2026, 12, 24), get=getter)
    assert out['available'] is True
    assert out['stale'] is True
    assert out['liquid']['code'] == 'GCG7'


def test_fetch_reads_last_good_snapshot_not_feed_cache_wrapper(monkeypatch, tmp_path):
    from config import CACHE_DIR

    assert cme_gold.SNAPSHOT == CACHE_DIR / 'cme-gold-snapshot.json'

    good = cme_gold.build(QUOTES, SETTLEMENTS)
    snap = tmp_path / 'cme-gold-snapshot.json'
    snap.write_text(json.dumps(good))
    monkeypatch.setattr(cme_gold, 'SNAPSHOT', snap)
    (tmp_path / 'cme-gold.json').write_text(json.dumps({
        'savedAt': '2026-12-24T12:00:00+00:00',
        'payload': good,
    }))

    def getter(url):
        raise OSError('blocked')

    out = cme_gold.fetch_all(today=__import__('datetime').date(2026, 12, 24), get=getter)
    assert out['available'] is True
    assert out['stale'] is True
    assert out['liquid']['code'] == 'GCG7'


def test_fetch_raises_when_both_fail_and_no_snapshot(monkeypatch, tmp_path):
    monkeypatch.setattr(cme_gold, 'SNAPSHOT', tmp_path / 'missing-cme-gold-snapshot.json')

    def getter(url):
        raise OSError('blocked')

    with pytest.raises(ValueError, match='COMEX gold futures unavailable'):
        cme_gold.fetch_all(today=__import__('datetime').date(2026, 12, 24), get=getter)


def test_cme_gold_feed_is_whitelisted():
    import json
    from pathlib import Path
    feeds = json.loads((Path(__file__).parent / 'feeds.json').read_text())
    assert feeds['cme-gold']['script'] == 'cme_gold.py'
    assert '--refresh' in feeds['cme-gold']['flags']

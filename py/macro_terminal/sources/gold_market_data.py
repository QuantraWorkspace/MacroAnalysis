"""Keyless XAUS gold chart feed. Source: Yahoo Finance proxy, indicative prices.
The download lives in gold_feed.py; fetching here also scores saved analyses in the accuracy ledger."""
import json
import sys

from app_accuracy import observe_market
from gold_feed import INTERVALS, fetch_market


def fetch_gold(timeframe):
    market = fetch_market(timeframe)
    observe_market(market)
    return market


if __name__ == '__main__':
    try:
        payload = json.loads(sys.stdin.read(2000))
        timeframe = payload.get('timeframe')
        if timeframe not in INTERVALS:
            raise ValueError('Unsupported gold timeframe.')
        from feed_cache import with_cache
        market, offline = with_cache(f'gold-{timeframe}', lambda: fetch_gold(timeframe))
        if offline:
            # Last good candles, clearly marked: the UI shows an offline banner and never analyses them as live.
            market = {**market, **offline, 'stale': True}
        print(json.dumps({'market': market}, allow_nan=False))
    except Exception as error:
        print(json.dumps({'error': str(error) if isinstance(error, ValueError) else 'Invalid market data request.'}))

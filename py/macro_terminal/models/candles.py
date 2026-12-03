"""Candle validation shared by technical_analysis and the gold feed (leaf module: no project imports)."""
from datetime import datetime, timezone
import math


def validate_input(payload):
    timeframe = payload.get('timeframe')
    if timeframe not in ('5m', '15m', '1h', '4h', '1d'):
        raise ValueError('Select a supported timeframe.')
    candles = payload.get('candles')
    if not isinstance(candles, list) or not 30 <= len(candles) <= 500:
        raise ValueError('Supply between 30 and 500 gold candles.')
    clean = []
    for candle in candles:
        try:
            time = datetime.fromisoformat(str(candle['time']).replace('Z', '+00:00'))
            if time.tzinfo is None:
                raise ValueError('Candle timestamps must include a timezone.')
            row = {'time': time.astimezone(timezone.utc).isoformat()}
            for field in ('open', 'high', 'low', 'close'):
                value = candle[field]
                if isinstance(value, bool):
                    raise ValueError('Invalid price.')
                row[field] = float(value)
            if not all(math.isfinite(row[k]) and row[k] > 0 for k in ('open', 'high', 'low', 'close')):
                raise ValueError('Prices must be positive and finite.')
            if not row['low'] <= min(row['open'], row['close']) <= max(row['open'], row['close']) <= row['high']:
                raise ValueError('Invalid candle high/low.')
            if clean and row['time'] <= clean[-1]['time']:
                raise ValueError('Candles must have unique timestamps in ascending order.')
            clean.append(row)
        except (KeyError, TypeError, OverflowError) as error:
            raise ValueError('Each candle requires time, open, high, low and close.') from error
    return {'symbol': 'XAU/USD', 'timeframe': timeframe, 'candles': clean}

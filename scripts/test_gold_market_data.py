import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
import gold_feed
import gold_market_data as gm

class GoldFeedTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        self.raw = {'points':[dict(t=int((self.now-timedelta(hours=i)).timestamp()), o=2600,h=2610,l=2590,c=2605) for i in range(150)], 'data_state':{'status':'fresh','as_of':self.now.isoformat()}}

    def fetch(self, timeframe='1h'):
        raw = self.raw
        class Response:
            def __enter__(self): return self
            def __exit__(self,*args): pass
            def read(self): return json.dumps(raw).encode()
        with patch.object(gold_feed, 'open_url', return_value=Response()) as request:
            result = gm.fetch_gold(timeframe)
            self.assertNotIn('apikey', request.call_args[0][0].full_url)
            return result

    def test_keyless_candles_and_open_bar_exclusion(self):
        result = self.fetch()
        self.assertEqual(len(result['candles']),150)
        self.assertEqual(len(result['closedCandles']),149)
        self.assertFalse(result['stale'])

    def test_stale_provider_and_missing_metadata(self):
        self.raw['data_state']['status']='stale'
        self.assertTrue(self.fetch()['stale'])
        del self.raw['data_state']
        self.assertTrue(self.fetch()['stale'])

    def test_old_source_timestamp(self):
        self.raw['data_state']['as_of']=(self.now-timedelta(days=5)).isoformat()
        self.assertTrue(self.fetch()['stale'])

    def test_four_hour_aggregation(self):
        result = self.fetch('4h')
        self.assertGreaterEqual(len(result['closedCandles']),30)
        self.assertEqual(result['candles'][0]['high'],2610)
        self.assertEqual(datetime.fromisoformat(result['candles'][0]['time']).hour % 4,0)

    def test_invalid_prices(self):
        self.raw['points'][0]['l']=3000
        with self.assertRaises(ValueError): self.fetch()

    def test_invalid_timeframe_and_network_failure(self):
        with self.assertRaises(ValueError): gm.fetch_gold('bad')
        with patch.object(gold_feed, 'open_url', side_effect=Exception('offline')):
            with self.assertRaisesRegex(ValueError,'unavailable'):gm.fetch_gold('1h')

if __name__ == '__main__':unittest.main()

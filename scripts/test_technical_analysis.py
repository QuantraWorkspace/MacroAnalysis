import copy
import json
import unittest
import tempfile
from pathlib import Path
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
import technical_analysis as ta

class TechnicalAnalysisTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        ledger_patch = patch('app_accuracy.LEDGER', Path(temporary.name) / 'outcomes.json')
        ledger_patch.start()
        self.addCleanup(ledger_patch.stop)
        start = datetime(2025, 10, 1, tzinfo=timezone.utc)
        self.data = {'timeframe': '1h', 'candles': [dict(time=(start+timedelta(hours=i)).isoformat(), open=2600, high=2610, low=2590, close=2605) for i in range(30)]}
        self.data['candles'][10]['low'] = 2580
        self.data['structure'] = ta.calculate(self.data['candles'], '1h')
        self.candidate = self.data['structure']['candidates'][0]
        self.result = {'bias': 'bullish', 'summary': 'Confirmed support.', 'zones': [dict(candidateId=self.candidate['id'], label='Support', confidence='medium', reason='Confirmed pivot; close below the boundary invalidates it.')]}

    def test_invalid_candles_rejected(self):
        for field, value in [('low', 2700), ('close', float('nan')), ('open', True), ('time', '2026-10-01')]:
            data = copy.deepcopy(self.data)
            data['candles'][0][field] = value
            with self.assertRaises(ValueError): ta.validate_input(data)
        duplicate = copy.deepcopy(self.data)
        duplicate['candles'][1]['time'] = duplicate['candles'][0]['time']
        with self.assertRaises(ValueError): ta.validate_input(duplicate)

    def test_invented_zones_rejected(self):
        for field, value in [('candidateId', 'invented'), ('confidence', '99%'), ('reason', '')]:
            result = copy.deepcopy(self.result)
            result['zones'][0][field] = value
            with self.assertRaises(ValueError): ta.validate_result(result, self.data)
        result = copy.deepcopy(self.result)
        result['zones'][0]['low'] = 9000
        self.assertEqual(ta.validate_result(result, self.data)['zones'][0]['low'], self.candidate['low'])
        result['zones'] *= 2
        with self.assertRaises(ValueError): ta.validate_result(result, self.data)

    def test_ai_response_and_asof(self):
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(inner): return json.dumps({'candidates':[{'finishReason':'STOP', 'content':{'parts':[{'text':json.dumps(self.result)}]}}]}).encode()
        with patch.object(ta, 'config', return_value={'key':'test', 'model':'test'}), patch.object(ta, 'open_url', return_value=Response()), patch('gold_market_data.fetch_gold', side_effect=ValueError('offline')):
            result = ta.analyze(self.data)
            self.assertEqual(result['candleCount'], 30)
            self.assertEqual(result['asOf'], self.data['candles'][-1]['time'])
            self.assertEqual(result['zones'][0]['low'], self.candidate['low'])
            self.assertEqual(len(result['higherTimeframes']), 2)
            self.assertIn('unavailable', result['higherTimeframes'][0])

    def test_context_excludes_future_candles(self):
        start = datetime(2025, 9, 20, tzinfo=timezone.utc)
        bars = [dict(time=(start+timedelta(hours=4*i)).isoformat(), open=2600, high=2610, low=2590, close=2605) for i in range(100)]
        captured = []
        class Response:
            def __enter__(inner): return inner
            def __exit__(inner, *args): pass
            def read(inner): return json.dumps({'candidates':[{'finishReason':'STOP','content':{'parts':[{'text':json.dumps(self.result)}]}}]}).encode()
        def request(req, **kwargs):
            captured.append(json.loads(req.data))
            return Response()
        with patch.object(ta,'config',return_value={'key':'test','model':'test'}), patch.object(ta, 'open_url',side_effect=request), patch('gold_market_data.fetch_gold',return_value={'closedCandles':bars}):
            result = ta.analyze(self.data)
        cutoff = datetime.fromisoformat(self.data['candles'][-1]['time']) + timedelta(hours=1)
        self.assertLessEqual(datetime.fromisoformat(result['higherTimeframes'][0]['asOf'])+timedelta(hours=4), cutoff)
        self.assertIn('structure', json.loads(captured[0]['contents'][0]['parts'][0]['text']))

    def test_open_candle_rejected(self):
        data = copy.deepcopy(self.data)
        start = datetime.now(timezone.utc)
        for i,c in enumerate(data['candles']):
            c['time'] = (start-timedelta(hours=29-i)).isoformat()
        with patch.object(ta,'config',return_value={'key':'test','model':'test'}):
            with self.assertRaisesRegex(ValueError,'closed candles'): ta.analyze(data)

    def test_missing_key(self):
        with patch.object(ta, 'config', return_value={'key':''}):
            with self.assertRaisesRegex(ValueError, 'API key'): ta.analyze(self.data)

if __name__ == '__main__': unittest.main()

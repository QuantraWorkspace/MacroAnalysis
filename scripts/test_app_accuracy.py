import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import app_accuracy as aa

class OutcomeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.patcher=patch.object(aa,'LEDGER',Path(self.temp.name)/'outcomes.json');self.patcher.start();self.addCleanup(self.patcher.stop)
        self.live=patch.object(aa,'live_model',return_value='v1');self.live.start();self.addCleanup(self.live.stop)   # legacy v1 ledger behaviour
        self.calendar=patch('accuracy.report',return_value={'scored':0,'pending':0,'groups':[],'events':[]});self.calendar.start();self.addCleanup(self.calendar.stop)
        self.desk=patch('desk_accuracy.update_and_report',return_value={'usdScore':{'scored':0,'pending':0,'events':[]},'regime':{'scored':0,'pending':0,'events':[]},'fxPairs':{'scored':0,'pending':0,'events':[]}});self.desk.start();self.addCleanup(self.desk.stop)
        self.data={'mode':'current','series':[dict(id='cpi',name='CPI',unit='%',points=[['2025-01-01',3]],retrievedAt='2025-02-01T00:00:00+00:00',url='https://example.com/cpi')]}
        self.forecast={'generatedAt':'2025-02-01T00:00:00+00:00','predictions':[dict(id='cpi',name='CPI',unit='%',target_date='2025-02-01',estimate=3.2,baseline=3)]}

    def test_empty_report_does_not_create_storage(self):
        self.assertEqual(aa.report(self.data)['indicators']['scored'],0)
        self.assertFalse(aa.LEDGER.exists())

    def test_first_forecast_and_outcome_frozen(self):
        aa.freeze_forecast(self.forecast,self.data)
        later=copy.deepcopy(self.forecast);later['predictions'][0]['estimate']=10
        aa.freeze_forecast(later,self.data)
        self.data['series'][0]['points'].append(['2025-02-01',3.1]);self.data['series'][0]['retrievedAt']='2025-03-01T00:00:00+00:00'
        result=aa.report(self.data)['indicators']
        self.assertEqual(result['events'][0]['estimate'],3.2)
        self.assertAlmostEqual(result['groups'][0]['mae'],.1)
        self.assertAlmostEqual(result['groups'][0]['baselineMae'],.1)
        self.data['series'][0]['points'][-1][1]=4
        self.assertEqual(aa.report(self.data)['indicators']['events'][0]['actual'],3.1)

    def test_no_scoring_from_old_snapshot_or_failed_refresh(self):
        aa.freeze_forecast(self.forecast,self.data)
        self.data['series'][0]['points'].append(['2025-02-01',3.1])
        self.assertEqual(aa.report(self.data)['indicators']['scored'],0)
        self.data['series'][0].update(retrievedAt='2025-03-01T00:00:00+00:00',status='refresh_failed')
        self.assertEqual(aa.report(self.data)['indicators']['scored'],0)

    def test_already_observed_forecast_excluded(self):
        self.data['series'][0]['points'].append(['2025-02-01',3.1])
        aa.freeze_forecast(self.forecast,self.data)
        self.assertEqual(aa.report()['indicators']['pending'],0)

    def test_technical_closed_candle_sequence_and_gap(self):
        result={'timeframe':'1h','asOf':'2025-01-01T00:00:00+00:00','analyzedAt':'2025-01-01T01:30:00+00:00','bias':'bullish','candleCount':30,'zones':[dict(id='support:1',label='Support',low=100,high=102,invalidation=100,direction='bullish')]}
        aa.freeze_technical(result)
        def candle(hour,low,close):return dict(time=f'2025-01-01T{hour:02d}:00:00+00:00',low=low,high=104,open=103,close=close)
        market={'timeframe':'1h','stale':False,'closedCandles':[candle(1,98,99),candle(2,101,103)]}
        aa.observe_market(market);aa.observe_market(market)
        row=aa.report()['technical']['events'][0]
        self.assertEqual(row['evaluatedBars'],1)
        self.assertEqual(row['zones'][0]['outcome'],'touched')
        market['closedCandles']=[candle(4,98,99)];aa.observe_market(market)
        row=aa.report()['technical']['events'][0]
        self.assertEqual(row['zones'][0]['outcome'],'invalidated')
        self.assertEqual(row['coverage'],'gaps')
        market['closedCandles']=[candle(5,101,103)];aa.observe_market(market)
        self.assertEqual(aa.report()['technical']['events'][0]['zones'][0]['outcome'],'invalidated')

    def test_generation_registers_prospective_forecast(self):
        import forecast
        data=copy.deepcopy(self.data)
        data['series'].append(dict(id='payrolls', name='Payrolls', unit='million jobs',points=[['2025-01-01',150]]))
        ctx={'targets':[dict(id='cpi',last_date='2025-01-01',last_value=3,persistence_baseline=3,baseline_recent_mae=.2,baseline_test_count=12)]}
        data['series'][0]['decimals']=2
        result={'outlook':'Fixture only','predictions':[dict(id='cpi',target_date='2025-02-01',estimate=3.2,low=3,high=3.5,reason='Fixture',risk='Fixture')]}
        with patch.object(forecast,'config',return_value={'key':'fixture'}), patch.object(forecast,'context',return_value=ctx), patch.object(forecast,'call_gemini',return_value=result), patch.object(forecast,'atomic_json'), patch.object(forecast,'fingerprint',return_value='fixture'), patch('database.save_forecast_run'):
            forecast.generate(data)
        self.assertEqual(aa.report()['indicators']['pending'],1)
        self.assertEqual(aa.report()['indicators']['events'][0]['estimate'],3.2)

    def test_stale_feed_not_evaluated(self):
        aa.freeze_technical(dict(timeframe='1h',asOf='2025-01-01T00:00:00+00:00',analyzedAt='2025-01-01T01:30:00+00:00',bias='neutral',candleCount=30,zones=[]))
        aa.observe_market({'timeframe':'1h','stale':True,'closedCandles':[]})
        self.assertEqual(aa.report()['technical']['events'][0]['evaluatedBars'],0)

if __name__=='__main__':unittest.main()

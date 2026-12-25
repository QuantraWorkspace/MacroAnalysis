import copy
from datetime import date
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from live_data import parse_fred, transformed, fingerprint
from forecast import context, validate, config, generate

# Frozen snapshot of a real FRED/ISM refresh (refreshedAt 2026-10-30) so these
# tests never depend on the network, the local database, or today's date.
FIXTURE = Path(__file__).parent / 'fixtures' / 'current_snapshot.json'
FIXTURE_TODAY = date(2026, 10, 30)

def load_current_data():
    return json.loads(FIXTURE.read_text())

class DataTests(unittest.TestCase):
    def test_csv_missing_future_and_duplicates(self):
        rows='observation_date,TEST\n'+''.join(f'2020-{m:02}-01,{m}\n' for m in range(1,13))+'2021-01-01,.\n2030-01-01,99\n'
        parsed=parse_fred(rows,'TEST',date(2026,9,27))
        self.assertEqual(len(parsed),12)
        with self.assertRaises(ValueError):parse_fred(rows+'2020-01-01,3\n','TEST')
        with self.assertRaises(ValueError):parse_fred(rows+'2022-01-01,nan\n','TEST')
        short='observation_date,FEDTARMD\n2026-01-01,3.9\n2027-01-01,3.4\n2028-01-01,3.1\n'
        self.assertEqual(parse_fred(short,'FEDTARMD',date(2026,12,24), min_rows=1, keep_future=True), [('2026-01-01',3.9),('2027-01-01',3.4),('2028-01-01',3.1)])
        with self.assertRaises(ValueError):
            parse_fred(short,'FEDTARMD',date(2026,12,24))

    def test_exact_month_yoy_and_rate_units(self):
        item={'id':'cpi','note':'test'}
        source={'rows':[('2025-07-01',100),('2025-08-01',200),('2026-07-01',110),('2026-08-01',220)],'url':'source','retrievedAt':'now'}
        result=transformed(item,source,'CPIAUCSL','yoy')
        self.assertEqual([p[1] for p in result['points']],[10,10])
        rate=transformed({'id':'gdp','note':''},{**source,'rows':[('2026-04-01',1.5)]},'A191RL1Q225SBEA','level')
        self.assertEqual(rate['points'][0][1],1.5)
        self.assertEqual(rate['step'],3)

    def test_all_current_series_recent_and_valid(self):
        data=load_current_data()
        self.assertEqual(len(data['series']),17)
        self.assertEqual(data['errors'],{})
        self.assertEqual(len({s['seriesId'] for s in data['series'] if s['provider']=='FRED'}),14)
        for s in data['series']:
            self.assertGreaterEqual(s['points'][-1][0],'2026-04-01')
            self.assertEqual(len({p[0] for p in s['points']}),len(s['points']))
        cpi=next(s for s in data['series'] if s['id']=='cpi')
        self.assertIn('2025-11-01',cpi['gaps'])
        self.assertNotIn('2025-10-01',[p[0] for p in cpi['points']])
        self.assertEqual(data['fingerprint'],fingerprint(data))
        self.assertEqual(len(context(data,FIXTURE_TODAY)['targets']),16)

class ForecastTests(unittest.TestCase):
    def setUp(self):
        self.data=load_current_data()
        self.ctx=context(self.data,FIXTURE_TODAY)
        self.response={'outlook':'Test fixture only','predictions':[dict(id=t['id'],target_date=t['target_date'],estimate=t['last_value'],low=t['last_value'],high=t['last_value'],reason='Test fixture',risk='Test fixture') for t in self.ctx['targets']]}

    def test_output_rejections(self):
        validate(self.response,self.ctx)
        for mutation in ('nan','date','bounds','duplicate'):
            r=copy.deepcopy(self.response)
            if mutation=='nan':r['predictions'][0]['estimate']=float('nan')
            if mutation=='date':r['predictions'][0]['target_date']='2020-01-01'
            if mutation=='bounds':r['predictions'][0]['low']=1e10
            if mutation=='duplicate':r['predictions'][1]=r['predictions'][0]
            with self.assertRaises(ValueError):validate(r,self.ctx)

    def test_failed_or_stale_excluded(self):
        d=copy.deepcopy(self.data);d['series'][0]['status']='refresh_failed'
        self.assertNotIn(d['series'][0]['id'],{t['id'] for t in context(d,FIXTURE_TODAY)['targets']})
        d['refreshedAt']='2020-01-01'
        with self.assertRaises(ValueError):context(d)
        with self.assertRaises(ValueError):context({'mode':'archive'})

    def test_gap_aware_benchmark(self):
        cpi=next(t for t in self.ctx['targets'] if t['id']=='cpi')
        self.assertIn('2025-11-01',cpi['gaps_before'])
        self.assertEqual(cpi['target_date'],'2026-10-01')

    def test_generation_and_secret_storage_isolated(self):
        with tempfile.TemporaryDirectory() as tmp:
            local=Path(tmp)/'local';out=Path(tmp)/'out';out.mkdir()
            env=Path(tmp)/'.env'
            env.write_text('GEMINI_API_KEY="test-key-for-unit-test" # local only\nGEMINI_MODEL=gemini-3.8-flash\n')
            with patch('app_accuracy.LEDGER',local/'outcomes.json'),patch('forecast.LOCAL',local),patch('forecast.ENV_FILE',env),patch('forecast.OUT',out),patch.dict('os.environ',{},clear=True):
                self.assertEqual(config()['key'],'test-key-for-unit-test')
                with patch.dict('os.environ',{'GEMINI_API_KEY':'environment-override'}):
                    self.assertEqual(config()['key'],'environment-override')
                env.write_text('GEMINI_API_KEY=updated-test-key\n')
                self.assertEqual(config()['key'],'updated-test-key')
                with patch('forecast.call_gemini',return_value=copy.deepcopy(self.response)):
                    result=generate(self.data,FIXTURE_TODAY)
                self.assertEqual(len(result['predictions']),17)
                jobs=next(x for x in result['predictions'] if x['id']=='jobs')
                payroll=next(x for x in result['predictions'] if x['id']=='payrolls')
                self.assertAlmostEqual(payroll['estimate'],payroll['last_value']+jobs['estimate']/1000)
                self.assertNotIn('test-key-for-unit-test',(out/'forecast.json').read_text())
                self.assertNotIn('updated-test-key',(out/'forecast.json').read_text())
                self.assertEqual(len(list((local/'forecasts').glob('*.json'))),1)

if __name__=='__main__':unittest.main()

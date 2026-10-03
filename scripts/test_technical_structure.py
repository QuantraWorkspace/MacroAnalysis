import unittest
from datetime import datetime, timezone, timedelta
from technical_structure import calculate

class StructureTests(unittest.TestCase):
    def candles(self):
        start = datetime(2025,1,1,tzinfo=timezone.utc)
        return [dict(time=(start+timedelta(hours=i)).isoformat(),open=100,close=101,high=103,low=98) for i in range(30)]

    def test_pivot_confirmation_and_invalidation(self):
        c=self.candles();c[10]['low']=95
        self.assertFalse(calculate(c[:12],'1h')['candidates'])
        z=calculate(c[:13],'1h')['candidates'][0]
        self.assertEqual(z['confirmedAt'],c[12]['time'])
        self.assertEqual(len(z['sourceCandles']),5)
        self.assertEqual(z['invalidation'],95)
        c[20].update(open=94,close=94,low=93,high=96)
        self.assertNotIn(z['id'],[x['id'] for x in calculate(c,'1h')['candidates']])

    def test_gaps_do_not_create_pivots(self):
        c=self.candles();c[10]['low']=95
        c[11]['time']=(datetime.fromisoformat(c[11]['time'])+timedelta(minutes=30)).isoformat()
        result=calculate(c,'1h')
        self.assertFalse(result['candidates'])
        self.assertEqual(result['gapCount'],2)

    def test_three_bar_gap(self):
        c=self.candles()[:3]
        c[1].update(open=100,close=110,high=111,low=99)
        c[2].update(open=110,close=111,high=113,low=108)
        z=calculate(c,'1h')['candidates'][0]
        self.assertEqual(z['type'],'fair_value_gap')
        self.assertEqual((z['low'],z['high']),(103,108))
        self.assertEqual(z['confirmedAt'],c[2]['time'])

if __name__=='__main__':unittest.main()

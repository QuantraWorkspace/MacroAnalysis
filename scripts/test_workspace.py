import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import workspace as ws

class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory();self.addCleanup(self.temporary.cleanup)
        root=Path(self.temporary.name)
        self.store=patch.object(ws,'STORE',root/'workspace.json');self.store.start();self.addCleanup(self.store.stop)
        self.snapshots=patch('app_accuracy.LEDGER',root/'snapshots.json');self.snapshots.start();self.addCleanup(self.snapshots.stop)
        self.snapshot_path=root/'snapshots.json'
        self.entry=dict(action='open',side='long',openedAt='2025-01-01T01:00:00+00:00',entry=2600,quantity=2,notes='Support test')

    def test_read_empty_and_preferences_persist(self):
        self.assertEqual(ws.read()['summary']['closed'],0)
        self.assertFalse(ws.STORE.exists())
        ws.write(dict(action='preferences',indicators=['cpi','cpi'],goldTimeframe='4h',releaseAlertMinutes=15),['cpi'])
        self.assertEqual(ws.read()['preferences']['indicators'],['cpi'])
        self.assertEqual(ws.read()['preferences']['goldTimeframe'],'4h')
        with self.assertRaises(ValueError):ws.write(dict(action='preferences',indicators=['unknown'],goldTimeframe='1h'),['cpi'])
        self.assertEqual(ws.read()['preferences']['goldTimeframe'],'4h')

    def test_long_and_short_net_results(self):
        for side,exit_price in [('long',2610),('short',2590)]:
            entry={**self.entry,'side':side}
            opened=ws.write(entry,[])['trades']
            trade=next(t for t in opened if t['status']=='open')
            ws.write(dict(action='close',tradeId=trade['id'],closedAt='2025-01-01T02:00:00+00:00',exit=exit_price,costs=3),[])
        result=ws.read()
        self.assertEqual(result['summary']['netPnl'],34)
        self.assertEqual(result['summary']['closed'],2)
        self.assertTrue(all(t['netPnl']==17 for t in result['trades']))

    def test_close_is_frozen_and_chronology_validated(self):
        trade=ws.write(self.entry,[])['trades'][0]
        close=dict(action='close',tradeId=trade['id'],closedAt='2024-01-01T00:00:00+00:00',exit=2500,costs=0)
        with self.assertRaises(ValueError):ws.write(close,[])
        close['closedAt']='2025-01-01T02:00:00+00:00';ws.write(close,[])
        close['exit']=4000
        with self.assertRaises(ValueError):ws.write(close,[])
        self.assertEqual(ws.read()['trades'][0]['exit'],2500)

    def test_snapshot_must_exist_and_precede_entry(self):
        self.snapshot_path.write_text(json.dumps({'technical':{'a'*24:dict(id='a'*24,timeframe='1h',bias='bullish',asOf='2025-01-01T00:00:00+00:00',analyzedAt='2025-01-01T00:30:00+00:00')}}))
        entry={**self.entry,'snapshotId':'a'*24}
        self.assertEqual(ws.write(entry,[])['trades'][0]['snapshot']['bias'],'bullish')
        entry['openedAt']='2025-01-01T00:00:00+00:00'
        with self.assertRaises(ValueError):ws.write(entry,[])
        entry['snapshotId']='missing'
        with self.assertRaises(ValueError):ws.write(entry,[])

    def test_bad_prices_and_timestamps_do_not_save_entries(self):
        for field,value in [('quantity',0),('entry',float('nan')),('entry',True),('openedAt','2025-01-01'),('openedAt','2999-01-01T00:00:00+00:00'),('notes','')]:
            entry={**self.entry,field:value}
            with self.assertRaises(ValueError):ws.write(entry,[])
        self.assertEqual(ws.read()['trades'],[])

if __name__=='__main__':unittest.main()

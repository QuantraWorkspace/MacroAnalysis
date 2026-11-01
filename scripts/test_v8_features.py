from datetime import datetime, timezone
import json
import tempfile
import unittest
from pathlib import Path

import alfred
import cross_asset
import feed_cache
import journal
import morning_brief
import news
import surprise_index


def rows(start, values):
    from datetime import date, timedelta
    d0 = date.fromisoformat(start)
    return [((d0 + timedelta(days=i)).isoformat(), v) for i, v in enumerate(values)]


class CrossAsset(unittest.TestCase):
    def test_changes_and_correlation(self):
        r = rows('2026-01-01', [100 + i for i in range(40)])
        ch = cross_asset.changes(r)
        self.assertAlmostEqual(ch['1d'], (139 / 138 - 1) * 100, places=2)
        self.assertAlmostEqual(ch['1w'], (139 / 132 - 1) * 100, places=2)
        self.assertEqual(cross_asset.changes(rows('2026-01-01', [1.0, 1.5]), diff=True)['1d'], 0.5)
        a = {f'd{i}': float(i % 7) for i in range(40)}
        self.assertEqual(cross_asset.correlation(a, a)[0], 1.0)
        self.assertEqual(cross_asset.correlation({'x': 1}, {'x': 1})[0], None)

    def test_build_marks_missing_and_monthly(self):
        gold = rows('2026-01-01', [2000 + (i % 5) for i in range(70)])
        out = cross_asset.build({'spx': rows('2026-01-01', [5000 + (i % 5) for i in range(70)]),
                                 'copper:fallback': [('2026-07-01', 100.0), ('2026-08-01', 110.0)]}, gold, {'wti': 'FRED DCOILWTICO: down'})
        by = {a['id']: a for a in out['assets']}
        self.assertEqual(by['spx']['goldCorr'], 1.0)
        self.assertFalse(by['wti']['available'])
        self.assertIn('DCOILWTICO', by['wti']['reason'])
        self.assertEqual(by['copper']['changes'], {'1d': None, '1w': None, '1m': 10.0})
        self.assertIsNone(by['copper']['goldCorr'])
        self.assertEqual(by['copper']['series'], 'PCOPPUSDM')   # Yahoo daily missing -> IMF monthly fallback


class Surprise(unittest.TestCase):
    def test_normalise_and_index(self):
        store = {}
        evs = [dict(id=f'e{i}', title='CPI m/m', currency='USD', impact='High', date=f'2026-10-{10 + i:02d}T12:30:00+00:00',
                    consensus='0.2%', previous='0.3%', actual=a) for i, a in enumerate(['0.3%', '0.1%', '0.2%', '0.4%', '0.5%'])]
        evs.append(dict(id='u', title='Unemployment Rate', currency='USD', impact='High', date='2026-10-20T12:30:00+00:00', consensus='4.0%', previous='4.1%', actual='3.9%'))
        evs.append(dict(id='skip', title='X', currency='USD', date='2026-10-21', consensus='', actual='1'))
        store, changed = surprise_index.record(evs, store)
        self.assertTrue(changed and 'skip' not in store)
        z = {r['id'] if 'id' in r else r['title'] + r['date']: r for r in surprise_index.normalised([dict(v, id=k) for k, v in store.items()])}
        self.assertEqual(z['e0']['z'], 1.0)              # (0.3-0.2)/|0.2-0.3|
        self.assertEqual(z['u']['z'], 1.0)               # lower unemployment = stronger, sign flipped
        out = surprise_index.build(store, now=datetime(2026, 10, 31, tzinfo=timezone.utc))
        self.assertEqual(out['currencies']['USD']['30d']['n'], 6)
        self.assertIsNotNone(out['currencies']['USD']['90d']['index'])


class News(unittest.TestCase):
    RSS = '''<rss><channel><item><title>Fed raises rates by 25bp</title><link>https://x/1</link><pubDate>Thu, 29 Oct 2026 18:00:00 GMT</pubDate></item>
    <item><title>Gold steadies as dollar slips</title><link>https://x/2</link><pubDate>Thu, 29 Oct 2026 10:00:00 GMT</pubDate></item>
    <item><title>Fed raises rates by 25bp</title><link>https://x/dup</link></item></channel></rss>'''

    def test_parse_tag_dedupe(self):
        feed = dict(id='fed', name='Federal Reserve', url='u', bank=True)
        items = news.parse_feed(self.RSS, feed)
        out = news.build([(feed, items)], {'ecb': 'blocked'})
        self.assertEqual(len(out['items']), 2)
        top = out['items'][0]
        self.assertEqual((top['impact'], top['assets'], top['published']), ('high', ['USD'], '2026-10-29T18:00:00+00:00'))
        self.assertIn('XAU', out['items'][1]['assets'])
        self.assertFalse(next(f for f in out['feeds'] if f['id'] == 'ecb')['ok'])

    def test_ai_notes_degrade(self):
        payload = dict(items=[dict(title='Fed raises rates', impact='high', assets=['USD'])])
        self.assertIn('GEMINI_API_KEY', news.add_ai_notes(dict(payload), generate=lambda p, n: None)['aiNote'])
        got = news.add_ai_notes(dict(payload), generate=lambda p, n: '1. USD up, gold down')
        self.assertEqual(got['items'][0]['aiImpact'], 'USD up, gold down')


class Brief(unittest.TestCase):
    def test_rules_and_daily_cache(self):
        facts = dict(context=dict(usdScore=16.6, usdStance='MODERATELY HAWKISH', regime='Q1', goldBias='WEAK BEARISH',
                                  pairs=[dict(pair='GBPJPY', score=32.6)]),
                     upcoming=[], surprises={'USD': dict(index=6.6, n=20)}, headlines=[])
        lines = morning_brief.rule_brief(facts)
        self.assertTrue(any('+16.6' in l for l in lines) and any('GBPJPY +32.6' in l for l in lines))
        with tempfile.TemporaryDirectory() as d:
            orig = morning_brief.gather
            morning_brief.gather = lambda c: facts
            try:
                b = morning_brief.build({}, today='2026-11-01', generate=lambda p, n: None, cache_dir=Path(d))
                self.assertEqual(b['mode'], 'rules')
                again = morning_brief.build({}, today='2026-11-01', generate=lambda p, n: 'should not be called', cache_dir=Path(d))
                self.assertEqual(again['mode'], 'rules')
            finally:
                morning_brief.gather = orig


class Journal(unittest.TestCase):
    def test_crud_pnl_stats(self):
        with tempfile.TemporaryDirectory() as d:
            db = str(Path(d) / 't.db')
            a = journal.add(dict(symbol='xau/usd', direction='long', lots=0.1, entry=2000, stop=1990, biasAtEntry={'bias': 'bullish'}), db)
            b = journal.add(dict(symbol='EURUSD', direction='short', lots=1, entry=1.1000), db)
            journal.close(a, 2010, db_path=db)
            journal.close(b, 1.1050, db_path=db)
            journal.update(b, dict(notes='stopped'), db)
            out = journal.list_trades(db)
            by = {t['id']: t for t in out['trades']}
            self.assertEqual(by[a]['pnl'], 100.0)          # 10 * 0.1 lot * 100 oz
            self.assertEqual(by[b]['pnl'], -500.0)         # -0.005 * 100k
            self.assertEqual(by[a]['biasAtEntry'], {'bias': 'bullish'})
            self.assertEqual((out['stats']['winRate'], out['stats']['netPnl']), (50.0, -400.0))
            with self.assertRaises(ValueError):
                journal.add(dict(symbol='EURUSD', direction='up', lots=1, entry=1), db)
            journal.delete(a, db)
            self.assertEqual(len(journal.list_trades(db)['trades']), 1)


class Alfred(unittest.TestCase):
    def test_no_key_notice_and_first_release(self):
        orig = alfred.env_value
        alfred.env_value = lambda name: ''
        try:
            self.assertIn('FRED_API_KEY', alfred.fetch_vintages('PAYEMS')['notice'])
        finally:
            alfred.env_value = orig
        obs = [dict(date='2026-08-01', realtime_start='2026-09-05', value='100'), dict(date='2026-08-01', realtime_start='2026-10-03', value='90'),
               dict(date='2026-09-01', realtime_start='2026-10-03', value='.')]
        self.assertEqual(alfred.first_release(obs), [dict(date='2026-08-01', realtime_start='2026-09-05', value=100.0)])


class CachedOrFetch(unittest.TestCase):
    def test_fresh_cache_then_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(feed_cache.cached_or_fetch('k', lambda: {'v': 1}, 1, cache_dir=d), {'v': 1})
            self.assertEqual(feed_cache.cached_or_fetch('k', lambda: {'v': 2}, 1, cache_dir=d), {'v': 1})
            def boom():
                raise ValueError('down')
            got = feed_cache.cached_or_fetch('k', boom, 1, force=True, cache_dir=d)
            self.assertTrue(got['offline'] and got['v'] == 1)
            self.assertEqual(feed_cache.cached_or_fetch('none', boom, 1, cache_dir=d), {'error': 'down'})


if __name__ == '__main__':
    unittest.main()


class FeedRunner(unittest.TestCase):
    def test_whitelist(self):
        import feed_runner
        cmd, t = feed_runner.argv_for('journal', ['add'])
        self.assertTrue(cmd[1].endswith('journal.py') and cmd[2] == 'add' and t == 20)
        self.assertTrue(feed_runner.argv_for('alfred', ['PAYEMS'])[0][-1] == 'PAYEMS')
        for name, args in (('nope', []), ('news', ['--rm']), ('journal', ['; rm']), ('_comment', [])):
            with self.assertRaises(ValueError):
                feed_runner.argv_for(name, args)


class Levels(unittest.TestCase):
    def test_mean_abs_move_and_fx(self):
        r = rows('2026-01-01', [1.0, 1.1, 1.0, 1.1, 1.0, 1.1, 1.0, 1.1, 1.0, 1.1, 1.0, 1.1, 1.0, 1.1, 1.0])
        self.assertAlmostEqual(cross_asset.mean_abs_move(r), 0.1, places=6)
        out = cross_asset.build({}, [], {'USDJPY': 'down'}, fx={'EURUSD': r})
        self.assertTrue(out['fx']['EURUSD']['available'])
        self.assertEqual(out['fx']['USDJPY']['reason'], 'down')

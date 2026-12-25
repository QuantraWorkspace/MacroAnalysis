from datetime import datetime, timezone
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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
        with tempfile.TemporaryDirectory() as tmp:
            cache_file = Path(tmp) / 'news_ai_cache.json'
            with patch.object(news, 'NEWS_AI_CACHE_FILE', cache_file):
                base_items = [dict(title='Fed raises rates', impact='high', assets=['USD'])]
                no_key = news.add_ai_notes(
                    {'items': [dict(i) for i in base_items]},
                    generate=lambda p, n: None,
                    backdrop={},
                    cache_path=cache_file,
                )
                self.assertIn('GEMINI_API_KEY', no_key['aiNote'])
                got = news.add_ai_notes(
                    {'items': [dict(i) for i in base_items]},
                    generate=lambda p, n: '1. USD up, gold down',
                    backdrop={},
                    cache_path=cache_file,
                )
                self.assertEqual(got['items'][0]['aiImpact'], 'USD up, gold down')

    def test_rss_summary_nested_html_and_asset_rules(self):
        rss = '''<rss><channel><item>
          <title>French inflation cools ahead of ECB meeting</title>
          <description><![CDATA[<p>German and <b>Eurozone</b> bond yields dipped &amp; EURUSD firmed.</p>]]></description>
          <link>https://example.com/eur</link>
          <pubDate>Thu, 29 Oct 2026 12:00:00 GMT</pubDate>
        </item></channel></rss>'''
        feed = dict(id='reuters', name='Reuters', url='u', bank=False)
        parsed = news.parse_feed(rss, feed)
        self.assertEqual(parsed[0]['summary'], 'German and Eurozone bond yields dipped & EURUSD firmed.')
        tagged_fr = news.tag(parsed[0])
        self.assertIn('EUR', tagged_fr['assets'])
        self.assertEqual(tagged_fr['impact'], 'high')
        self.assertIn('EUR', news.tag({'title': 'German industrial orders rise'})['assets'])
        self.assertIn('EUR', news.tag({'title': 'EURUSD breaks higher'})['assets'])
        self.assertIn('JPY', news.tag({'title': 'BoJ signals policy shift'})['assets'])

    def test_near_dedupe_xau_g10_priority_structured_tags_and_persistent_cache(self):
        f_reuters = dict(id='reuters', name='Reuters', url='u1', bank=False)
        f_bbg = dict(id='bbg', name='Bloomberg', url='u2', bank=False)
        items_r = [dict(title='Gold surges past record high after soft CPI - Reuters', summary='Bullion rallies as US real yields drop.',
                        link='https://x/1', published='2026-10-29T14:00:00+00:00', source='Reuters', feed='reuters')]
        items_b = [dict(title='Gold surges past record high after soft CPI | Bloomberg', summary='',
                        link='https://x/2', published='2026-10-29T14:01:00+00:00', source='Bloomberg', feed='bbg')]
        # Add 70 low-priority crypto/oil items across 7 feeds (10 per feed) so NEWS_MAX_ITEMS (60) slicing exercises _priority_key.
        noise_feeds = [
            (
                dict(id=f'f{fi}', name=f'Feed {fi}', url=f'u{fi}', bank=False),
                [
                    dict(title=f'Crypto desk topic{fi} item{i} venue{fi * 10 + i} update', summary='Digital asset flows.',
                         link=f'https://x/c{fi}_{i}',
                         published=f'2026-10-29T15:{(fi * 10 + i) % 60:02d}:00+00:00', source=f'Feed {fi}', feed=f'f{fi}')
                    for i in range(10)
                ],
            )
            for fi in range(7)
        ]

        with tempfile.TemporaryDirectory() as tmp:
            cache_file = Path(tmp) / 'news_ai_cache.json'
            built = news.build([(f_reuters, items_r), (f_bbg, items_b), *noise_feeds], {}, cache_path=cache_file)
            gold_items = [it for it in built['items'] if 'Gold surges' in it['title']]
            self.assertEqual(len(gold_items), 1)
            self.assertEqual(gold_items[0]['source'], 'Reuters')  # richer summary kept
            self.assertEqual(len(built['items']), news.NEWS_MAX_ITEMS)

            # Test macro backdrop loading (from feed_cache.load) + structured JSON schema notes + persistent cache
            def fake_load(name):
                if name == 'cross-asset':
                    return {'payload': {'gold': {'available': True, 'value': 2750.0, 'changes': {'1d': 1.2, '1w': 2.5}},
                                        'assets': [{'id': 'real10', 'available': True, 'value': 1.95},
                                                   {'id': 'dollar', 'available': True, 'changes': {'1d': -0.4}}]}}
                if name == 'fed':
                    return {'payload': {'policy': {'available': True, 'lower': 4.25, 'upper': 4.50}}}
                return None

            prompts_seen = []
            def fake_gen(prompt, max_tokens):
                prompts_seen.append(prompt)
                return json.dumps({
                    'notes': [{
                        'index': 1,
                        'affectedAssets': ['XAU', 'USD'],
                        'goldBias': 'Bullish',
                        'usdBias': 'Bearish',
                        'horizon': '1-5d',
                        'confidence': 'high',
                        'rationale': 'Softer CPI and falling real yields support gold.',
                    }],
                })

            payload = {'items': [
                {'title': 'Bitcoin minor move #1', 'summary': 'Quiet crypto session.', 'impact': 'low', 'assets': ['CRYPTO'],
                 'source': 'Bloomberg', 'published': '2026-10-29T15:01:00+00:00'},
                {'title': 'Gold surges past record high after soft CPI - Reuters', 'summary': 'Bullion rallies as real yields drop.',
                 'impact': 'high', 'assets': ['XAU', 'USD'], 'source': 'Reuters', 'published': '2026-10-29T14:00:00+00:00'},
            ]}
            with patch('feed_cache.load', side_effect=fake_load):
                out = news.add_ai_notes(payload, generate=fake_gen, cache_path=cache_file)

            self.assertEqual(len(prompts_seen), 1)
            self.assertIn('2750.0', prompts_seen[0])  # macroBackdrop passed
            self.assertIn('Bullion rallies as real yields drop.', prompts_seen[0])
            gold_out = next(it for it in out['items'] if 'Gold surges' in it['title'])
            self.assertEqual(gold_out['aiImpactTags']['goldBias'], 'Bullish')
            self.assertEqual(gold_out['aiImpactTags']['usdBias'], 'Bearish')
            self.assertEqual(gold_out['aiImpact'], 'Softer CPI and falling real yields support gold.')

            # Second run with same headline (different trailing source suffix) hits persistent cache with 0 LLM calls.
            payload2 = {'items': [
                {'title': 'Gold surges past record high after soft CPI | Bloomberg', 'summary': 'Bullion rallies.',
                 'impact': 'high', 'assets': ['XAU', 'USD'], 'source': 'Bloomberg', 'published': '2026-10-29T14:01:00+00:00'},
            ]}
            out2 = news.add_ai_notes(payload2, generate=lambda p, n: self.fail('cache should prevent LLM call'),
                                     backdrop={}, cache_path=cache_file)
            self.assertEqual(out2['items'][0]['aiImpactTags']['goldBias'], 'Bullish')

            # Refresh hydration (build / hydrate_cached_ai_notes without --ai) restores cached AI notes with 0 LLM calls.
            built_refresh = news.build([(f_bbg, items_b)], {}, cache_path=cache_file)
            self.assertEqual(built_refresh['items'][0]['aiImpactTags']['goldBias'], 'Bullish')

            # force=True bypasses persistent AI cache and triggers a fresh LLM pass.
            forced_calls = []

            def fake_force_gen(prompt, max_tokens):
                forced_calls.append(prompt)
                return json.dumps({'notes': [{
                    'index': 1, 'affectedAssets': ['XAU', 'USD'], 'goldBias': 'Neutral', 'usdBias': 'Neutral',
                    'horizon': '1-5d', 'confidence': 'medium', 'rationale': 'Fresh forced re-evaluation.',
                }]})

            out3 = news.add_ai_notes(payload2, generate=fake_force_gen, backdrop={}, cache_path=cache_file, force=True)
            self.assertEqual(len(forced_calls), 1)
            self.assertEqual(out3['items'][0]['aiImpact'], 'Fresh forced re-evaluation.')

    def test_analyze_article_deep_fetch_and_paywall_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            cache_file = Path(td) / 'news_ai_cache.json'
            seen_prompts = []

            def fake_gen(prompt, max_tokens):
                seen_prompts.append(prompt)
                return json.dumps({
                    'affectedAssets': ['XAU', 'USD'],
                    'goldBias': 'Bullish',
                    'usdBias': 'Bearish',
                    'horizon': '1-5d',
                    'confidence': 'high',
                    'rationale': 'Softer core inflation pulls real yields lower and lifts gold.',
                    'marketTransmission': 'Lower 10Y real TIPS yields reduce the opportunity cost of holding bullion.',
                    'keyTakeaways': ['Core CPI eased 0.2% m/m', '10Y yields dropped 8 bps'],
                    'watchNext': 'Watch next week PCE print for confirmation.',
                })

            article_html = (
                '<html><body><main><h1>US Core CPI Cools in November</h1>'
                '<p>Core consumer prices rose 0.2 percent in November as shelter inflation eased, sending 10-year Treasury yields down 8 basis points and lifting spot gold by 1.3 percent.</p>'
                '</main></body></html>'
            )
            res = news.analyze_article(
                {
                    'title': 'US Core CPI cools in November',
                    'link': 'https://www.cnbc.com/2026/12/10/cpi-report.html',
                    'summary': 'Core inflation eased.',
                    'source': 'CNBC',
                    'published': '2026-12-10T13:35:00+00:00',
                    'assets': ['USD', 'XAU'],
                },
                generate=fake_gen,
                backdrop={'goldPrice': 2760.0, 'realYield10y': 2.1},
                cache_path=cache_file,
                fetch_html=lambda _url: article_html,
            )
            self.assertTrue(res['article']['usedFullText'])
            self.assertIn('sending 10-year Treasury yields down 8 basis points', seen_prompts[0])
            self.assertEqual(res['analysis']['goldBias'], 'Bullish')
            self.assertEqual(res['analysis']['usdBias'], 'Bearish')
            self.assertEqual(len(res['analysis']['keyTakeaways']), 2)
            # Cache updated so subsequent News feed hydration inherits the deep analysis.
            hydrated = news.hydrate_cached_ai_notes({'items': [{'title': 'US Core CPI cools in November'}]}, cache_path=cache_file)
            self.assertEqual(hydrated['items'][0]['aiImpactTags']['goldBias'], 'Bullish')

            # Paywall / fetch error falls back gracefully to RSS summary.
            res_fb = news.analyze_article(
                {
                    'title': 'Paywalled WSJ Macro Story',
                    'link': 'https://www.wsj.com/articles/paywalled',
                    'summary': 'Fed officials debated slower pace of tightening.',
                    'source': 'WSJ',
                    'assets': ['USD'],
                },
                generate=fake_gen,
                backdrop={},
                cache_path=cache_file,
                fetch_html=lambda _url: (_ for _ in ()).throw(OSError('HTTP 403')),
            )
            self.assertFalse(res_fb['article']['usedFullText'])
            self.assertEqual(res_fb['analysis']['goldBias'], 'Bullish')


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
        orig = alfred.has_fred_key
        alfred.has_fred_key = lambda: False
        try:
            self.assertIn('FRED_API_KEY', alfred.fetch_vintages('PAYEMS')['notice'])
        finally:
            alfred.has_fred_key = orig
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

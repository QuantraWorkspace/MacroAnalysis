"""Offline unit tests for the local primary-source economic event crawler."""
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import event_crawler as crawler


class EventCrawlerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.cache = Path(self.temp.name)
        p = patch.object(crawler, 'CACHE', self.cache)
        p.start()
        self.addCleanup(p.stop)
        self.now = datetime(2026, 12, 9, 14, 0, tzinfo=timezone.utc)

    def test_plan_sources_covers_major_usd_macro_families_without_bls(self):
        cases = [
            ('CPI m/m', 'cpi', 'cleveland_nowcast', False),
            ('Core PCE Price Index m/m', 'pce', 'cleveland_nowcast', False),
            ('Advance GDP q/q', 'gdp', 'gdpnow', False),
            ('Retail Sales m/m', 'retail', 'census_retail', False),
            ('ISM Manufacturing PMI', 'manufacturing', 'dallas_mfg', False),
            ('ISM Services PMI', 'services', 'dallas_svc', False),
            ('Durable Goods Orders m/m', 'factory_orders', 'census_durable', False),
            ('Housing Starts', 'housing', 'census_housing', False),
            ('Trade Balance', 'trade', 'census_trade', False),
            ('Prelim UoM Consumer Sentiment', 'sentiment', 'umich_sca', False),
            ('Crude Oil Inventories', 'crude_oil', 'eia_petroleum', False),
            ('Natural Gas Storage', 'nat_gas', 'eia_natgas', False),
            ('Federal Funds Rate', 'fed', None, True),
            ('Non-Farm Employment Change', 'payrolls', 'dallas_svc', False),
        ]
        for title, exp_kind, exp_page, exp_fed in cases:
            plan = crawler.plan_sources({'title': title}, is_past=False)
            self.assertEqual(plan['kind'], exp_kind, title)
            self.assertEqual(plan['useFedDocs'], exp_fed, title)
            if exp_page:
                self.assertIn(exp_page, plan['pages'], title)
            # Never target bls.gov or dol.gov (HTTP 403)
            for pk in plan['pages']:
                self.assertNotIn('bls.gov', crawler.OFFICIAL_PAGES[pk]['url'])
                self.assertNotIn('dol.gov', crawler.OFFICIAL_PAGES[pk]['url'])
        self.assertTrue(crawler.plan_sources({'title': 'Federal Funds Rate'}, is_past=False)['useRatesApi'])
        self.assertTrue(crawler.plan_sources({'title': 'CPI m/m'}, is_past=False)['useTreasuryYields'])

    def test_extract_html_text_strips_chrome_scripts_and_boilerplate(self):
        html = '''
        <html>
          <head><style>.a{color:red}</style><script>var secret = 999;</script></head>
          <body>
            <header><nav>Skip to main content Home Menu Search</nav></header>
            <main>
              <h1>Inflation Nowcasting</h1>
              <p>An official website of the United States government</p>
              <p>Cleveland Fed estimates December headline CPI at 0.24% month-over-month and Core CPI at 0.27%.</p>
              <p>Cleveland Fed estimates December headline CPI at 0.24% month-over-month and Core CPI at 0.27%.</p>
              <p>Retail gasoline prices fell 3.1% over the first two weeks of December.</p>
            </main>
            <footer>Copyright 2026 All rights reserved Privacy Policy</footer>
          </body>
        </html>
        '''
        text = crawler.extract_html_text(html, max_chars=500)
        self.assertIn('Cleveland Fed estimates December headline CPI at 0.24%', text)
        self.assertIn('Retail gasoline prices fell 3.1%', text)
        self.assertEqual(text.count('Cleveland Fed estimates December headline CPI'), 1)
        self.assertNotIn('secret', text)
        self.assertNotIn('Skip to main content', text)
        self.assertNotIn('Copyright 2026', text)

    def test_pre_release_scrubber_blocks_consensus_leaks_but_keeps_macro_shocks(self):
        leaks = [
            'US CPI expected to rise 0.3% in December, Reuters poll shows',
            'Wall Street expects payrolls to slow to 150K ahead of Friday jobs report',
            'Economists surveyed by Bloomberg forecast Core PCE at 2.8%',
            'CPI preview: what to expect from inflation data tomorrow',
            'Retail sales beat estimates as holiday demand surged',
            'Fed survey: After a December hike, inflation worries point to another one by spring',
            'CME FedWatch shows 88% chance of a 25bp rate cut next week',
            'Traders have largely priced in a Fed pause at the December meeting',
            'Markets brace for whisper number of 210K ahead of jobs release',
            'The Fed is expected to raise rates by 25 basis points to 4%-4.25%',
        ]
        safe = [
            'US regular gasoline prices fell 4.2% in November amid higher refinery runs',
            'East Coast port strike disrupts container shipments across six US terminals',
            'Cleveland Fed inflation nowcast stands at 0.24% for headline CPI',
            'US housing rents rose 0.2% in October according to new lease index',
        ]
        for line in leaks:
            self.assertTrue(crawler.contains_consensus_leak(line), f'Should flag leak: {line}')
        for line in safe:
            self.assertFalse(crawler.contains_consensus_leak(line), f'False positive on safe line: {line}')

        mixed = (
            'Cleveland Fed estimates CPI MoM at 0.24%. '
            'Economists expect CPI to rise 0.3% according to a Reuters poll. '
            'Gasoline prices fell 3.1% this month.'
        )
        cleaned, removed = crawler.scrub_consensus_text(mixed)
        self.assertEqual(removed, 1)
        self.assertIn('0.24%', cleaned)
        self.assertIn('Gasoline prices fell 3.1%', cleaned)
        self.assertNotIn('Reuters poll', cleaned)

    def test_crawl_for_event_blinds_pre_release_and_keeps_post_release_reaction(self):
        cleveland_html = (
            '<html><body><main>'
            '<p>Cleveland Fed Inflation Nowcasting estimates December CPI at 0.24% m/m and Core CPI at 0.27% m/m.</p>'
            '<p>Wall Street expects headline CPI to come in at 0.3%.</p>'
            '</main></body></html>'
        )
        bea_rss = '''<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>
            <item><title>Personal Income and Outlays, November 2026</title>
            <link>https://www.bea.gov/news/2026/personal-income-and-outlays-november-2026</link>
            <pubDate>Wed, 09 Dec 2026 13:30:00 GMT</pubDate>
            <description>PCE price index increased 0.2 percent in November while personal spending rose 0.4 percent.</description></item>
        </channel></rss>'''
        news_rss = '''<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>
            <item><title>US CPI expected to rise 0.3% in December, Reuters poll shows - Reuters</title>
            <link>https://news.google.com/rss/articles/leak1</link>
            <pubDate>Wed, 09 Dec 2026 12:00:00 GMT</pubDate></item>
            <item><title>US gasoline prices drop to 3-year low as Gulf Coast refineries expand output - Reuters</title>
            <link>https://news.google.com/rss/articles/safe1</link>
            <pubDate>Wed, 09 Dec 2026 11:00:00 GMT</pubDate></item>
            <item><title>Gold drops 1.1% and 10-year Treasury yields jump after CPI beats estimates - CNBC</title>
            <link>https://news.google.com/rss/articles/post1</link>
            <pubDate>Wed, 09 Dec 2026 13:45:00 GMT</pubDate></item>
            <item><title>Random untrusted blog hot take - RandomBlog</title>
            <link>https://news.google.com/rss/articles/untrusted1</link>
            <pubDate>Wed, 09 Dec 2026 12:30:00 GMT</pubDate></item>
            <item><title>Stale 2024 Powell inflation headline - MarketWatch</title>
            <link>https://news.google.com/rss/articles/stale2024</link>
            <pubDate>Wed, 31 Jul 2024 18:00:00 GMT</pubDate></item>
        </channel></rss>'''

        def fake_get(url, browser=False):
            if 'news.google.com' in url:
                return news_rss
            if 'clevelandfed.org' in url:
                return cleveland_html
            if 'eia.gov/petroleum/gasdiesel' in url:
                return '<html><body><main><p>Gasoline Release Date: December 8, 2026 Next Release Date: December 15, 2026</p><p>U.S. regular gasoline fell 4.1 cents to $3.464 per gallon.</p></main></body></html>'
            if 'home.treasury.gov' in url and 'real_yield' in url:
                return 'Date,"5 YR","10 YR","30 YR"\n12/09/2026,2.64,2.80,3.18\n12/08/2026,2.72,2.88,3.24\n'
            if 'home.treasury.gov' in url:
                return 'Date,"3 Mo","2 Yr","10 Yr","30 Yr"\n12/09/2026,4.35,4.18,4.52,4.70\n12/08/2026,4.36,4.22,4.55,4.72\n'
            if 'markets.newyorkfed.org' in url and 'effr' in url:
                return '{"refRates":[{"effectiveDate":"2026-12-09","type":"EFFR","percentRate":3.89,"targetRateFrom":3.75,"targetRateTo":4.00,"volumeInBillions":104}]}'
            if 'markets.newyorkfed.org' in url and 'sofr' in url:
                return '{"refRates":[{"effectiveDate":"2026-12-09","type":"SOFR","percentRate":3.91,"volumeInBillions":2140}]}'
            if 'www.bea.gov/news/2026/personal-income' in url:
                return '<html><body><main><p>FOR IMMEDIATE RELEASE: December 9, 2026</p><p>Personal consumption expenditures increased $92.4 billion (0.4 percent) while core PCE rose 0.2 percent led by housing and services.</p></main></body></html>'
            if 'apps.bea.gov' in url:
                return bea_rss
            if 'stlouisfed.org' in url:
                raise OSError('simulated single-source failure')
            if 'cnbc.com' in url or 'dowjones.io' in url:
                return '<?xml version="1.0"?><rss version="2.0"><channel></channel></rss>'
            raise AssertionError(f'Unexpected URL: {url}')

        li = {
            'used': ['CPIAUCSL'],
            'officialNowcasts': {
                'clevelandFed': {
                    'available': True,
                    'url': 'https://www.clevelandfed.org/indicators-and-data/inflation-nowcasting',
                    'monthOverMonth': {'2026-12': {'cpi': 0.09, 'coreCpi': 0.24, 'pce': 0.18, 'corePce': 0.28}},
                    'yearOverYear': {'2026-12': {'cpi': 3.53, 'coreCpi': 2.91}},
                    'fetchedAt': '2026-12-09T13:00:00+00:00',
                },
            },
            'series': [{
                'id': 'CPIAUCSL', 'label': 'CPI All Items', 'available': True,
                'change': '% change from prior',
                'yoyDiff': 0.25,
                'readings': [['2026-10-01', 315.2, 0.21], ['2026-11-01', 315.9, 0.22]],
            }],
        }
        # Pre-release crawl: blind=True scrubs leaks and isolates the stlouisfed failure.
        pre = crawler.crawl_for_event({'title': 'CPI m/m'}, leading_indicators=li, is_past=False, now=self.now, get=fake_get)
        self.assertTrue(pre['blind'])
        self.assertEqual(len(pre['errors']), 1)
        self.assertGreaterEqual(pre['filteredOutCount'], 3)  # 1 sentence + 2 leaking headlines
        joined_pre = ' '.join(d['title'] + ' ' + d['excerpt'] for d in pre['docs'])
        self.assertIn('0.24%', joined_pre)
        self.assertIn('CPI MoM 0.09%', joined_pre)
        self.assertIn('prior chg +0.22%', joined_pre)
        self.assertIn('gasoline prices drop', joined_pre)
        self.assertIn('Personal Income and Outlays', joined_pre)
        self.assertIn('CPIAUCSL', joined_pre)
        self.assertNotIn('Reuters poll', joined_pre)
        self.assertNotIn('Wall Street expects', joined_pre)
        self.assertNotIn('beats estimates', joined_pre)
        self.assertNotIn('RandomBlog', joined_pre)
        self.assertNotIn('Stale 2024 Powell', joined_pre)
        self.assertTrue(all(d['evidence'] == 'crawled source' for d in pre['docs']))

        # Post-release crawl: blind=False keeps reaction & beat/miss news and deep-fetches BEA release body!
        post = crawler.crawl_for_event({'title': 'CPI m/m'}, is_past=True, now=self.now, get=fake_get)
        self.assertFalse(post['blind'])
        joined_post = ' '.join(d['title'] + ' ' + d['excerpt'] for d in post['docs'])
        self.assertIn('Gold drops 1.1%', joined_post)
        self.assertIn('10Y Real 2.80%', joined_post)
        self.assertIn('EFFR 3.89%', joined_post)
        self.assertIn('$92.4 billion', joined_post)

    def test_crawl_for_bundle_deduplicates_shared_official_urls_and_caches_to_disk(self):
        calls = []

        def fake_http_get(url, timeout=15, browser=False, **kwargs):
            calls.append(url)
            if 'clevelandfed.org' in url:
                return '<html><body><p>Cleveland Fed headline CPI nowcast is 0.25% m/m and Core CPI is 0.28% m/m.</p></body></html>'
            return '<?xml version="1.0"?><rss version="2.0"><channel></channel></rss>'

        bundle = [
            {'id': 'a' * 24, 'title': 'CPI m/m'},
            {'id': 'b' * 24, 'title': 'CPI y/y'},
            {'id': 'c' * 24, 'title': 'Core CPI m/m'},
            {'id': 'd' * 24, 'title': 'Core CPI y/y'},
        ]
        with patch.object(crawler, 'http_get', side_effect=fake_http_get):
            res1 = crawler.crawl_for_bundle(bundle, is_past=False, now=self.now)
            first_count = len(calls)
            # Only 1 fetch of clevelandfed across all 4 CPI events!
            self.assertEqual(sum(1 for u in calls if 'clevelandfed.org' in u), 1)
            self.assertTrue(any('clevelandfed.org' in d['url'] for d in res1['docs']))

            # Second crawl within TTL serves completely from disk cache without hitting http_get.
            res2 = crawler.crawl_for_bundle(bundle, is_past=False, now=self.now)
            self.assertEqual(len(calls), first_count)
            self.assertEqual(len(res2['docs']), len(res1['docs']))

    def test_extract_published_date_ignores_future_next_release_and_reads_real_date(self):
        html = '<meta property="article:published_time" content="2026-12-01T14:30:00Z"><p>Next Release Date: December 18, 2026</p>'
        self.assertEqual(crawler.extract_published_date(html, '', now=self.now), '2026-12-01')
        text = 'Gasoline Release Date: December 8, 2026 Next Release Date: December 15, 2026'
        self.assertEqual(crawler.extract_published_date('', text, now=self.now), '2026-12-08')
        future_only = 'Next Release Date: December 15, 2026. Upcoming schedule: February 18, 2027.'
        self.assertEqual(crawler.extract_published_date('', future_only, now=self.now), '')

    def test_extract_html_text_prioritizes_numeric_release_over_long_intro(self):
        intro = '<p>' + ('About this regional survey methodology and background overview. ' * 25) + '</p>'
        data = '<p>Texas service sector revenue index rose 4.2 points to 11.8 in November 2026 while employment increased 2.1%.</p>'
        html = f'<html><body><aside>Sidebar menu link 2026</aside><main><h1>Survey Release</h1>{intro}{data}</main></body></html>'
        out = crawler.extract_html_text(html, max_chars=400)
        self.assertIn('rose 4.2 points to 11.8', out)
        self.assertNotIn('Sidebar menu', out)

    def test_dallas_fed_follows_latest_release_link_and_gnews_429_triggers_backoff(self):
        from urllib.error import HTTPError
        seen = []

        def fake_get(url, browser=False):
            seen.append(url)
            if 'news.google.com' in url:
                raise HTTPError(url, 429, 'Too Many Requests', {}, None)
            if url.endswith('/tssos'):
                return (
                    '<html><body>'
                    '<a href="/research/surveys/tssos/2026/2610">Oct</a>'
                    '<a href="/research/surveys/tssos/2026/2611">Nov</a>'
                    '<a href="/research/surveys/tssos/2026/2612">Dec</a>'
                    '<a href="/research/surveys/tssos/2027/2711">Future2027</a>'
                    '</body></html>'
                )
            if url.endswith('/tssos/2026/2612'):
                raise HTTPError(url, 404, 'Not Found', {}, None)
            if url.endswith('/tssos/2026/2611'):
                return '<html><body><main><h1>Texas Service Sector Outlook Survey</h1><p>December 1, 2026</p><p>Service sector revenue index rose 3.4 points to 9.6 in November.</p></main></body></html>'
            if 'cnbc.com' in url or 'dowjones.io' in url or 'stlouisfed.org' in url:
                return '<?xml version="1.0"?><rss version="2.0"><channel></channel></rss>'
            return '<html><body><main><p>Survey data updated December 1, 2026 with activity index at 4.5 points.</p></main></body></html>'

        res1 = crawler.crawl_for_event({'title': 'ISM Services PMI'}, is_past=False, now=self.now, get=fake_get)
        self.assertTrue(any('/tssos/2026/2611' in d['url'] for d in res1['docs']))
        dallas_doc = next(d for d in res1['docs'] if '/tssos/2026/2611' in d['url'])
        self.assertEqual(dallas_doc['published'], '2026-12-01')
        self.assertIn('rose 3.4 points to 9.6', dallas_doc['excerpt'])
        self.assertTrue(crawler._in_gnews_backoff(self.now))

        # Second call while in 429 cooldown must skip news.google.com completely.
        seen.clear()
        crawler.crawl_for_event({'title': 'ISM Services PMI'}, is_past=False, now=self.now, get=fake_get)
        self.assertFalse(any('news.google.com' in u for u in seen))


if __name__ == '__main__':
    unittest.main()

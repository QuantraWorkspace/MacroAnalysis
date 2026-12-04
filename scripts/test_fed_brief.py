"""Fed brief: page extraction, link picking, the statement diff and the quote check, on fixtures (no network)."""
from datetime import datetime, timezone
import json
import unittest

import fed_brief as fb

NOW = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)

STATEMENT = '''<html><nav>Menu</nav><div id="content"><div id="article">
  <p class="article__time">October 28, 2026</p><h3 class="title">Federal Reserve issues FOMC statement</h3>
  <p>For release at 2:00 p.m. EDT</p><div>Share</div>
  <p>The Federal Open Market Committee approved the following statement for release by a 10 &ndash; 2 vote:</p>
  <p>The Committee decided to maintain the target range at 3-3/4 to 4 percent.</p>
  <p>Inflation remains   elevated.</p><script>var x = "hidden";</script>
  <p>Voting against the action were A and B, who preferred to raise the target range.</p>
  <p>For media inquiries, please email media@example.org.</p><p>Implementation Note issued October 28, 2026</p>
</div><div id="lastUpdate">Last Update: October 28, 2026</div><footer>Footer</footer></div></html>'''

OLDER = STATEMENT.replace('10 &ndash; 2', '12 &ndash; 0').replace('maintain the target range at 3-3/4 to 4', 'raise the target range by 1/4 percentage point to 3-3/4 to 4') \
    .replace('<p>Voting against the action were A and B, who preferred to raise the target range.</p>', '')


def doc(ident, kind, text):
    return {'id': ident, 'kind': kind, 'title': ident, 'date': '2026-10-28', 'url': f'https://example.org/{ident}', 'publisher': 'x', 'text': text}


class ExtractionTests(unittest.TestCase):
    def test_article_text_drops_navigation_scripts_and_boilerplate(self):
        paras = fb.paragraphs(STATEMENT)
        self.assertEqual(paras[0], 'October 28, 2026')
        self.assertIn('Inflation remains elevated.', paras)
        self.assertFalse(any(p in paras for p in ['Menu', 'Share', 'Footer']))
        self.assertFalse(any('hidden' in p or 'media inquiries' in p or 'Implementation Note' in p for p in paras))

    def test_statement_parts_split_vote_from_policy_text(self):
        vote, body = fb.statement_parts(fb.paragraphs(STATEMENT))
        self.assertIn('10 – 2 vote', vote)
        self.assertEqual(body[0], 'The Committee decided to maintain the target range at 3-3/4 to 4 percent.')
        self.assertTrue(body[-1].startswith('Voting against'))

    def test_word_diff_shows_what_the_newer_statement_changed(self):
        _, old = fb.statement_parts(fb.paragraphs(OLDER))
        _, new = fb.statement_parts(fb.paragraphs(STATEMENT))
        segments = fb.word_diff(' '.join(old), ' '.join(new))
        self.assertIn(['del', 'raise'], segments)
        self.assertIn(['add', 'maintain'], segments)
        self.assertEqual(' '.join(t for op, t in segments if op != 'del'), ' '.join(new))
        self.assertEqual(' '.join(t for op, t in segments if op != 'add'), ' '.join(old))

    def test_fomc_links_take_the_latest_published_documents(self):
        html = ''.join(f'<a href="/newsevents/pressreleases/monetary{d}a.htm">s</a>' for d in ['20260729', '20260916', '20261028', '20261209']) \
            + '<a href="/newsevents/pressreleases/monetary20261028a1.htm">note</a>' \
            + ''.join(f'<a href="/monetarypolicy/fomcminutes{d}.htm">m</a>' for d in ['20260916', '20261028'])
        links = fb.fomc_links(html, '2026-12-04')
        self.assertEqual([d for d, _ in links['statements']], ['2026-09-16', '2026-10-28'])
        self.assertEqual(links['statements'][1][1], 'https://www.federalreserve.gov/newsevents/pressreleases/monetary20261028a.htm')
        self.assertEqual(links['minutes'][0], '2026-10-28')
        self.assertEqual(fb.beige_link('<a href="/monetarypolicy/beigebook202610-summary.htm"><a href="/monetarypolicy/beigebook202611-summary.htm">')[0], '2026-11')

    def test_headlines_keep_trusted_publishers_and_fed_topics(self):
        items = [{'title': 'Fed to raise interest rates this month - Reuters', 'link': 'a', 'published': '2026-12-02T10:00:00+00:00'},
                 {'title': 'Fed to raise interest rates this month - Reuters', 'link': 'b', 'published': '2026-12-01T10:00:00+00:00'},
                 {'title': 'Lucy Powell education proposals - Financial Times', 'link': 'c', 'published': '2026-12-03T10:00:00+00:00'},
                 {'title': 'Fed will cut, says blogger - Some Blog', 'link': 'd', 'published': '2026-12-03T10:00:00+00:00'},
                 {'title': 'Dollar rises on Fed rate hike bets - CNBC', 'link': 'e', 'published': '2026-12-03T10:00:00+00:00'}]
        picked = fb.pick_headlines(items)
        self.assertEqual([(h['title'], h['publisher']) for h in picked],
                         [('Dollar rises on Fed rate hike bets', 'CNBC'), ('Fed to raise interest rates this month', 'Reuters')])

    def test_speeches_prefer_recent_policy_talks(self):
        items = [{'title': 'Barr, Bank Supervision Update', 'link': 'https://www.federalreserve.gov/a', 'published': '2026-12-01T00:00:00+00:00'},
                 {'title': 'Jefferson, Monetary Policy amid Shocks', 'link': 'https://www.federalreserve.gov/b', 'published': '2026-11-20T00:00:00+00:00'},
                 {'title': 'Cook, The Economic Outlook', 'link': 'https://www.federalreserve.gov/c', 'published': '2026-09-01T00:00:00+00:00'},
                 {'title': 'Waller, Outlook', 'link': 'https://evil.example/d', 'published': '2026-12-02T00:00:00+00:00'}]
        self.assertEqual([s['link'][-1] for s in fb.pick_speeches(items, NOW)], ['b', 'a'])   # too old and off-site dropped


class QuoteCheckTests(unittest.TestCase):
    TEXT = 'Almost all participants judged that further action would likely be appropriate, to ensure a timely return of inflation to the 2 percent objective.'

    def test_quotes_must_appear_word_for_word(self):
        t = fb.normalise(self.TEXT)
        self.assertTrue(fb.quote_found('almost all participants judged that further action would likely be appropriate', t))
        self.assertTrue(fb.quote_found('“Almost all participants judged that” … “to the 2 percent objective.”', t))
        self.assertFalse(fb.quote_found('a timely return of inflation to the 2.5 percent objective', t))   # a changed number fails
        self.assertFalse(fb.quote_found('2 percent objective', t))                                          # too short to prove anything
        self.assertFalse(fb.quote_found('', t))

    def test_verify_marks_each_item_and_shows_the_real_passage(self):
        docs = [doc('M', 'minutes', self.TEXT), doc('N1', 'headline', 'Dollar rises on Fed rate hike bets')]
        data = {'headline': 'Hold, leaning to hike.',
                'stance': {'lean': 'hawkish', 'text': 'Most want to hike.', 'docId': 'M',
                           'quote': 'to ensure a timely return of inflation to the 2.5 percent objective'},
                'points': [{'topic': 'Policy decision', 'text': 'Hike likely.', 'docId': '[M]', 'quote': 'almost all participants judged that further action would likely be appropriate'},
                           {'topic': 'Market expectations', 'text': 'Reuters reports...', 'docId': 'N9', 'quote': 'Dollar rises on Fed rate hike bets'}],
                'watch': [{'text': 'Jobs data', 'docId': 'N1', 'quote': 'Dollar rises on Fed rate hike bets'}]}
        b = fb.verify(data, docs, NOW, 'gemini-test', 'abc')
        self.assertFalse(b['stance']['verified'])
        self.assertEqual(b['stance']['sourceSays'], self.TEXT)
        self.assertEqual((b['points'][0]['verified'], b['points'][0]['docId']), (True, 'M'))
        self.assertEqual((b['points'][1]['verified'], b['points'][1]['docId']), (False, None))   # no such document
        self.assertEqual((b['verified'], b['total']), (2, 4))


class WriteTests(unittest.TestCase):
    def crawled(self):
        docs = [doc('S1', 'statement', 'The Committee decided to maintain the target range at 3-3/4 to 4 percent.'), doc('N1', 'headline', 'Fed seen hiking')]
        return {'crawledAt': NOW.isoformat(), 'docs': docs, 'fingerprint': fb.fingerprint(docs), 'statementDiff': None, 'errors': []}

    def test_write_is_closed_book_json_and_verified(self):
        seen = {}

        def fake(prompt, contents, settings, timeout, search=True, generation=None):
            seen.update(search=search, schema=generation.get('responseSchema'), corpus=contents[0]['parts'][0]['text'])
            reply = {'headline': 'Holding.', 'stance': {'lean': 'balanced', 'text': 'On hold.', 'docId': 'S1', 'quote': 'The Committee decided to maintain the target range'},
                     'points': [], 'watch': []}
            return {'candidates': [{'finishReason': 'STOP', 'content': {'parts': [{'text': json.dumps(reply)}]}}]}, 'gemini-test', False, None

        brief = fb.write(self.crawled(), NOW, {'key': 'k'}, fake)
        self.assertFalse(seen['search'])
        self.assertEqual(seen['schema'], fb.SCHEMA)
        self.assertIn('[S1] statement', seen['corpus'])
        self.assertTrue(brief['stance']['verified'])
        self.assertEqual(brief['fingerprint'], self.crawled()['fingerprint'])

    def test_write_needs_a_key_and_a_finished_json_reply(self):
        with self.assertRaisesRegex(ValueError, 'Gemini API key'):
            fb.write(self.crawled(), NOW, {'key': ''}, None)
        cut = lambda *a, **k: ({'candidates': [{'finishReason': 'MAX_TOKENS', 'content': {'parts': [{'text': '{'}]}}]}, 'm', False, None)
        with self.assertRaisesRegex(ValueError, 'did not finish'):
            fb.write(self.crawled(), NOW, {'key': 'k'}, cut)
        prose = lambda *a, **k: ({'candidates': [{'finishReason': 'STOP', 'content': {'parts': [{'text': 'not json'}]}}]}, 'm', False, None)
        with self.assertRaisesRegex(ValueError, 'readable'):
            fb.write(self.crawled(), NOW, {'key': 'k'}, prose)

    def test_brief_goes_stale_when_documents_change_or_after_a_day(self):
        crawled = self.crawled()
        brief = {'fingerprint': crawled['fingerprint'], 'generatedAt': NOW.isoformat()}
        self.assertFalse(fb.stale(brief, crawled, NOW))
        self.assertTrue(fb.stale(brief, crawled, NOW + fb.BRIEF_MAX_AGE * 2))
        self.assertTrue(fb.stale({**brief, 'fingerprint': 'other'}, crawled, NOW))
        self.assertTrue(fb.stale(None, crawled, NOW))
        headlines_only = {**crawled, 'docs': crawled['docs'][:1] + [doc('N1', 'headline', 'A different headline today')]}
        self.assertEqual(fb.fingerprint(headlines_only['docs']), crawled['fingerprint'])   # new headlines alone do not

    def test_view_sends_no_document_text(self):
        out = fb.view(self.crawled(), None, True, NOW)
        self.assertNotIn('text', out['docs'][0])
        self.assertEqual(out['docs'][0]['chars'], len(self.crawled()['docs'][0]['text']))
        self.assertTrue(out['briefStale'])


if __name__ == '__main__':
    unittest.main()

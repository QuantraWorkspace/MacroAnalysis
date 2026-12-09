"""Fed brief: crawl the Federal Reserve's own documents and trusted Fed headlines, then have Gemini summarise them.

The crawl reads primary sources from federalreserve.gov: the latest two FOMC statements (and a word diff between
them), the latest minutes, the latest Beige Book summary and recent policy speeches. Fed headlines come from
Reuters, AP, CNBC, Bloomberg, WSJ and the FT through Google News search; those are titles only.

Gemini writes the brief closed-book (no web search) from those documents alone. Every point must name the
document it rests on and copy a short verbatim quote from it; the app checks each quote against the crawled text
and marks the points it cannot find. Nothing here is advice.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import difflib
from hashlib import sha256
from html.parser import HTMLParser
import json
import re
import sys

from claim_check import CHECKED, UNCHECKED, closest, normalise, quote_found
from config import FED_BEIGE_URL, FED_NEWS_URL, FED_SITE, FED_SPEECHES_URL, FED_TTL_H, FOMC_URL

MINUTES_CHARS = 45_000
SPEECH_CHARS = 15_000
BEIGE_CHARS = 12_000
SPEECHES = 4
SPEECH_DAYS = 30
HEADLINES = 15
BRIEF_MAX_AGE = timedelta(hours=24)
GEMINI_TIMEOUT = 120
NO_KEY = 'Add a Gemini API key in Settings to write the brief. The documents and statement changes below do not need one.'

TRUSTED_PUBLISHERS = {'Reuters', 'AP News', 'The Associated Press', 'CNBC', 'Bloomberg', 'Bloomberg.com', 'WSJ',
                      'The Wall Street Journal', 'Financial Times'}
FED_TOPIC = re.compile(r"\bFed\b|Federal Reserve|FOMC|\brate (?:hike|cut|rise|increase)s?\b|interest rates?", re.I)
POLICY_SPEECH = re.compile(r'outlook|monetary policy|inflation|econom|labor|labour|interest rate|policy', re.I)
NOISE = re.compile(r'^(?:share|watch live|accessible keys for video|\[[^\]]+\].*|for media inquiries.*|implementation note issued.*)$', re.I)


class _Article(HTMLParser):
    """Paragraph text between id="article" and id="lastUpdate", the layout every federalreserve.gov page shares."""
    BLOCK = {'p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'li', 'br', 'div', 'tr', 'blockquote', 'table'}
    SKIP = {'script', 'style', 'nav', 'noscript', 'button', 'figure', 'svg'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.inside, self.skip, self.paras, self.buf = False, 0, [], []

    def handle_starttag(self, tag, attrs):
        ident = dict(attrs).get('id')
        if ident == 'article':
            self.inside = True
        elif ident == 'lastUpdate':
            self._flush()
            self.inside = False
        if tag in self.SKIP:
            self.skip += 1
        if tag in self.BLOCK:
            self._flush()

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        if tag in self.BLOCK:
            self._flush()

    def handle_data(self, data):
        if self.inside and not self.skip:
            self.buf.append(data)

    def _flush(self):
        text = re.sub(r'\s+', ' ', ''.join(self.buf)).strip()
        self.buf = []
        text = re.sub(r'\s*Return to text$', '', text)
        if text and not NOISE.match(text):
            self.paras.append(text)


def paragraphs(html):
    parser = _Article()
    parser.feed(html or '')
    parser.close()
    return parser.paras


def _clip(paras, limit):
    out, size = [], 0
    for p in paras:
        if size + len(p) > limit:
            break
        out.append(p)
        size += len(p) + 1
    return '\n'.join(out)


def statement_parts(paras):
    """(vote line, policy paragraphs) of an FOMC statement page."""
    vote = next((p for p in paras if 'approved the following statement' in p), None)
    start = paras.index(vote) + 1 if vote else next((i for i, p in enumerate(paras) if p.startswith(('Recent indicators', 'The Committee', 'Economic activity'))), 0)
    return vote, paras[start:]


def _date8(s):
    return f'{s[:4]}-{s[4:6]}-{s[6:8]}'


def fomc_links(html, today):
    """Latest two statement URLs and the latest minutes URL already published, from the FOMC calendar page."""
    hrefs = set(re.findall(r'href="([^"]+)"', html or ''))
    statements = sorted({(_date8(m.group(1)), FED_SITE + m.group(0)) for h in hrefs
                         if (m := re.search(r'/newsevents/pressreleases/monetary(\d{8})a\.htm$', h))})
    minutes = sorted({(_date8(m.group(1)), FED_SITE + m.group(0)) for h in hrefs
                      if (m := re.search(r'/monetarypolicy/fomcminutes(\d{8})\.htm$', h))})
    statements = [s for s in statements if s[0] <= today]
    return {'statements': statements[-2:], 'minutes': ([m for m in minutes if m[0] <= today] or [None])[-1]}


def beige_link(html):
    found = sorted(set(re.findall(r'/monetarypolicy/beigebook(\d{6})-summary\.htm', html or '')))
    return (f'{found[-1][:4]}-{found[-1][4:]}', f'{FED_SITE}/monetarypolicy/beigebook{found[-1]}-summary.htm') if found else None


def pick_speeches(items, now):
    """Up to SPEECHES recent speeches, monetary-policy and economy talks first."""
    cutoff = (now - timedelta(days=SPEECH_DAYS)).isoformat()
    recent = [i for i in items if i.get('link', '').startswith(FED_SITE) and (i.get('published') or '') >= cutoff]
    recent.sort(key=lambda i: i.get('published') or '', reverse=True)
    policy = [i for i in recent if POLICY_SPEECH.search(i.get('title', ''))]
    return (policy + [i for i in recent if i not in policy])[:SPEECHES]


def pick_headlines(items):
    """Fed headlines from trusted publishers, newest first, one per title."""
    out, seen = [], set()
    for item in sorted(items, key=lambda i: i.get('published') or '', reverse=True):
        title, _, publisher = (item.get('title') or '').rpartition(' - ')
        if publisher.strip() not in TRUSTED_PUBLISHERS or not FED_TOPIC.search(title) or title.lower() in seen:
            continue
        seen.add(title.lower())
        out.append({'title': title.strip(), 'publisher': publisher.strip(), 'published': item.get('published'), 'url': item.get('link')})
    return out[:HEADLINES]


def word_diff(old, new):
    """[[op, text]] with op 'same', 'del' or 'add': what the newer statement changed, word by word."""
    a, b = old.split(), new.split()
    out = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == 'equal':
            out.append(['same', ' '.join(a[i1:i2])])
            continue
        if i2 > i1:
            out.append(['del', ' '.join(a[i1:i2])])
        if j2 > j1:
            out.append(['add', ' '.join(b[j1:j2])])
    return out


def _doc(ident, kind, title, date, url, publisher, text):
    return {'id': ident, 'kind': kind, 'title': title, 'date': date, 'url': url, 'publisher': publisher, 'text': text}


def crawl(get=None, now=None):
    """Download and extract the documents. Each source fails on its own; raises only when nothing could be read."""
    from fx_scorecards import _get
    from news import parse_feed
    get = get or (lambda url: _get(url, timeout=25))
    now = now or datetime.now(timezone.utc)
    today = now.date().isoformat()
    errors = []

    def attempt(label, fn, default=None):
        try:
            return fn()
        except Exception as error:
            errors.append(f'{label}: {error}' if isinstance(error, ValueError) else f'{label}: could not be downloaded.')
            return default

    with ThreadPoolExecutor(max_workers=8) as pool:
        index = {name: pool.submit(attempt, label, lambda url=url: get(url)) for name, label, url in [
            ('fomc', 'FOMC calendar', FOMC_URL), ('beige', 'Beige Book index', FED_BEIGE_URL),
            ('speeches', 'Fed speeches feed', FED_SPEECHES_URL), ('news', 'Fed headlines', FED_NEWS_URL)]}
        index = {name: f.result() for name, f in index.items()}
        links = fomc_links(index['fomc'], today) if index['fomc'] else {'statements': [], 'minutes': None}
        beige = beige_link(index['beige']) if index['beige'] else None
        speeches = pick_speeches(attempt('Fed speeches feed', lambda: parse_feed(index['speeches'], {'id': 'fed', 'name': 'Federal Reserve'}), []) if index['speeches'] else [], now)
        headlines = pick_headlines(attempt('Fed headlines', lambda: parse_feed(index['news'], {'id': 'news', 'name': 'Google News'}), []) if index['news'] else [])

        jobs = {}
        for n, (date, url) in enumerate(links['statements']):
            jobs[f'S{n}'] = ('FOMC statement', date, url)
        if links['minutes']:
            jobs['M'] = ('FOMC minutes', links['minutes'][0], links['minutes'][1])
        if beige:
            jobs['B'] = ('Beige Book', beige[0], beige[1])
        for n, s in enumerate(speeches, 1):
            jobs[f'P{n}'] = (s['title'], (s.get('published') or '')[:10], s['link'])
        pages = {ident: pool.submit(attempt, title, lambda url=url: paragraphs(get(url))) for ident, (title, _, url) in jobs.items()}
        pages = {ident: f.result() for ident, f in pages.items()}

    docs, diff = [], None
    statements = [(ident, *jobs[ident]) for ident in ('S0', 'S1') if pages.get(ident)]
    parts = {ident: statement_parts(pages[ident]) for ident, *_ in statements}
    for ident, _, date, url in reversed(statements):    # newest first
        vote, body = parts[ident]
        docs.append(_doc(ident, 'statement', f'FOMC statement, {date}', date, url, 'federalreserve.gov', '\n'.join(([vote] if vote else []) + body)))
    if len(statements) == 2:
        (old_id, _, old_date, _), (new_id, _, new_date, _) = statements
        diff = {'from': old_date, 'to': new_date, 'segments': word_diff(' '.join(parts[old_id][1]), ' '.join(parts[new_id][1])),
                'voteFrom': parts[old_id][0], 'voteTo': parts[new_id][0]}
    if pages.get('M'):
        docs.append(_doc('M', 'minutes', f'Minutes of the FOMC meeting of {jobs["M"][1]}', jobs['M'][1], jobs['M'][2], 'federalreserve.gov', _clip(pages['M'], MINUTES_CHARS)))
    if pages.get('B'):
        docs.append(_doc('B', 'beige', f'Beige Book, {jobs["B"][1]}', jobs['B'][1], jobs['B'][2], 'federalreserve.gov', _clip(pages['B'], BEIGE_CHARS)))
    for ident in sorted(i for i in pages if i.startswith('P')):
        if pages[ident]:
            title, date, url = jobs[ident]
            docs.append(_doc(ident, 'speech', title, date, url, 'federalreserve.gov', _clip(pages[ident], SPEECH_CHARS)))
    for n, h in enumerate(headlines, 1):
        docs.append(_doc(f'N{n}', 'headline', h['title'], (h['published'] or '')[:10], h['url'], h['publisher'], h['title']))
    if not docs:
        raise ValueError('No Fed documents could be downloaded. ' + ' '.join(errors))
    return {'crawledAt': now.isoformat(timespec='seconds'), 'docs': docs, 'statementDiff': diff, 'errors': errors,
            'fingerprint': fingerprint(docs)}


def fingerprint(docs):
    """Identity of the primary documents. Headlines change hourly, so they do not count."""
    key = '|'.join(f"{d['id']}:{d['url']}:{len(d['text'])}" for d in docs if d['kind'] != 'headline')
    return sha256(key.encode()).hexdigest()[:16]


TOPICS = ['Policy decision', 'Inflation', 'Labour market', 'Growth', 'Balance sheet', 'Financial conditions',
          'Disagreement', 'Market expectations']
_CITED = {'docId': {'type': 'STRING'}, 'quote': {'type': 'STRING'}}
SCHEMA = {'type': 'OBJECT', 'required': ['headline', 'stance', 'points', 'watch'], 'properties': {
    'headline': {'type': 'STRING'},
    'stance': {'type': 'OBJECT', 'required': ['lean', 'text', 'docId', 'quote'],
               'properties': {'lean': {'type': 'STRING', 'enum': ['hawkish', 'balanced', 'dovish']}, 'text': {'type': 'STRING'}, **_CITED}},
    'points': {'type': 'ARRAY', 'items': {'type': 'OBJECT', 'required': ['topic', 'text', 'docId', 'quote'],
               'properties': {'topic': {'type': 'STRING', 'enum': TOPICS}, 'text': {'type': 'STRING'}, **_CITED}}},
    'watch': {'type': 'ARRAY', 'items': {'type': 'OBJECT', 'required': ['text', 'docId', 'quote'],
              'properties': {'text': {'type': 'STRING'}, **_CITED}}}}}

PROMPT = '''You are a Federal Reserve analyst writing a short brief for a gold and FX trader. Today is {today}.
Use ONLY the documents in the user message. Each starts with an id in square brackets, its type, date and publisher.
Do not use outside knowledge for any fact, number, name or date. If the documents do not cover something, leave it out.

Rules for every point, the stance and every watch item:
- docId is the id of the one document that supports it, without brackets (for example S1, M, P2, N4).
- quote is a verbatim excerpt of 8 to 40 words copied character for character from that document. Never paraphrase inside quote.
- Documents with ids starting with N are news headlines (titles only). Use them only for what markets or reporters expect, and attribute them ("Reuters reports ...").
- S1 is the newest FOMC statement and S0 the one before it; M is the latest minutes; B the Beige Book; P speeches by Fed officials.

Write:
- headline: one plain sentence on where Fed policy stands and what the documents suggest for the next decision.
- stance: the Committee's lean (hawkish = leaning to raise rates or keep them high, dovish = leaning to cut, balanced = neither), with one sentence why.
- points: 6 to 10 points covering the latest decision and votes, inflation, the labour market, growth, the balance sheet, disagreement among officials, and market expectations, where the documents cover them.
- watch: 2 to 4 things to watch before or at the next meeting.
Plain English, no trading advice, no predictions the documents do not support.'''


def corpus(docs):
    return '\n\n'.join(f"[{d['id']}] {d['kind']} | {d['title']} | {d['date']} | {d['publisher']}\n{d['text']}" for d in docs)


def verify(data, docs, now, model, print_):
    """Keep the model's brief, marking each cited item verified only if its quote is in the cited document."""
    texts = {d['id']: normalise(d['text']) for d in docs}
    raw = {d['id']: d['text'] for d in docs}

    def check(item, fields):
        item = item if isinstance(item, dict) else {}
        doc = str(item.get('docId') or '').strip('[] ')
        out = {k: str(item.get(k) or '')[:700] for k in fields}
        ok = doc in texts and quote_found(out.get('quote'), texts[doc])
        why = ('Quote found word for word in the cited document.' if ok else
               'The model cited a document it was not given.' if doc not in texts else
               'Quote not found in the cited document: the wording differs from the source.')
        return {**out, 'docId': doc if doc in texts else None, 'verified': ok, 'status': CHECKED if ok else UNCHECKED, 'why': why,
                'sourceSays': None if ok or doc not in raw else closest(out.get('quote'), raw[doc])}

    stance = check(data.get('stance'), ('lean', 'text', 'quote'))
    if stance['lean'] not in ('hawkish', 'balanced', 'dovish'):
        stance['lean'] = None
    points = [check(i, ('topic', 'text', 'quote')) for i in (data.get('points') or [])[:12]]
    watch = [check(i, ('text', 'quote')) for i in (data.get('watch') or [])[:5]]
    items = [stance, *points, *watch]
    return {'generatedAt': now.isoformat(timespec='seconds'), 'model': model, 'fingerprint': print_,
            'headline': str(data.get('headline') or '')[:400],
            'headlineCheck': {'status': UNCHECKED, 'why': 'A one-line summary by the model, not a quote. Check it against the quoted points below.'},
            'stance': stance, 'points': points, 'watch': watch,
            'verified': sum(i['verified'] for i in items), 'total': len(items)}


def write(crawled, now=None, settings=None, generate=None):
    """Gemini brief over the crawled documents, closed-book, with every quote checked."""
    from economic_calendar import generate_report
    from forecast import config
    from llm_client import has_any_key
    now = now or datetime.now(timezone.utc)
    settings = settings or config()
    if not has_any_key(settings):
        raise ValueError(NO_KEY)
    docs = crawled['docs']
    raw, model, _, _ = (generate or generate_report)(
        PROMPT.format(today=now.date().isoformat()), [{'role': 'user', 'parts': [{'text': corpus(docs)}]}], settings,
        GEMINI_TIMEOUT, search=False, generation={'responseMimeType': 'application/json', 'responseSchema': SCHEMA, 'temperature': 0.2})
    candidate = (raw.get('candidates') or [{}])[0]
    if candidate.get('finishReason') != 'STOP':
        raise ValueError('The model did not finish the brief. Try again.')
    text = ''.join(p.get('text', '') for p in candidate.get('content', {}).get('parts', []) if not p.get('thought'))
    try:
        data = json.loads(text)
    except ValueError:
        raise ValueError('The model did not return a readable brief. Try again.') from None
    return verify(data, docs, now, model, crawled['fingerprint'])


def stale(brief, crawled, now):
    return (not brief or brief.get('fingerprint') != crawled.get('fingerprint')
            or now - datetime.fromisoformat(brief['generatedAt']) > BRIEF_MAX_AGE)


def view(crawled, brief, has_key, now):
    """What the page shows: documents without their full text, the statement diff, and the saved brief."""
    docs = [{**{k: d[k] for k in ('id', 'kind', 'title', 'date', 'url', 'publisher')}, 'chars': len(d['text'])} for d in crawled['docs']]
    return {'crawledAt': crawled['crawledAt'], 'docs': docs, 'statementDiff': crawled.get('statementDiff'),
            'errors': crawled.get('errors', []), 'offline': crawled.get('offline'), 'cachedAt': crawled.get('cachedAt'),
            'brief': brief, 'briefStale': stale(brief, crawled, now), 'hasKey': has_key}


def main(argv):
    from feed_cache import cached_or_fetch, load, save
    from gemini import has_key
    import news, fx_scorecards  # noqa: F401  (imported before the crawl's worker threads use them)
    now = datetime.now(timezone.utc)
    crawled = cached_or_fetch('fed-docs', crawl, FED_TTL_H, '--refresh' in argv)
    if crawled.get('error'):
        return crawled
    brief = (load('fed-brief') or {}).get('payload')
    error = None
    if '--write' in argv:
        try:
            brief = write(crawled, now)
            save('fed-brief', brief)
        except ValueError as e:
            error = str(e)
    out = view(crawled, brief, has_key(), now)
    if error:
        out['briefError'] = error
    return out


if __name__ == '__main__':
    print(json.dumps(main(sys.argv[1:])))

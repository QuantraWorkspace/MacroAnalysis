"""Free local primary-source crawler for USD economic calendar events.

Crawls verified keyless official pages (Fed, BEA, Census, Cleveland Fed, Atlanta Fed,
NY Fed, Philly Fed, ISM, UMich, EIA), official RSS feeds, and trusted-publisher news
headlines (Reuters, AP, CNBC, Bloomberg, WSJ, FT via Google News RSS), plus downloaded
FRED series summaries.

Pre-release crawls (`blind=True`) strictly scrub market consensus, analyst polls,
and forecast previews so calendar estimates remain independent and scientifically blind.
Post-release crawls (`blind=False`) retain full coverage of the released print and
realized USD / yields / Gold market reaction.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from html.parser import HTMLParser
import json
import re
from urllib.parse import quote_plus, urlparse

from config import CALENDAR_DIR, FED_BEIGE_URL, FED_PRESS_URL, FED_SITE, FOMC_URL, FRED_SERIES_URL
from http_util import http_get
from live_data import atomic_json
from research_stream import emit as _stream_emit, emit_block as _stream_emit_block

CACHE = CALENDAR_DIR / 'crawl'

PAGE_TTL_PRE_S = 3 * 3600       # 3h cache for official agency pages pre-release
NEWS_TTL_PRE_S = 1 * 3600       # 1h cache for news RSS pre-release
TTL_POST_S = 15 * 60            # 15m cache post-release for breaking coverage
FETCH_TIMEOUT_S = 15
PAGE_MAX_CHARS = 2000
FED_DOC_MAX_CHARS = 2400
RSS_MAX_ITEMS = 4
NEWS_MAX_ITEMS = 5
FRED_MAX_DOCS = 4
MAX_DOCS = 12

TRUSTED_PUBLISHERS = {
    'Reuters', 'AP News', 'The Associated Press', 'CNBC',
    'Bloomberg', 'Bloomberg.com', 'WSJ', 'The Wall Street Journal',
    'Financial Times', 'MarketWatch', 'Barron\'s', 'Yahoo Finance',
}

TRUSTED_SITES_QUERY = (
    '(site:reuters.com OR site:apnews.com OR site:cnbc.com '
    'OR site:bloomberg.com OR site:wsj.com OR site:ft.com)'
)

# Verified HTTP 200 official endpoints (bls.gov returns HTTP 403 and is intentionally excluded).
OFFICIAL_PAGES = {
    'cleveland_nowcast': {
        'agency': 'Federal Reserve Bank of Cleveland',
        'title': 'Cleveland Fed Inflation Nowcasting',
        'url': 'https://www.clevelandfed.org/indicators-and-data/inflation-nowcasting',
        'browser': True,
    },
    'gdpnow': {
        'agency': 'Federal Reserve Bank of Atlanta',
        'title': 'Atlanta Fed GDPNow',
        'url': 'https://www.atlantafed.org/cqer/research/gdpnow',
        'browser': True,
    },
    'fed_g17': {
        'agency': 'Federal Reserve Board',
        'title': 'Federal Reserve G.17 Industrial Production and Capacity Utilization',
        'url': 'https://www.federalreserve.gov/releases/g17/current/',
        'browser': False,
    },
    'census_indicators': {
        'agency': 'U.S. Census Bureau',
        'title': 'U.S. Census Bureau Economic Indicators',
        'url': 'https://www.census.gov/economic-indicators/',
        'browser': False,
    },
    'census_retail': {
        'agency': 'U.S. Census Bureau',
        'title': 'Advance Monthly Sales for Retail and Food Services',
        'url': 'https://www.census.gov/retail/sales.html',
        'browser': False,
    },
    'nyfed_empire': {
        'agency': 'Federal Reserve Bank of New York',
        'title': 'NY Fed Empire State Manufacturing Survey',
        'url': 'https://www.newyorkfed.org/survey/empire/empiresurvey_overview',
        'browser': False,
    },
    'phillyfed_mfg': {
        'agency': 'Federal Reserve Bank of Philadelphia',
        'title': 'Philadelphia Fed Manufacturing Business Outlook Survey',
        'url': 'https://www.philadelphiafed.org/surveys-and-data/regional-economic-analysis/manufacturing-business-outlook-survey',
        'browser': False,
    },
    'umich_sca': {
        'agency': 'University of Michigan',
        'title': 'Surveys of Consumers — Index of Consumer Sentiment',
        'url': 'https://data.sca.isr.umich.edu/',
        'browser': False,
    },
    'eia_petroleum': {
        'agency': 'U.S. Energy Information Administration',
        'title': 'EIA Weekly Petroleum Status Report',
        'url': 'https://www.eia.gov/petroleum/supply/weekly/',
        'browser': False,
    },
    'eia_natgas': {
        'agency': 'U.S. Energy Information Administration',
        'title': 'EIA Weekly Natural Gas Storage Report',
        'url': 'https://ir.eia.gov/ngs/ngs.html',
        'browser': False,
    },
}

OFFICIAL_RSS = {
    'bea_rss': {
        'agency': 'Bureau of Economic Analysis (BEA)',
        'name': 'BEA Releases',
        'url': 'https://apps.bea.gov/rss/rss.xml',
    },
    'fed_press_rss': {
        'agency': 'Federal Reserve Board',
        'name': 'Federal Reserve Press Releases',
        'url': FED_PRESS_URL,
    },
    'stlouisfed_rss': {
        'agency': 'Federal Reserve Bank of St. Louis',
        'name': 'St. Louis Fed Research',
        'url': 'https://news.research.stlouisfed.org/feed/',
    },
}

# Direct keyless macro news RSS feeds (never subject to Google News 429 rate-limits).
DIRECT_NEWS_RSS = {
    'cnbc_econ': {
        'agency': 'CNBC',
        'name': 'CNBC Economy',
        'url': 'https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=20910258',
    },
    'mw_econ': {
        'agency': 'MarketWatch',
        'name': 'MarketWatch Real-Time',
        'url': 'https://feeds.content.dowjones.io/public/rss/mw_realtimeheadlines',
    },
}

_NEWS_RELEVANCE = {
    'fed': r'\b(?:fed|fomc|powell|federal reserve|interest rate|rate cut|rate hike|monetary policy|yields?|treasury|inflation|gold|dollar)\b',
    'fed_speech': r'\b(?:fed|fomc|powell|federal reserve|interest rate|monetary policy|inflation|labor|economy|yields?)\b',
    'cpi': r'\b(?:cpi|inflation|consumer price|gasoline|energy|oil|rent|shelter|tariff|food price|pce|fed|yields?|gold|dollar)\b',
    'ppi': r'\b(?:ppi|producer price|wholesale|inflation|tariff|energy|oil|supply chain|fed|yields?|gold|dollar)\b',
    'pce': r'\b(?:pce|inflation|consumer spending|personal income|price|fed|yields?|gold|dollar|tariff)\b',
    'inflation_exp': r'\b(?:inflation|gasoline|michigan|consumer|expectations|fed|tariff|prices?)\b',
    'payrolls': r'\b(?:payroll|jobs?|employ|unemploy|layoff|hiring|wage|labor|labour|strike|claims|fed|yields?|gold|dollar)\b',
    'claims': r'\b(?:claims|jobless|layoff|unemploy|labor|labour|jobs?|hiring|strike|fed|yields?|gold)\b',
    'jolts': r'\b(?:jolts|job openings|hiring|quits|labor|labour|layoff|employ|wage|fed)\b',
    'eci': r'\b(?:wage|compensation|labor|labour|employ|inflation|fed|jobs?)\b',
    'gdp': r'\b(?:gdp|growth|economy|recession|spending|trade|deficit|investment|fed|yields?|gold|dollar)\b',
    'gdp_price': r'\b(?:gdp|inflation|price|deflator|growth|fed|yields?)\b',
    'retail': r'\b(?:retail|consumer spending|shopper|auto sales|gasoline|walmart|target|household|economy|fed)\b',
    'spending_income': r'\b(?:consumer spending|personal income|retail|household|wage|pce|savings|economy|fed)\b',
    'manufacturing': r'\b(?:manufactur|ism|pmi|factory|industrial|orders|supply chain|tariff|output|philly|empire)\b',
    'services': r'\b(?:services|ism|pmi|consumer|hiring|economy|inflation|fed)\b',
    'ism_prices': r'\b(?:prices paid|ism|manufactur|tariff|commodity|energy|inflation|supply chain)\b',
    'factory_orders': r'\b(?:factory|durable goods|manufactur|orders|boeing|aircraft|industrial|tariff)\b',
    'sentiment': r'\b(?:sentiment|confidence|michigan|consumer|household|inflation|gasoline|economy)\b',
    'crude_oil': r'\b(?:oil|crude|wti|brent|eia|opec|refiner|gasoline|petroleum|energy)\b',
    'nat_gas': r'\b(?:natural gas|lng|eia|henry hub|storage|weather|heating|energy)\b',
    'housing': r'\b(?:housing|home sales|mortgage|builder|construction|permits|starts|real estate|rent)\b',
    'trade': r'\b(?:trade|deficit|tariff|export|import|customs|shipping|port|dollar)\b',
}

# Strict consensus / survey / preview leak detector applied whenever blind=True (pre-release).
_CONSENSUS_LEAK_RE = re.compile(
    r'(?:'
    r'\bconsensus\b'
    r'|\b(?:reuters|bloomberg|dow jones|wsj|wall street|economists?|analysts?|market|street)\s+'
    r'(?:poll|survey|forecast|estimate|projection|expectation)s?\b'
    r'|\b(?:cnbc\s+)?fed\s+(?:poll|survey)s?\b'
    r'|\b(?:economists?|analysts?|forecasters?|markets?|wall street|traders?|investors?)\s+'
    r'(?:are\s+)?(?:expect(?:ing|ed|s)?|forecast(?:ing|ed|s)?|estimat(?:ing|ed|s)?|project(?:ing|ed|s)?|'
    r'predict(?:ing|ed|s)?|see(?:ing)?|surveyed|polled|brace|look(?:ing)?\s+for)\b'
    r'|\b(?:median|average|poll|survey)\s+(?:estimate|forecast|projection|expectation)s?\b'
    r'|\bexpected\s+to\s+(?:rise|fall|grow|slow|increase|decrease|decline|climb|drop|edge|ease|cool|'
    r'accelerate|decelerate|hold|cut|hike|remain|stay|print|come\s+in|tick|show|report|add|shed)\b'
    r'|\b(?:preview|what\s+to\s+expect|ahead\s+of\s+(?:today\'?s|tomorrow\'?s|friday\'?s|this\s+week\'?s|key|the)\s+'
    r'(?:us\s+)?(?:cpi|ppi|pce|nfp|jobs|payrolls|gdp|retail|ism|fomc|fed|inflation|claims|data|report))\b'
    r'|\b(?:beat(?:s|ing)?|miss(?:ed|es|ing)?|top(?:ped|s|ping)?|exceed(?:s|ed|ing)?|trail(?:s|ed|ing)?|'
    r'above|below|in\s+line\s+with)\s+(?:estimates?|expectations?|forecasts?|consensus)\b'
    r'|\bforecast(?:ed)?\s+(?:of|at|to\s+be)\s+[+-]?\d'
    r'|\bestimat(?:e|ed)\s+(?:of|at)\s+[+-]?\d'
    r')',
    re.I,
)

_BOILERPLATE_RE = re.compile(
    r'^(?:skip to (?:main )?content|menu|search|home|contact us|privacy policy|accessibility|'
    r'cookie|accept all|sign up|subscribe|share|print|follow us|copyright|all rights reserved|'
    r'javascript is required|enable javascript|back to top|toggle navigation|an official website of|'
    r'here\'s how you know|official websites use \.gov|secure \.gov websites).*$',
    re.I,
)

_EXTRA_KINDS = [
    ('crude_oil', r'crude oil|oil inventories|petroleum|gasoline inventories|distillate'),
    ('nat_gas', r'natural gas'),
    ('housing', r'housing starts|building permits|home sales|pending home|nahb|case-shiller|\bhpi\b|mortgage'),
    ('trade', r'trade balance|goods trade|current account|tic long-term'),
    ('fed_speech', r'fomc|federal reserve|fed chair|powell|fed gov|fed pres|beige book|monetary policy report|treasury currency'),
]


def safe_url(url):
    if not isinstance(url, str) or len(url) > 2000:
        return False
    p = urlparse(url)
    return p.scheme == 'https' and bool(p.hostname) and not p.username and not p.password


class _PageTextParser(HTMLParser):
    """Extract readable body paragraphs from arbitrary agency HTML pages."""
    BLOCK = {'p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'li', 'tr', 'blockquote', 'div', 'article', 'section', 'br'}
    SKIP = {'script', 'style', 'nav', 'header', 'footer', 'aside', 'noscript', 'svg', 'form', 'button', 'select', 'iframe', 'template'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip = 0
        self.buf = []
        self.paras = []

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t in self.SKIP:
            self.skip += 1
        elif t in self.BLOCK:
            self._flush()

    def handle_endtag(self, tag):
        t = tag.lower()
        if t in self.SKIP and self.skip:
            self.skip -= 1
        elif t in self.BLOCK:
            self._flush()

    def handle_data(self, data):
        if not self.skip:
            self.buf.append(data)

    def _flush(self):
        text = re.sub(r'\s+', ' ', ''.join(self.buf)).strip()
        self.buf = []
        if not text:
            return
        if _BOILERPLATE_RE.match(text):
            return
        if len(text) < 28 and not re.search(r'\d', text):
            return
        self.paras.append(text)


def extract_html_text(html, max_chars=PAGE_MAX_CHARS):
    """Extract deduplicated readable text from an HTML page, clipped cleanly to max_chars."""
    parser = _PageTextParser()
    parser.feed(html or '')
    parser.close()
    parser._flush()
    out, seen, size = [], set(), 0
    for para in parser.paras:
        key = para.lower()
        if key in seen:
            continue
        seen.add(key)
        if size + len(para) + 1 > max_chars:
            rem = max_chars - size
            if rem > 120:
                clipped = para[:rem].rsplit(' ', 1)[0].rstrip(' ,;:') + '...'
                out.append(clipped)
            break
        out.append(para)
        size += len(para) + 1
    return '\n'.join(out)


def contains_consensus_leak(text):
    """Return True if text mentions market consensus, analyst polls, or forecast previews."""
    return bool(_CONSENSUS_LEAK_RE.search(text or ''))


def scrub_consensus_text(text):
    """Remove any sentence containing consensus/survey/forecast leakage. Returns (cleaned, removed_count)."""
    if not text:
        return '', 0
    kept_lines, removed = [], 0
    for line in str(text).splitlines():
        line = line.strip()
        if not line:
            continue
        sents = re.split(r'(?<=[.!?])\s+', line)
        clean_sents = []
        for sent in sents:
            if contains_consensus_leak(sent):
                removed += 1
            else:
                clean_sents.append(sent)
        if clean_sents:
            kept_lines.append(' '.join(clean_sents))
    return '\n'.join(kept_lines), removed


def classify_event_kind(title):
    """Classify an economic calendar event title into a crawl category."""
    from leading_indicators import kind_of
    kind, _ = kind_of(title)
    if kind:
        return kind
    t = (title or '').lower()
    for extra_kind, pattern in _EXTRA_KINDS:
        if re.search(pattern, t):
            return extra_kind
    return None


def _google_news_url(query, days=7):
    full = f'({query}) {TRUSTED_SITES_QUERY} when:{int(days)}d'
    return f'https://news.google.com/rss/search?q={quote_plus(full)}&hl=en-US&gl=US&ceid=US:en'


def _clean_event_query(title):
    cleaned = re.sub(r'\b(?:m/m|y/y|q/q|prelim|final|revised|advance|flash)\b', '', str(title or ''), flags=re.I)
    cleaned = re.sub(r'[^A-Za-z0-9\s&-]', ' ', cleaned)
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()
    return cleaned or 'US economic data'


def plan_sources(event, is_past=False):
    """Return the crawl plan for a single USD event: official pages, official RSS feeds, news query, and Fed-brief flag."""
    title = (event or {}).get('title') or ''
    kind = classify_event_kind(title)
    clean_title = _clean_event_query(title)

    pages = []
    rss_feeds = []
    use_fed_docs = False
    pre_query = None
    post_query = f'"{clean_title}" OR ("US" "{clean_title.split()[0]}" ("dollar" OR "Treasury yields" OR "gold" OR "Federal Reserve"))'

    if kind in ('fed', 'fed_speech'):
        use_fed_docs = True
        rss_feeds = [('fed_press_rss', r'\b(?:fomc|monetary policy|federal funds|discount rate|beige book|balance sheet|open market|interest rate|statement)\b')]
        pre_query = '"Federal Reserve" OR FOMC OR "Fed officials" OR "Powell" OR "monetary policy"'
        post_query = '"Federal Reserve" OR FOMC OR "Powell" ("rate" OR "Treasury yields" OR "dollar" OR "gold")'
    elif kind in ('cpi', 'ppi', 'pce', 'inflation_exp'):
        pages = ['cleveland_nowcast']
        rss_feeds = [
            ('bea_rss', r'personal income|outlays|\bpce\b|price index|inflation|\bgdp\b'),
            ('stlouisfed_rss', r'inflation|\bcpi\b|\bpce\b|price|tariff|energy|rent|shelter'),
        ]
        pre_query = '"US inflation" OR "gasoline prices" OR "shelter inflation" OR "US tariffs" OR "import prices" OR "food prices"'
        post_query = f'"{clean_title}" OR "US CPI" OR "US PCE" OR "US PPI" OR "US inflation" ("gold" OR "dollar" OR "Treasury yields")'
    elif kind in ('payrolls', 'claims', 'jolts', 'eci'):
        pages = ['nyfed_empire', 'phillyfed_mfg']
        rss_feeds = [('stlouisfed_rss', r'labor|labour|employment|jobs|payroll|unemployment|wage|hiring|layoff')]
        pre_query = '"US layoffs" OR "US hiring" OR "US labor market" OR "worker strike" OR "job cuts" OR "wage growth"'
        post_query = f'"{clean_title}" OR "US jobs" OR "US payrolls" OR "jobless claims" ("gold" OR "dollar" OR "Treasury yields")'
    elif kind in ('gdp', 'gdp_price'):
        pages = ['gdpnow']
        rss_feeds = [('bea_rss', r'gross domestic product|\bgdp\b|personal income|trade')]
        pre_query = '"US economic growth" OR "GDPNow" OR "US trade deficit" OR "US consumer spending" OR "business investment"'
        post_query = f'"{clean_title}" OR "US GDP" ("gold" OR "dollar" OR "Treasury yields")'
    elif kind in ('retail', 'spending_income'):
        pages = ['census_retail', 'census_indicators']
        rss_feeds = [('bea_rss', r'personal income|outlays|consumer|spending')]
        pre_query = '"US consumer spending" OR "US retail" OR "auto sales" OR "gasoline prices" OR "household spending"'
        post_query = f'"{clean_title}" OR "US retail sales" OR "US consumer spending" ("gold" OR "dollar" OR "Treasury yields")'
    elif kind in ('manufacturing', 'services', 'ism_prices', 'factory_orders'):
        pages = ['nyfed_empire', 'phillyfed_mfg', 'fed_g17', 'census_indicators']
        rss_feeds = [('fed_press_rss', r'industrial production|capacity utilization|g\.17|manufacturing')]
        pre_query = '"US manufacturing" OR "ISM" OR "factory orders" OR "industrial production" OR "supply chain" OR "tariffs"'
        post_query = f'"{clean_title}" OR "ISM" OR "US manufacturing" ("gold" OR "dollar" OR "Treasury yields")'
    elif kind == 'sentiment':
        pages = ['umich_sca', 'cleveland_nowcast']
        rss_feeds = [('stlouisfed_rss', r'consumer|sentiment|confidence|inflation|household')]
        pre_query = '"University of Michigan" OR "consumer sentiment" OR "consumer confidence" OR "household finances"'
        post_query = f'"{clean_title}" OR "consumer sentiment" OR "consumer confidence" ("gold" OR "dollar" OR "yields")'
    elif kind == 'crude_oil':
        pages = ['eia_petroleum']
        pre_query = '"EIA" OR "US crude oil" OR "US refinery" OR "WTI crude" OR "oil inventories"'
        post_query = '"EIA" "crude oil inventories" OR "WTI crude"'
    elif kind == 'nat_gas':
        pages = ['eia_natgas']
        pre_query = '"EIA" OR "US natural gas storage" OR "Henry Hub" OR "US gas demand"'
        post_query = '"EIA" "natural gas storage" OR "Henry Hub"'
    elif kind == 'housing':
        pages = ['census_indicators']
        rss_feeds = [('stlouisfed_rss', r'housing|mortgage|home|shelter|construction')]
        pre_query = '"US housing" OR "mortgage rates" OR "home sales" OR "housing starts" OR "homebuilders"'
        post_query = f'"{clean_title}" OR "US housing" OR "home sales"'
    elif kind == 'trade':
        pages = ['census_indicators']
        rss_feeds = [('bea_rss', r'trade|international|balance|export|import')]
        pre_query = '"US trade deficit" OR "US exports" OR "US imports" OR "US tariffs"'
        post_query = f'"{clean_title}" OR "US trade balance" OR "US trade deficit"'
    else:
        pages = ['census_indicators']
        rss_feeds = [('bea_rss', r'\bgdp\b|\bpce\b|personal income|trade'), ('fed_press_rss', r'fomc|monetary policy|industrial production')]
        pre_query = f'"{clean_title}" OR "US economy" OR "Federal Reserve"'

    news_url = _google_news_url(post_query if is_past else pre_query, days=5 if is_past else 7)
    news_relevance = _NEWS_RELEVANCE.get(kind) or r'\b(?:u\.s\.|us\b|fed|fomc|economy|inflation|jobs|gdp|treasury|dollar|gold|tariff)\b'
    return {
        'kind': kind,
        'pages': pages,
        'rssFeeds': rss_feeds,
        'useFedDocs': use_fed_docs,
        'newsUrl': news_url,
        'newsRelevance': news_relevance,
        'directNews': ['cnbc_econ', 'mw_econ'],
    }


def _cache_path(url, browser=False):
    key = sha256(f'{url}|{int(bool(browser))}'.encode()).hexdigest()[:20]
    return CACHE / f'{key}.json'


def _fetch_cached(url, now, ttl_s, browser=False, get=None, label=None):
    """Fetch URL with per-URL disk cache under CACHE."""
    host = (urlparse(url).hostname or '').replace('www.', '')
    tag_name = label or host or url
    if get is not None:
        return get(url, browser=browser) if _accepts_browser(get) else get(url)
    path = _cache_path(url, browser=browser)
    try:
        if path.exists():
            cached = json.loads(path.read_text(encoding='utf-8'))
            fetched_at = cached.get('fetchedAt')
            if fetched_at and (now - datetime.fromisoformat(fetched_at)).total_seconds() < ttl_s:
                body = cached.get('body', '')
                _stream_emit('crawl', f'Cache hit: {tag_name}', tag='CACHE', detail=f'{len(body):,} bytes · {host}')
                return body
    except Exception:
        pass
    _stream_emit('crawl', f'Fetching {tag_name}', tag='GET', detail=url)
    body = http_get(url, timeout=FETCH_TIMEOUT_S, browser=browser)
    _stream_emit('crawl', f'Downloaded {tag_name}', level='ok', tag='200', detail=f'{len(body):,} bytes · {host}')
    try:
        CACHE.mkdir(parents=True, exist_ok=True)
        atomic_json(path, {'url': url, 'fetchedAt': now.isoformat(timespec='seconds'), 'body': body})
    except Exception:
        pass
    return body


def _accepts_browser(fn):
    import inspect
    try:
        sig = inspect.signature(fn)
        return 'browser' in sig.parameters or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
    except (TypeError, ValueError):
        return False


def _load_fed_docs(now, ttl_s=PAGE_TTL_PRE_S, get=None):
    """Load recent primary FOMC/Fed documents (latest statement, minutes, Beige Book, policy speeches) without importing fed_brief."""
    out = []
    if get is None:
        try:
            from feed_cache import load
            cached = load('fed-docs')
            if cached and isinstance(cached.get('payload'), dict):
                payload = cached['payload']
                crawled_at = payload.get('crawledAt')
                if crawled_at and (now - datetime.fromisoformat(crawled_at)).total_seconds() < 6 * 3600:
                    by_kind = {'statement': 0, 'minutes': 0, 'beige': 0, 'speech': 0}
                    limits = {'statement': 1, 'minutes': 1, 'beige': 1, 'speech': 2}
                    for d in (payload.get('docs') or []):
                        k = d.get('kind')
                        url = d.get('url') or ''
                        if k not in limits or by_kind[k] >= limits[k] or not safe_url(url):
                            continue
                        excerpt = str(d.get('text') or '')[:FED_DOC_MAX_CHARS].strip()
                        if not excerpt:
                            continue
                        by_kind[k] += 1
                        out.append({
                            'agency': 'Federal Reserve Board',
                            'title': d.get('title') or 'Federal Reserve Document',
                            'url': url,
                            'published': (d.get('date') or '')[:10],
                            'kind': 'fed_doc',
                            'excerpt': excerpt,
                        })
                    if out:
                        return out
        except Exception:
            pass

    # Fallback: directly crawl FOMC statement, minutes, and Beige Book from federalreserve.gov.
    today = now.date().isoformat()
    targets = []
    try:
        fomc_html = _fetch_cached(FOMC_URL, now, ttl_s, browser=False, get=get)
        hrefs = set(re.findall(r'href="([^"]+)"', fomc_html or ''))
        statements = sorted({
            (f'{m.group(1)[:4]}-{m.group(1)[4:6]}-{m.group(1)[6:8]}', FED_SITE + m.group(0))
            for h in hrefs
            if (m := re.search(r'/newsevents/pressreleases/monetary(\d{8})a\.htm$', h))
        })
        statements = [s for s in statements if s[0] <= today]
        if statements:
            st_date, st_url = statements[-1]
            targets.append((f'FOMC statement, {st_date}', st_date, st_url))
        minutes = sorted({
            (f'{m.group(1)[:4]}-{m.group(1)[4:6]}-{m.group(1)[6:8]}', FED_SITE + m.group(0))
            for h in hrefs
            if (m := re.search(r'/monetarypolicy/fomcminutes(\d{8})\.htm$', h))
        })
        minutes = [m for m in minutes if m[0] <= today]
        if minutes:
            min_date, min_url = minutes[-1]
            targets.append((f'Minutes of the FOMC meeting of {min_date}', min_date, min_url))
    except Exception:
        pass

    try:
        beige_html = _fetch_cached(FED_BEIGE_URL, now, ttl_s, browser=False, get=get)
        found = sorted(set(re.findall(r'/monetarypolicy/beigebook(\d{6})-summary\.htm', beige_html or '')))
        if found:
            b_date = f'{found[-1][:4]}-{found[-1][4:]}'
            targets.append((f'Beige Book, {b_date}', b_date, f'{FED_SITE}/monetarypolicy/beigebook{found[-1]}-summary.htm'))
    except Exception:
        pass

    for title, pub_date, url in targets:
        if not safe_url(url):
            continue
        try:
            page_html = _fetch_cached(url, now, ttl_s, browser=False, get=get)
            excerpt = extract_html_text(page_html, max_chars=FED_DOC_MAX_CHARS)
            if excerpt:
                out.append({
                    'agency': 'Federal Reserve Board',
                    'title': title,
                    'url': url,
                    'published': pub_date,
                    'kind': 'fed_doc',
                    'excerpt': excerpt,
                })
        except Exception:
            continue
    return out


def _parse_official_rss(xml_text, meta, topic_pattern, now, blind=True):
    from news import parse_feed
    items = parse_feed(xml_text, {'id': meta['name'], 'name': meta['name']})
    cutoff = (now - timedelta(days=45)).isoformat()
    regex = re.compile(topic_pattern, re.I) if topic_pattern else None
    matched, fallback = [], []
    filtered_out = 0
    for item in sorted(items, key=lambda i: i.get('published') or '', reverse=True):
        url = item.get('link') or ''
        if not safe_url(url):
            continue
        title = (item.get('title') or '').strip()
        summary = (item.get('summary') or '').strip()
        if not title:
            continue
        pub = (item.get('published') or '')[:10]
        if item.get('published') and item['published'] < cutoff:
            continue
        if blind and contains_consensus_leak(f'{title} {summary}'):
            filtered_out += 1
            continue
        text = f'{title}. {summary}'.strip() if summary else title
        doc = {
            'agency': meta['agency'],
            'title': title,
            'url': url,
            'published': pub,
            'kind': 'official_rss',
            'excerpt': text[:800],
        }
        if not regex or regex.search(f'{title} {summary}'):
            matched.append(doc)
        else:
            fallback.append(doc)
    chosen = (matched if regex else (matched or fallback))[:RSS_MAX_ITEMS]
    return chosen, filtered_out


def _parse_news_rss(xml_text, blind=True, relevance_pattern=None, fixed_agency=None):
    from news import parse_feed
    items = parse_feed(xml_text, {'id': fixed_agency or 'gnews', 'name': fixed_agency or 'Google News'})
    rel_re = re.compile(relevance_pattern, re.I) if relevance_pattern else None
    out, seen = [], set()
    filtered_out = 0
    for item in sorted(items, key=lambda i: i.get('published') or '', reverse=True):
        raw_title = (item.get('title') or '').strip()
        if fixed_agency:
            title, publisher = raw_title, fixed_agency
        else:
            title, sep, publisher = raw_title.rpartition(' - ')
            if not sep:
                continue
            publisher = publisher.strip()
            title = title.strip()
            if publisher not in TRUSTED_PUBLISHERS:
                continue
        if not title:
            continue
        url = item.get('link') or ''
        if not safe_url(url):
            continue
        key = title.lower()
        if key in seen:
            continue
        summary = (item.get('summary') or '').strip()
        blob = f'{title} {summary}'
        if rel_re and not rel_re.search(blob):
            continue
        if blind and contains_consensus_leak(blob):
            filtered_out += 1
            continue
        seen.add(key)
        pub_date = (item.get('published') or '')[:10]
        excerpt = f'{publisher} ({pub_date}): {title}. {summary}'.strip() if summary else f'{publisher} headline ({pub_date}): {title}'
        out.append({
            'agency': publisher,
            'title': title,
            'url': url,
            'published': pub_date,
            'kind': 'news_headline',
            'excerpt': excerpt[:600],
        })
        if len(out) >= NEWS_MAX_ITEMS:
            break
    return out, filtered_out


def _fmt_num(val, signed=False, suffix=''):
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    return f'{val:+.2f}{suffix}' if signed else f'{val:.2f}{suffix}'


def _leading_indicator_docs(leading_indicators):
    """Build primary source docs for already-downloaded FRED series and official nowcasts."""
    if not isinstance(leading_indicators, dict):
        return []
    out = []
    official = leading_indicators.get('officialNowcasts') or {}
    cleveland = official.get('clevelandFed') or {}
    if isinstance(cleveland, dict) and cleveland.get('available'):
        url = cleveland.get('url') or OFFICIAL_PAGES['cleveland_nowcast']['url']
        if safe_url(url):
            parts = []
            mom_by_month = cleveland.get('monthOverMonth') if isinstance(cleveland.get('monthOverMonth'), dict) else {}
            yoy_by_month = cleveland.get('yearOverYear') if isinstance(cleveland.get('yearOverYear'), dict) else {}
            for month in sorted(set(mom_by_month) | set(yoy_by_month), reverse=True)[:2]:
                m_row = mom_by_month.get(month) if isinstance(mom_by_month.get(month), dict) else {}
                y_row = yoy_by_month.get(month) if isinstance(yoy_by_month.get(month), dict) else {}
                m_bits = [
                    f"{lbl} {val}%"
                    for lbl, key in [('CPI MoM', 'cpi'), ('Core CPI MoM', 'coreCpi'), ('PCE MoM', 'pce'), ('Core PCE MoM', 'corePce')]
                    if isinstance((val := m_row.get(key)), (int, float))
                ]
                y_bits = [
                    f"{lbl} {val}%"
                    for lbl, key in [('CPI YoY', 'cpi'), ('Core CPI YoY', 'coreCpi'), ('PCE YoY', 'pce'), ('Core PCE YoY', 'corePce')]
                    if isinstance((val := y_row.get(key)), (int, float))
                ]
                if m_bits or y_bits:
                    parts.append(f'{month}: ' + ', '.join(m_bits + y_bits))
            if not parts:
                for label, key in [('CPI MoM', 'cpiMom'), ('Core CPI MoM', 'coreCpiMom'),
                                   ('CPI YoY', 'cpiYoy'), ('Core CPI YoY', 'coreCpiYoy'),
                                   ('PCE MoM', 'pceMom'), ('Core PCE MoM', 'corePceMom')]:
                    val = cleveland.get(key)
                    if isinstance(val, (int, float)):
                        parts.append(f'{label}: {val}%')
            if parts:
                pub = str(cleveland.get('fetchedAt') or cleveland.get('updated') or cleveland.get('asOf') or '')[:10]
                out.append({
                    'agency': 'Federal Reserve Bank of Cleveland',
                    'title': 'Cleveland Fed Inflation Nowcast (Live Model Estimates)',
                    'url': url,
                    'published': pub,
                    'kind': 'official_page',
                    'excerpt': 'Cleveland Fed Inflation Nowcasting latest readings — ' + ' | '.join(parts) + '.',
                })

    for series in (leading_indicators.get('series') or []):
        if len(out) >= FRED_MAX_DOCS + 1:
            break
        if not isinstance(series, dict) or not series.get('available'):
            continue
        sid = str(series.get('id') or '').strip()
        if not sid:
            continue
        url = series.get('url') or FRED_SERIES_URL.format(sid)
        if not safe_url(url):
            continue
        readings = series.get('readings') or []
        summary_parts = [f"FRED series {sid} ({series.get('label') or sid})"]
        latest_chg = None
        if readings:
            latest = readings[-1]
            if isinstance(latest, (list, tuple)) and len(latest) >= 2:
                summary_parts.append(f'latest {latest[0]}={latest[1]}')
                if len(latest) >= 3 and isinstance(latest[2], (int, float)):
                    latest_chg = latest[2]
            if len(readings) >= 2 and isinstance(readings[-2], (list, tuple)) and len(readings[-2]) >= 2:
                summary_parts.append(f'prior {readings[-2][0]}={readings[-2][1]}')
        chg_label = str(series.get('change') or '')
        if latest_chg is not None:
            suffix = '%' if '%' in chg_label else ''
            summary_parts.append(f'prior chg {latest_chg:+.2f}{suffix}')
        elif (formatted := _fmt_num(series.get('change'), signed=True)):
            summary_parts.append(f'chg {formatted}')
        if (formatted := _fmt_num(series.get('momPct'), signed=True, suffix='%')):
            summary_parts.append(f'MoM {formatted}')
        if (formatted := _fmt_num(series.get('yoyPct'), signed=True, suffix='%')):
            summary_parts.append(f'YoY {formatted}')
        elif (formatted := _fmt_num(series.get('yoyDiff'), signed=True)):
            summary_parts.append(f'YoY diff {formatted}')
        out.append({
            'agency': 'FRED (St. Louis Fed)',
            'title': f"{series.get('label') or sid} ({sid})",
            'url': url,
            'published': str(readings[-1][0])[:10] if readings and isinstance(readings[-1], (list, tuple)) and readings[-1] else '',
            'kind': 'fred_series',
            'excerpt': '; '.join(summary_parts) + '.',
        })
    return out


def _execute_plan(plans, leading_list=None, is_past=False, now=None, get=None):
    now = now or datetime.now(timezone.utc)
    blind = not bool(is_past)
    page_ttl = TTL_POST_S if is_past else PAGE_TTL_PRE_S
    news_ttl = TTL_POST_S if is_past else NEWS_TTL_PRE_S

    # Merge & deduplicate tasks across one or more plans (single event or simultaneous bundle).
    page_keys = []
    rss_map = {}
    news_urls = []
    direct_news_keys = []
    relevance_parts = []
    use_fed_docs = False
    primary_kind = None
    for plan in plans:
        if primary_kind is None and plan.get('kind'):
            primary_kind = plan['kind']
        if plan.get('useFedDocs'):
            use_fed_docs = True
        for pk in plan.get('pages') or []:
            if pk in OFFICIAL_PAGES and pk not in page_keys:
                page_keys.append(pk)
        for rk, pat in plan.get('rssFeeds') or []:
            if rk in OFFICIAL_RSS:
                rss_map[rk] = f'{rss_map[rk]}|{pat}' if rk in rss_map and pat else (rss_map.get(rk) or pat)
        nu = plan.get('newsUrl')
        if nu and nu not in news_urls:
            news_urls.append(nu)
        for dk in plan.get('directNews') or []:
            if dk in DIRECT_NEWS_RSS and dk not in direct_news_keys:
                direct_news_keys.append(dk)
        rel = plan.get('newsRelevance')
        if rel and rel not in relevance_parts:
            relevance_parts.append(rel)
    news_relevance = '|'.join(relevance_parts) if relevance_parts else None

    errors = []
    filtered_out = 0
    fed_docs = []
    page_docs = []
    rss_docs = []
    news_docs = []

    def _safe_run(label, fn):
        try:
            return fn()
        except Exception as exc:
            errors.append(f'{label}: {exc}')
            _stream_emit('crawl', f'Skipped {label}', level='warn', tag='SKIP', detail=str(exc)[:180])
            return None

    _stream_emit(
        'crawl',
        f'Launching local crawl ({("blind / consensus-scrubbed" if blind else "post-release")})',
        tag='PLAN',
        detail=f'{len(page_keys)} official page(s), {len(rss_map)} official RSS, {len(direct_news_keys) + len(news_urls[:2])} news feed(s)' + (', Fed docs' if use_fed_docs else ''),
    )

    # Pre-import modules used by worker threads to avoid concurrent lazy-import contention.
    import news  # noqa: F401

    with ThreadPoolExecutor(max_workers=6) as pool:
        fed_fut = pool.submit(_safe_run, 'Federal Reserve docs', lambda: _load_fed_docs(now, ttl_s=page_ttl, get=get)) if use_fed_docs else None
        page_futs = [
            (pk, pool.submit(
                _safe_run,
                OFFICIAL_PAGES[pk]['title'],
                lambda meta=OFFICIAL_PAGES[pk]: _fetch_cached(meta['url'], now, page_ttl, browser=meta.get('browser', False), get=get, label=meta['title']),
            ))
            for pk in page_keys
        ]
        rss_futs = [
            (rk, pat, pool.submit(
                _safe_run,
                OFFICIAL_RSS[rk]['name'],
                lambda meta=OFFICIAL_RSS[rk]: _fetch_cached(meta['url'], now, page_ttl, browser=False, get=get, label=meta['name']),
            ))
            for rk, pat in rss_map.items()
        ]
        direct_futs = [
            (dk, pool.submit(
                _safe_run,
                DIRECT_NEWS_RSS[dk]['name'],
                lambda meta=DIRECT_NEWS_RSS[dk]: _fetch_cached(meta['url'], now, news_ttl, browser=False, get=get, label=meta['name']),
            ))
            for dk in direct_news_keys
        ]
        news_futs = [
            pool.submit(
                _safe_run,
                'Trusted news RSS',
                lambda u=nu: _fetch_cached(u, now, news_ttl, browser=False, get=get, label='Google News trusted publishers RSS'),
            )
            for nu in news_urls[:2]
        ]

        if fed_fut is not None:
            loaded = fed_fut.result() or []
            for d in loaded:
                if blind:
                    cleaned, rem = scrub_consensus_text(d['excerpt'])
                    filtered_out += rem
                    if cleaned:
                        fed_docs.append({**d, 'excerpt': cleaned})
                else:
                    fed_docs.append(d)
            if fed_docs:
                _stream_emit('crawl', f'Loaded {len(fed_docs)} Federal Reserve primary doc(s)', level='ok', tag='FED', detail=', '.join(d['title'] for d in fed_docs[:3]))

        for pk, fut in page_futs:
            html = fut.result()
            if not html:
                continue
            meta = OFFICIAL_PAGES[pk]
            text = extract_html_text(html, max_chars=PAGE_MAX_CHARS)
            rem = 0
            if blind:
                text, rem = scrub_consensus_text(text)
                filtered_out += rem
            if text:
                page_docs.append({
                    'agency': meta['agency'],
                    'title': meta['title'],
                    'url': meta['url'],
                    'published': now.date().isoformat(),
                    'kind': 'official_page',
                    'excerpt': text,
                })
                _stream_emit('crawl', f"Extracted {meta['title']}", level='ok', tag='PAGE', detail=f'{len(text):,} chars' + (f' · {rem} consensus line(s) scrubbed' if rem else ''))

        for rk, pat, fut in rss_futs:
            xml = fut.result()
            if not xml:
                continue
            docs_r, rem = _parse_official_rss(xml, OFFICIAL_RSS[rk], pat, now, blind=blind)
            filtered_out += rem
            rss_docs.extend(docs_r)
            _stream_emit('crawl', f"Parsed {OFFICIAL_RSS[rk]['name']}: {len(docs_r)} relevant item(s)", level='ok' if docs_r else 'info', tag='RSS', detail=f'{rem} consensus item(s) scrubbed' if rem else '')

        for dk, fut in direct_futs:
            xml = fut.result()
            if not xml:
                continue
            docs_d, rem = _parse_news_rss(
                xml, blind=blind, relevance_pattern=news_relevance, fixed_agency=DIRECT_NEWS_RSS[dk]['agency'],
            )
            filtered_out += rem
            news_docs.extend(docs_d)
            _stream_emit('crawl', f"Parsed {DIRECT_NEWS_RSS[dk]['name']}: {len(docs_d)} headline(s)", level='ok' if docs_d else 'info', tag='NEWS', detail=f'{rem} consensus headline(s) scrubbed' if rem else '')

        for fut in news_futs:
            xml = fut.result()
            if not xml:
                continue
            docs_n, rem = _parse_news_rss(xml, blind=blind, relevance_pattern=news_relevance)
            filtered_out += rem
            news_docs.extend(docs_n)
            _stream_emit('crawl', f'Parsed trusted news RSS: {len(docs_n)} headline(s)', level='ok' if docs_n else 'info', tag='NEWS', detail=f'{rem} consensus headline(s) scrubbed' if rem else '')

    fred_docs = []
    nowcast_docs = []
    for li in (leading_list or []):
        for d in _leading_indicator_docs(li):
            if d.get('kind') == 'official_page':
                nowcast_docs.append(d)
            else:
                fred_docs.append(d)

    # Prioritize: Fed primary docs -> live numeric nowcast summaries -> official agency pages -> official RSS -> macro news -> FRED series summaries.
    combined, seen_urls = [], set()
    for d in (*fed_docs, *nowcast_docs, *page_docs, *rss_docs, *news_docs[:NEWS_MAX_ITEMS], *fred_docs):
        url = d.get('url') or ''
        if not safe_url(url) or url in seen_urls or not (d.get('excerpt') or '').strip():
            continue
        seen_urls.add(url)
        idx = len(combined) + 1
        combined.append({
            'id': idx,
            'tag': f'C{idx}',
            'agency': d['agency'],
            'title': d['title'],
            'url': url,
            'published': d.get('published') or '',
            'kind': d.get('kind') or 'crawled',
            'excerpt': d['excerpt'],
            'evidence': 'crawled source',
        })
        if len(combined) >= MAX_DOCS:
            break

    for d in combined:
        _stream_emit_block(
            'crawl',
            f"[{d['id']}] {d['agency']} — {d['title']}",
            d['excerpt'],
            tag='SRC',
            detail=d['url'],
            lang='text',
            collapsed=True,
        )
    _stream_emit(
        'crawl',
        f'Crawl complete: {len(combined)} grounded source(s) selected',
        level='ok' if combined else 'warn',
        tag='DONE',
        detail=(f'{filtered_out} consensus item(s) scrubbed' if filtered_out else 'ready for AI synthesis'),
    )
    return {
        'crawledAt': now.isoformat(timespec='seconds'),
        'blind': blind,
        'kind': primary_kind,
        'docs': combined,
        'errors': errors,
        'filteredOutCount': filtered_out,
    }


def crawl_for_event(event, leading_indicators=None, is_past=False, now=None, get=None):
    """Crawl primary official pages, RSS feeds, and trusted news for one economic calendar event."""
    plan = plan_sources(event, is_past=is_past)
    return _execute_plan([plan], leading_list=[leading_indicators] if leading_indicators else [], is_past=is_past, now=now, get=get)


def crawl_for_bundle(bundle_events, leading_by_id=None, is_past=False, now=None, get=None):
    """Crawl once across simultaneous same-timestamp USD events with URL deduplication."""
    plans = [plan_sources(ev, is_past=is_past) for ev in (bundle_events or [])]
    leading_list = [leading_by_id.get(ev['id']) for ev in (bundle_events or []) if isinstance(leading_by_id, dict) and leading_by_id.get(ev['id'])]
    return _execute_plan(plans, leading_list=leading_list, is_past=is_past, now=now, get=get)

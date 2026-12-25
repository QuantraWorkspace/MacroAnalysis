"""Central configuration: project paths, source URLs, request headers and timeouts.

Secrets never live here. API keys are read from the environment or the git-ignored
project .env by forecast.config(); nothing in this module is a credential.
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]   # py/macro_terminal/core/config.py -> project root
# Installed builds point this at the per-user app data folder, because every update replaces the install folder.
DATA_HOME = Path(os.environ.get('MACRO_TERMINAL_DATA_DIR') or ROOT)
LOCAL_DIR = DATA_HOME / '.local'
CALENDAR_DIR = LOCAL_DIR / 'calendar'
CACHE_DIR = LOCAL_DIR / 'cache'
ANALYTICS_DIR = LOCAL_DIR / 'analytics'
WORKSPACE_DIR = LOCAL_DIR / 'workspace'
UI_DIR = ROOT / 'web'
ENV_FILE = DATA_HOME / '.env'
SEED_ENV_FILE = ROOT / 'seed.env'

# Free, keyless sources.
FRED_CSV_URL = 'https://fred.stlouisfed.org/graph/fredgraph.csv?id={}'
FRED_SERIES_URL = 'https://fred.stlouisfed.org/series/{}'
XAUS_CHART_URL = 'https://xaus.com/api/v1/chart?'
FOMC_URL = 'https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm'
FED_PRESS_URL = 'https://www.federalreserve.gov/feeds/press_all.xml'
FED_SPEECHES_URL = 'https://www.federalreserve.gov/feeds/speeches.xml'
FED_SITE = 'https://www.federalreserve.gov'
FED_BEIGE_URL = 'https://www.federalreserve.gov/monetarypolicy/beige-book-default.htm'
# Fed headlines from outlets with editorial standards, through Google News search (titles only: the articles are paywalled).
FED_NEWS_URL = ('https://news.google.com/rss/search?q=%28%22Federal+Reserve%22+OR+FOMC+OR+%22Fed+officials%22+OR+%22Fed+rate%22%29+'
                '%28site%3Areuters.com+OR+site%3Aapnews.com+OR+site%3Acnbc.com+OR+site%3Abloomberg.com+OR+site%3Awsj.com+OR+site%3Aft.com%29'
                '+when%3A7d&hl=en-US&gl=US&ceid=US%3Aen')
FED_TTL_H = 6                             # Fed page: FRED series, FOMC calendar, Fed RSS
FF_FEED_URL = 'https://nfs.faireconomy.media/ff_calendar_thisweek.json'
FF_SOURCE_URL = 'https://www.forexfactory.com/calendar'

# User agents. FRED stalls on browser-like agents; some central bank pages require one.
UA_APP = 'Mozilla/5.0 (Macro Terminal)'
# Per-feed user agents, kept byte-identical to what each feed has always sent (some providers rate-limit by UA).
UA_FF_FEED = 'MacroAnalysis/1.0'        # ForexFactory calendar JSON and actuals pages
UA_FRED_CSV = 'MacroObservatory/1.0'    # FRED graph CSV downloads
UA_XAUS = 'MacroTerminal/1.0'                  # XAUS gold chart API
UA_ACCURACY = 'Quantra/1.0'             # accuracy price history fetch
UA_BROWSER = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36'

# Network timeouts (seconds) and response size cap.
TIMEOUT_DEFAULT = 20
TIMEOUT_FRED = 35
TIMEOUT_FX = 45                           # ECB/ABS/BIS series can stall near the 20s default
TIMEOUT_GOLD = 15
MAX_RESPONSE_BYTES = 8_000_000

# Cache freshness (hours) for the standalone feed scripts.
EVENT_REACTIONS_TTL_H = 12
FX_SCORECARDS_TTL_H = 2

# Local dashboard server (browser mode). Loopback only.
SERVER_HOST = '127.0.0.1'
SERVER_PORT = 8765
LOOPBACK_NAMES = ('127.0.0.1', 'localhost')

# Intelligent Engine providers (failover order: Gemini -> CoArena -> NVIDIA NIM -> SEA-LION).
# Keys come only from keychain, environment, or the git-ignored .env.
GEMINI_GENERATE_URL = 'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent'
GEMINI_DEFAULT_MODELS = ('gemini-2.5-flash', 'gemini-2.5-pro', 'gemini-3.5-flash', 'gemini-3.5-flash-lite', 'gemini-flash-lite-latest')
RESEARCH_ENSEMBLE_N = 3
RESEARCH_TEMPERATURE = 0.1
COARENA_BASE_URL = 'https://coarena.ai/api/v1'
COARENA_DEFAULT_MODELS = ('gemini-3.8-flash', 'claude-haiku-5.5', 'gpt-6-luna', 'deepseek-v4.1-flash-1017', 'glm-5.3-flash')
NVIDIA_BASE_URL = 'https://integrate.api.nvidia.com/v1'
NVIDIA_DEFAULT_MODELS = (
    'meta/llama-3.3-70b-instruct',
    'meta/llama-3.1-70b-instruct',
    'qwen/qwen2.5-72b-instruct',
    'nvidia/llama-3.1-nemotron-70b-instruct',
)
SEALION_BASE_URL = 'https://api.sea-lion.ai/v1'
SEALION_DEFAULT_MODELS = (
    'aisingapore/Qwen-SEA-LION-v4.5-27B-IT',
    'aisingapore/Qwen-SEA-LION-v4-32B-IT',
    'aisingapore/Gemma-SEA-LION-v4-27B-IT',
    'aisingapore/Llama-SEA-LION-v3.5-70B-R',
)
TIMEOUT_GEMINI = 60
GEMINI_RETRY_429_S = 2.0
LLM_STATE_FILE = CACHE_DIR / 'llm_key_state.json'
LLM_MODELS_CACHE_FILE = CACHE_DIR / 'llm_models_cache.json'
LLM_RATE_LIMIT_COOLDOWN_S = 180     # 3 min cooldown after transient RPM/TPM 429
LLM_QUOTA_COOLDOWN_S = 1800         # 30 min cooldown after daily/quota 429
LLM_CREDIT_COOLDOWN_S = 3600        # 60 min cooldown after 402 / insufficient credits
LLM_AUTH_COOLDOWN_S = 3600          # 60 min cooldown after 401/403 bad/suspended key
LLM_MODELS_CACHE_TTL_S = 21600      # 6 hours cache for /v1/models auto-discovery
LLM_OPENAI_MAX_TOKENS = 4096        # safe output cap across OpenAI-compatible gateways

# ---- Cross-asset context (free FRED daily series; gold from XAUS). ----
# DXY (ICE) is not free; the Fed broad dollar index is used and labelled as a substitute.
CROSS_ASSETS = [
    dict(id='spx', name='S&P 500', source='fred', series='SP500', unit='index'),
    dict(id='ndx', name='Nasdaq Composite', source='fred', series='NASDAQCOM', unit='index'),
    dict(id='wti', name='WTI crude', source='fred', series='DCOILWTICO', unit='$/bbl'),
    dict(id='brent', name='Brent crude', source='fred', series='DCOILBRENTEU', unit='$/bbl'),
    dict(id='copper', name='Copper (COMEX front month)', source='yahoo', series='HG=F', unit='$/lb',
         note='Yahoo Finance chart (delayed, unofficial).',
         fallback=dict(source='fred', series='PCOPPUSDM', unit='$/t', monthly=True, name='Copper (IMF monthly, fallback)',
                       note='Yahoo copper unavailable; IMF global copper price is monthly.')),
    dict(id='breakeven', name='US 10y breakeven inflation', source='fred', series='T10YIE', unit='%', diff=True),
    dict(id='gvz', name='Gold volatility (GVZ)', source='fred', series='GVZCLS', unit='index'),
    dict(id='vix', name='VIX', source='fred', series='VIXCLS', unit='index'),
    dict(id='dollar', name='Broad USD index (DXY substitute)', source='fred', series='DTWEXBGS', unit='index',
         note='ICE DXY is licensed; this is the Fed trade-weighted broad dollar index.'),
    dict(id='real10', name='US 10y real yield (TIPS)', source='fred', series='DFII10', unit='%', diff=True),
    dict(id='btc', name='Bitcoin (Coinbase)', source='fred', series='CBBTCUSD', unit='$'),
]
CROSS_RATIOS = [dict(id='copper_gold', name='Copper / gold ratio (x1000)', num='copper', den='gold', scale=1000,
                     note='COMEX copper $/lb over XAU/USD $/oz; rising = growth/reflation over safety.')]
CROSS_RATIO_PCTL_DAYS = 730   # percentile lookback for ratios
YAHOO_CHART_URL = 'https://query1.finance.yahoo.com/v8/finance/chart/{}?range=2y&interval=1d'
YAHOO_QUOTE_URL = 'https://finance.yahoo.com/quote/{}'
UA_YAHOO = 'Mozilla/5.0'      # Yahoo answers 429 to full browser UA strings from scripts; the short form is accepted
CROSS_CORR_DAYS = 60          # rolling window for daily-return correlation with gold
CROSS_LOOKBACK_DAYS = {'1d': 1, '1w': 7, '1m': 30}
CROSS_ASSET_TTL_H = 6
CME_GOLD_TTL_H = 0.25

# ---- Economic surprise index ----
SURPRISE_WINDOWS_DAYS = (30, 90)
SURPRISE_CLIP = 3.0
SURPRISE_MIN_HISTORY = 4      # past surprises of the same event needed to use their std as scale
SURPRISE_STORE = LOCAL_DIR / 'calendar' / 'surprises.json'

# ---- News (free RSS) ----
NEWS_FEEDS = [
    dict(id='fed', name='Federal Reserve', url='https://www.federalreserve.gov/feeds/press_all.xml', bank=True),
    dict(id='ecb', name='ECB', url='https://www.ecb.europa.eu/rss/press.html', bank=True),
    dict(id='boe', name='Bank of England', url='https://www.bankofengland.co.uk/rss/news', bank=True),
    dict(id='snb', name='SNB', url='https://www.snb.ch/public/rss/en/news', bank=True),
    dict(id='boj', name='Bank of Japan', url='https://www.boj.or.jp/en/rss/whatsnew.xml', bank=True),
    dict(id='boc', name='Bank of Canada', url='https://www.bankofcanada.ca/content_type/press-releases/feed/', bank=True),
    dict(id='fxstreet', name='FXStreet', url='https://www.fxstreet.com/rss/news', browser=True),
    dict(id='investing', name='Investing.com', url='https://www.investing.com/rss/news_1.rss'),
    dict(id='financialjuice', name='FinancialJuice', url='https://www.financialjuice.com/feed.ashx?xy=rss', browser=True),
    dict(id='reuters', name='Reuters (Google News)', url='https://news.google.com/rss/search?q=site:reuters.com+(intitle:gold+OR+intitle:Fed+OR+intitle:ECB+OR+intitle:dollar+OR+intitle:inflation+OR+intitle:yields+OR+intitle:%22central+bank%22)+when:3d&hl=en-US&gl=US&ceid=US:en'),
]
# Checked 2026-11-01 and left out: Kitco /news/rss now redirects to an HTML page (no RSS).
NEWS_UNAVAILABLE = [dict(id='kitco', name='Kitco', url='https://www.kitco.com/news', reason='Kitco retired its RSS feed; /news/rss redirects to an HTML page.')]
NEWS_MAX_ITEMS = 60
NEWS_PER_FEED_MAX = 10
NEWS_TTL_MIN = 20
NEWS_AI_CACHE_FILE = CACHE_DIR / 'news_ai_cache.json'
NEWS_AI_CACHE_TTL_H = 168

# ---- Morning brief ----
BRIEF_DIR = LOCAL_DIR / 'brief'

# ---- Trade journal (SQLite) ----
JOURNAL_DEFAULT_CONTRACT = {'XAUUSD': 100.0}   # units per standard lot; FX = 100,000

# ---- ALFRED vintages (needs a free FRED API key in .env as FRED_API_KEY) ----
ALFRED_OBS_URL = 'https://api.stlouisfed.org/fred/series/observations'
ALFRED_KEY_URL = 'https://fred.stlouisfed.org/docs/api/api_key.html'

# Rule-based headline tagging: asset tags by keyword, impact by keyword weight.
NEWS_ASSET_RULES = {
    'XAU': r'\bgold\b|bullion|xau',
    'USD': r'\bfed\b|fomc|powell|dollar|treasur|\bu\.?s\.?\b|payroll|\bcpi\b',
    'EUR': r'\becb\b|lagarde|euro\b|eurozone|euro area|\beur|\bfrench\b|\bgerman\b|\bfrance\b|\bgermany\b|\bitaly\b|\bspain\b|bundesbank|\bbunds?\b',
    'GBP': r'bank of england|\bboe\b|bailey|sterling|\bgbp|gbp\b|\buk\b|britain|british|gilts?',
    'JPY': r'\bboj\b|bank of japan|ueda|\byen\b|\bjpy|jpy\b|japan|japanese|tankan|\bjgb\b',
    'AUD': r'\brba\b|reserve bank of australia|aussie|\baud\b|\baud(?=/|(?:usd|jpy|nzd|cad|chf)\b)|(?:eur|gbp)aud\b|australia|australian|bullock',
    'CAD': r'bank of canada|\bboc\b|loonie|\bcad\b|\bcad(?=/|jpy\b|chf\b)|(?:usd|eur|gbp|aud|nzd)cad\b|canada|canadian|macklem',
    'CHF': r'\bsnb\b|swiss|franc|\bchf|chf\b|schlegel',
    'NZD': r'\brbnz\b|reserve bank of new zealand|kiwi|\bnzd|nzd\b|new zealand',
    'OIL': r'\boil\b|crude|opec|brent|\bwti\b',
    'EQ': r'stocks|equities|s&p|nasdaq|dow\b',
    'CRYPTO': r'bitcoin|crypto|\bbtc\b',
}
NEWS_HIGH_IMPACT = r'rate decision|raises|cuts? (interest )?rates?|hike|monetary policy (statement|decision)|inflation|payrolls|emergency|intervention|recession|tariff'
NEWS_MEDIUM_IMPACT = r'speech|testimony|minutes|remarks|gdp|pmi|retail sales|outlook|forecast'

# Daily FX reference rates (Fed H.10 noon buying rates via FRED, published with a lag) for idea levels.
# invert=True means FRED quotes USD per foreign unit inverse to the pair convention.
FX_LEVEL_SERIES = {
    'EURUSD': dict(series='DEXUSEU'), 'GBPUSD': dict(series='DEXUSUK'), 'AUDUSD': dict(series='DEXUSAL'),
    'USDJPY': dict(series='DEXJPUS'), 'USDCAD': dict(series='DEXCAUS'), 'USDCHF': dict(series='DEXSZUS'),
}
RANGE_DAYS = 14               # mean absolute close-to-close move used as a volatility unit

# Export palette for Excel/PDF analysis reports (hex without '#').
EXPORT_COLORS = dict(navy='172B4D', blue='315FBD', muted='606B79', body='343B47', correct='237957', incorrect='BA4654',
                     heading_fill='E8EDF5', white='FFFFFF', label_fill='F0F3F8', rule='E1E6EE', footer_rule='DCE2EC')

# Australia CPI: ABS SDMX (no key), quarterly all-groups index, weighted average of eight capitals.
ABS_CPI_URL = 'https://data.api.abs.gov.au/rest/data/ABS,CPI,2.0.0/3.10001.10.50.M?lastNObservations=8&format=csvfilewithlabels'

# Data archive (prerequisite for playbooks, event studies and point-in-time backtests).
ARCHIVE_DIR = LOCAL_DIR / 'archive'
FF_ARCHIVE_DIR = ARCHIVE_DIR / 'ff'              # one merged file per FF week + raw timestamped snapshots
SERIES_ARCHIVE_DIR = ARCHIVE_DIR / 'series'      # timestamped snapshot of every cached feed payload, written on change
FF_CURRENCIES = ('USD', 'EUR', 'GBP', 'JPY', 'AUD', 'CAD', 'CHF', 'NZD', 'CNY')
# Live calendar currencies: the FX board majors. Archive keeps the wider FF_CURRENCIES set.
CALENDAR_CURRENCIES = ('USD', 'EUR', 'GBP', 'JPY', 'AUD', 'CAD', 'CHF')
SURPRISE_HALF_LIFE_DAYS = 30
SURPRISE_IMPACT_WEIGHTS = {'High': 1.0, 'Medium': 0.6, 'Low': 0.3}
FF_BACKFILL_WEEKS = 26   # past weeks fetched once by 'ff_archive.py --backfill' (one polite request per week)

# ---- v11 analytics ----
COT_URL = 'https://publicreporting.cftc.gov/resource/6dca-aqww.json'   # CFTC legacy futures-only (Socrata, no key)
COT_SOURCE_URL = 'https://publicreporting.cftc.gov/stories/s/r4w3-av2u'
COT_MARKETS = {'XAU': '088691', 'EUR': '099741', 'GBP': '096742', 'JPY': '097741', 'CHF': '092741',
               'CAD': '090741', 'AUD': '232741', 'NZD': '112741'}
COT_LOOKBACK_YEARS = 3
COT_EXTREME_HIGH, COT_EXTREME_LOW = 90, 10   # percentile flags
COT_TTL_H = 12

LIQUIDITY_SERIES = dict(assets='WALCL', tga='WTREGEN', rrp='RRPONTSYD')   # $m, $m, $bn
LIQUIDITY_TTL_H = 12
REGIME_VIX_RISK_OFF = 20.0     # VIX above this = risk-off leg

GOLD_FV_WINDOW_DAYS = 730      # rolling fit window for gold vs 10y TIPS real yield
GOLD_DECOMP_WINDOW_DAYS = 250  # rolling regression window (trading days) for daily driver betas
GOLD_DRIVERS = [dict(id='real10', series='DFII10', name='10y real yield', kind='diff'),
                dict(id='dollar', series='DTWEXBGS', name='Broad USD', kind='pct'),
                dict(id='vix', series='VIXCLS', name='VIX', kind='diff')]
GOLD_FLOWS_UNAVAILABLE = 'GLD holdings CSV was withdrawn (the archive URL now redirects to a PDF bar list); ETF flows are not in the model.'
GOLD_DRIVERS_TTL_H = 6

SUMMARY_DIR = LOCAL_DIR / 'summaries'
SUMMARY_LOOKBACK_H = 168      # releases summarised after publication (a week, so weekends still show the latest)
SUMMARY_MAX_ITEMS = 10
SUMMARY_IMPACTS = ('High', 'Medium')
WHY_GOLD_DIR = LOCAL_DIR / 'why_gold'
WHY_GOLD_NEWS_H = 36
HEATMAP_CURRENCIES = ('USD', 'EUR', 'GBP', 'JPY', 'AUD', 'CAD', 'CHF', 'NZD')
HEATMAP_IMPACT_SCORE = {'High': 3, 'Medium': 2, 'Low': 1}
# Rate decisions recognised in the ForexFactory schedule (covers banks without a machine-readable calendar: RBA, BoC, RBNZ).
CB_DECISION_TITLES = r'cash rate|overnight rate|official cash rate|federal funds rate|main refinancing rate|official bank rate|policy rate|monetary policy statement|rate statement'

# ---- v12 pro layer ----
# API keys: macOS keychain (service below) first, then the environment, then .env. Values are never printed.
KEYCHAIN_SERVICE = 'macro-terminal'
LEGACY_KEYCHAIN_SERVICE = 'kairos-macro-terminal'   # the app's former name; keys saved there are moved on first read
MANAGED_KEYS = {
    'GEMINI_API_KEY': 'Gemini summaries, briefs and research (free key at aistudio.google.com)',
    'FRED_API_KEY': 'ALFRED vintages for the honest backtest (free key at fredaccount.stlouisfed.org)',
    'FRED_API_KEY2': 'Optional second FRED key; requests rotate across FRED_API_KEY and this key',
    'TELEGRAM_BOT_TOKEN': 'Optional Telegram alerts (from @BotFather)',
    'TELEGRAM_CHAT_ID': 'Optional Telegram alerts: your chat id',
    'ESTAT_APP_ID': 'Optional e-Stat appId for official Japan CPI (free at e-stat.go.jp); otherwise ForexFactory actuals are used',
}
# ---- FX scorecard sources (scripts/fx_scorecards.py) ----
EUROSTAT_API = 'https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/'
# HICP moved to ECOICOP ver.2 in 2026: prc_hicp_manr and ECB ICP froze at 2025-12; prc_hicp_minr is the live dataset.
EUR_HICP_FETCH = EUROSTAT_API + 'prc_hicp_minr?geo=EA&unit=RCH_A&coicop18=TOTAL&sinceTimePeriod=2024-01'
EUR_HICP_CORE_FETCH = EUROSTAT_API + 'prc_hicp_minr?geo=EA&unit=RCH_A&coicop18=TOT_X_NRG_FOOD&sinceTimePeriod=2024-01'
EUR_HICP_CHECK_FETCH = EUROSTAT_API + 'teicp000?geo=EA&unit=PCH_M12'
HICP_CHECK_TOLERANCE = 0.05        # pp; headline from prc_hicp_minr vs teicp000 for the same month
BOE_IADB_CSV = ('https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp?csv.x=yes&Datefrom={start}'
                '&Dateto=now&SeriesCodes={code}&CSVF=TN&UsingCodes=Y')
SONIA_INDEX_CODE = 'IUDZOS2'       # SONIA compounded index
SONIA_TERM_DAYS = 91               # 3m compounded SONIA = (idx_t / idx_{t-91d} - 1) * 365/91
SONIA_DAYCOUNT = 365
JP_CPI_FF_TITLE = 'National Core CPI y/y'     # ForexFactory actual (ex fresh food), interim source
JP_CPI_PAGE = 'https://www.stat.go.jp/data/cpi/sokuhou/tsuki/index-z.html'
BIS_CBPOL_URL = 'https://stats.bis.org/api/v2/data/dataflow/BIS/WS_CBPOL/1.0/D.{}?format=csv&startPeriod=2023-01-01'
BOJ_HOME_URL = 'https://www.boj.or.jp/en/index.htm'
MOF_JGB_URL = 'https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/jgbcme.csv'
SNB_10Y_URL = ('https://data.snb.ch/api/warehouse/cube/SNB1A.SNB.NSS.KZS.EID/data/csv/en'
               '?dimSel=LAUFZEIT(J10M0),ZEITPUNKT(A1100),frequency(P1D_L),AGGREGATIONSMETHODE(ZZ)&fromDate=2023-01-01')
ESTAT_API = 'https://api.e-stat.go.jp/rest/3.0/app/json/getStatsData'
ESTAT_CPI_STATS_ID = '0003427113'  # CPI 2020-base monthly (unverified without an appId: any failure falls back to ForexFactory)
ESTAT_CPI_PARAMS = {'cdCat01': '0161', 'cdArea': '00000', 'cdTab': '3'}   # all items less fresh food, Japan, y/y %
FEED_MAX_INPUT_BYTES = 2_000_000          # POST /api/feed body cap (broker statements can be large)

# Data health: a series is "aging" past cadence*AGING + grace and "stale" past cadence*STALE + grace.
HEALTH_AGING_FACTOR = 1.5
HEALTH_STALE_FACTOR = 3.0
HEALTH_GRACE_DAYS = {'daily': 4, 'weekly': 7, 'monthly': 45, 'quarterly': 100}
HEALTH_GAP_FACTOR = 3.0                   # a gap > cadence * factor counts as missing data
HEALTH_GAP_LOOKBACK_DAYS = 730
HEALTH_OUTLIER_Z = 5.0                    # latest change vs the last 250 changes
HEALTH_FEED_TTL_H = {'news': 6, 'brief': 24, 'cot': 168, 'cross-asset': 24, 'surprises': 24}

# Forecast accuracy and the walk-forward backtest.
ACCURACY_MIN_N = 12
BACKTEST_COST_BPS_PER_SIDE = 1.5          # cost per unit of |position change| (one side: spread/2 + commission); a full round trip = 3 bp
BACKTEST_THRESHOLD_GRID = (1.0, 1.5, 2.0, 2.5, 3.0, 4.0)   # |net| needed to take a position; chosen in-sample
BACKTEST_TRAIN_MONTHS = 60
BACKTEST_TEST_MONTHS = 12
BACKTEST_START_MONTH = '2006-02'
BACKTEST_TTL_H = 24

# Risk layer.
RISK_LOOKBACK_DAYS = 500
RISK_VAR_LEVELS = (95, 99)
RISK_STRESS = [
    dict(id='usd_up', label='USD +2% vs all', usd=2.0),
    dict(id='usd_down', label='USD −2% vs all', usd=-2.0),
    dict(id='real_up', label='Real yields +50bp', realBp=50),
    dict(id='gold_down', label='Gold −5%', gold=-5.0),
    dict(id='risk_off', label='Risk-off: USD +1%, gold +2%, JPY/CHF +2%', usd=1.0, gold=2.0, havens={'JPY': 2.0, 'CHF': 2.0}),
]
# FRED daily FX used for P&L: (series, quote convention) -> USD per unit of the currency.
RISK_FX_SERIES = {'EUR': ('DEXUSEU', 'usd_per'), 'GBP': ('DEXUSUK', 'usd_per'), 'AUD': ('DEXUSAL', 'usd_per'),
                  'NZD': ('DEXUSNZ', 'usd_per'), 'JPY': ('DEXJPUS', 'per_usd'), 'CHF': ('DEXSZUS', 'per_usd'),
                  'CAD': ('DEXCAUS', 'per_usd')}

# Broker statement import (MT4/MT5 HTML or CSV). Read-only: no credentials, no trading.
IMPORT_MAX_ROWS = 5000
IMPORT_TAG = 'Imported from'
# Known publication lags (cache-key prefix -> extra days): FRED H.10 FX and the broad dollar post a week late; SNB daily SARON monthly.
HEALTH_PUBLICATION_LAG_DAYS = {'cross-DEX': 7, 'cross-DTWEXBGS': 7, 'fx-snb-snbgwdzid': 7}
IMPORT_SYMBOL_ALIASES = {'GOLD': 'XAUUSD', 'XAU': 'XAUUSD', 'SILVER': 'XAGUSD'}

# ---- Gold bias v2 (experimental unless it passes the ship rule) ----
# Each input is a point-in-time monthly feature with a FIXED economic sign (no fitted weights): composite = mean of
# expanding-window z-scores (clipped), using only data published before the month starts. Lag = publication delay (days).
GOLD_V2_FEATURES = [
    dict(id='real_chg', name='10y real yield, 1m change', series='DFII10', kind='change', sign=-1, lagDays=1),
    dict(id='usd_chg', name='Broad dollar, 1m % change', series='DTWEXBGS', kind='pct', sign=-1, lagDays=8),
    dict(id='bei_chg', name='10y breakeven, 1m change', series='T10YIE', kind='change', sign=1, lagDays=1),
    dict(id='vix', name='VIX level', series='VIXCLS', kind='level', sign=1, lagDays=1),
    dict(id='mom', name='Gold 3m momentum', series='gold', kind='momentum', months=3, sign=1, lagDays=0),
    dict(id='trend', name='Gold vs 10m average', series='gold', kind='trend', months=10, sign=1, lagDays=0),
    dict(id='liq_chg', name='Net liquidity, 13w change', series='netliq', kind='change13w', sign=1, lagDays=2),
    dict(id='cot_pct', name='COT speculator percentile (3y)', series='cot', kind='cot', sign=-1, lagDays=3),
]
GOLD_V2_UNAVAILABLE = {'surprise': 'Surprise index history starts 2026-05 (ForexFactory archive), far too short for a walk-forward test.'}
GOLD_V2_Z_MIN_MONTHS = 36          # expanding z-score needs this much history before a feature counts
GOLD_V2_Z_CLIP = 3.0
GOLD_V2_THRESHOLD_GRID = (0.0, 0.1, 0.2, 0.3, 0.5)
# Deflated Sharpe: trial-Sharpe variance needs at least this many trials; every spec ever tried counts toward N.
DSR_MIN_TRIALS = 10
RESEARCH_TRIALS_FILE = 'research/dev_trials_2006.csv'   # in data/: Dev's 23 point-in-time specs (annualised Sharpe), 2006+
GOLD_V2_CANDIDATES = ('V2_COMPOSITE_LS', 'MOM_LF', 'TREND_or_RYUSD_LF')
GOLD_MOM_MONTHS = 12
GOLD_TREND_MONTHS = 10   # |composite| needed to trade; chosen walk-forward only
GOLD_V2_COT_HISTORY_START = '2003-01-01'
GOLD_V2_TTL_H = 24
GOLD_LIVE_MODEL_FILE = 'gold_bias_live.json'          # in data/: records which model version is live and why
GOLD_LIVE_MODEL_WRITE_PATH = (DATA_HOME / 'data' / GOLD_LIVE_MODEL_FILE) if DATA_HOME != ROOT else (ROOT / 'data' / GOLD_LIVE_MODEL_FILE)


def live_model_paths():
    """Return (writable_path, bundled_fallback_path) for gold_bias_live.json."""
    return GOLD_LIVE_MODEL_WRITE_PATH, ROOT / 'data' / GOLD_LIVE_MODEL_FILE
GOLD_DAILY_URL = 'https://query1.finance.yahoo.com/v8/finance/chart/GC%3DF?period1=946684800&period2={now}&interval=1d'   # explicit period: range=max silently downsamples
GOLD_DAILY_TTL_H = 24

# ---- logging (scripts/log_util.py) ----
LOG_DIR = LOCAL_DIR / 'logs'
LOG_FILE = LOG_DIR / 'python.log'
from .log_util import DEFAULT_BACKUPS as LOG_BACKUPS, DEFAULT_MAX_BYTES as LOG_MAX_BYTES  # noqa: E402
LOG_LEVEL = os.environ.get('MACRO_TERMINAL_LOG_LEVEL', 'INFO')
from . import log_util as _log_util  # noqa: E402
_log_util.DEFAULT_LOG_FILE = LOG_FILE      # install() without a log_file falls back to this
if os.environ.get('MACRO_TERMINAL_NO_FILE_LOG') != '1':
    _log_util.install(log_file=LOG_FILE, level=LOG_LEVEL, max_bytes=LOG_MAX_BYTES, backups=LOG_BACKUPS)

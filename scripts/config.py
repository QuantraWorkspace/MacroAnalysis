"""Central configuration: project paths, source URLs, request headers and timeouts.

Secrets never live here. API keys are read from the environment or the git-ignored
project .env by forecast.config(); nothing in this module is a credential.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCAL_DIR = ROOT / '.local'
CALENDAR_DIR = LOCAL_DIR / 'calendar'
CACHE_DIR = LOCAL_DIR / 'cache'
ANALYTICS_DIR = LOCAL_DIR / 'analytics'
WORKSPACE_DIR = LOCAL_DIR / 'workspace'
UI_DIR = ROOT / 'electron' / 'ui'
ENV_FILE = ROOT / '.env'

# Free, keyless sources.
FRED_CSV_URL = 'https://fred.stlouisfed.org/graph/fredgraph.csv?id={}'
FRED_SERIES_URL = 'https://fred.stlouisfed.org/series/{}'
XAUS_CHART_URL = 'https://xaus.com/api/v1/chart?'
FOMC_URL = 'https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm'
FF_FEED_URL = 'https://nfs.faireconomy.media/ff_calendar_thisweek.json'
FF_SOURCE_URL = 'https://www.forexfactory.com/calendar'

# User agents. FRED stalls on browser-like agents; some central bank pages require one.
UA_KAIROS = 'Mozilla/5.0 (Kairos Macro Terminal)'
UA_BROWSER = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36'

# Network timeouts (seconds) and response size cap.
TIMEOUT_DEFAULT = 20
TIMEOUT_FRED = 35
TIMEOUT_GOLD = 15
MAX_RESPONSE_BYTES = 8_000_000

# Cache freshness (hours) for the standalone feed scripts.
EVENT_REACTIONS_TTL_H = 12
FX_SCORECARDS_TTL_H = 6

# Local dashboard server (browser mode). Loopback only.
SERVER_HOST = '127.0.0.1'
SERVER_PORT = 8765
LOOPBACK_NAMES = ('127.0.0.1', 'localhost')

# Intelligent Engine (Gemini). The key comes only from the environment or .env.
GEMINI_GENERATE_URL = 'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent'
TIMEOUT_GEMINI = 60
GEMINI_RETRY_429_S = 2.0

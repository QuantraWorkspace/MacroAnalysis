"""Single source of truth for FRED series IDs used in model and analytics code.

Descriptive tables (config.MARKET_*/GOLD_DRIVERS, live_data.FRED_SERIES, indicators.SERIES, market_context.SERIES)
still carry their own rows; code that fetches or indexes a series by ID must use these names.
"""

REAL_YIELD_10Y = 'DFII10'      # 10y TIPS real yield, daily
BROAD_USD = 'DTWEXBGS'         # broad trade-weighted dollar, daily
BREAKEVEN_10Y = 'T10YIE'       # 10y breakeven inflation, daily
VIX = 'VIXCLS'                 # CBOE VIX close, daily
FED_ASSETS = 'WALCL'           # Fed total assets, $m, weekly (Wednesday)
TGA = 'WTREGEN'                # Treasury General Account, $m, weekly
REVERSE_REPO = 'RRPONTSYD'     # ON reverse repo, $bn, daily
SP500 = 'SP500'

GOLD_V2_INPUTS = (REAL_YIELD_10Y, BROAD_USD, BREAKEVEN_10Y, VIX, FED_ASSETS, TGA, REVERSE_REPO)
NET_LIQUIDITY_INPUTS = (FED_ASSETS, TGA, REVERSE_REPO)

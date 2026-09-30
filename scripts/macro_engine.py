"""Macro Engine: Quantitative scoring, Regime Classification, Exogenous FX models, and Kelly Risk Management.
Translates institutional workbooks (Endogenous USD, Exogenous AUD/USD, Kelly Criterion) into automated algorithms.
"""
import math
from datetime import date

def clamp(v, low=-10.0, high=10.0):
    return max(low, min(high, v))

def compute_endogenous_score(series_data, cutoff_str):
    """
    Computes endogenous score (-100 to +100) and indicator breakdown for a given cutoff.
    Replicates Endogenous_Driver_Analysis - USD.xlsx methodology.
    """
    series_map = {s['id']: s for s in series_data}

    def get_latest_pair(sid):
        s = series_map.get(sid)
        if not s or not s.get('points'):
            return None, None, None
        pts = [p for p in s['points'] if p[0][:7] <= cutoff_str]
        if not pts:
            return None, None, None
        curr = pts[-1][1]
        prev = pts[-2][1] if len(pts) > 1 else curr
        dt = pts[-1][0]
        return curr, prev, dt

    indicators = []

    # 1. Growth Group (Weight: 25%)
    # ISM Manufacturing
    ism_v, ism_p, ism_d = get_latest_pair('ism')
    if ism_v is not None:
        mom = ism_v - ism_p
        score = clamp((ism_v - 50.0) * 1.5 + (1.0 if mom >= 0 else -1.0))
        state = "Above 50 & expanding" if ism_v >= 50 else "Below 50 (contraction)"
        comment = f"Manufacturing PMI at {ism_v:.1f} ({mom:+.1f} MoM). {'Expansionary tailwind' if ism_v>=50 else 'Contractionary drag'}."
        indicators.append({
            'id': 'ism', 'group': 'Growth', 'name': 'Manufacturing PMI',
            'value': ism_v, 'prev': ism_p, 'date': ism_d, 'score': round(score, 1),
            'state': state, 'comment': comment, 'unit': 'index'
        })

    # Services PMI
    srv_v, srv_p, srv_d = get_latest_pair('services')
    if srv_v is not None:
        mom = srv_v - srv_p
        score = clamp((srv_v - 50.0) * 1.5 + (1.0 if mom >= 0 else -1.0))
        state = "Above 50 & robust" if srv_v >= 50 else "Below 50 (contraction)"
        comment = f"Services PMI at {srv_v:.1f} ({mom:+.1f} MoM). Accounts for >70% of US GDP."
        indicators.append({
            'id': 'services', 'group': 'Growth', 'name': 'Services PMI',
            'value': srv_v, 'prev': srv_p, 'date': srv_d, 'score': round(score, 1),
            'state': state, 'comment': comment, 'unit': 'index'
        })

    # Consumer Sentiment
    sent_v, sent_p, sent_d = get_latest_pair('sentiment')
    if sent_v is not None:
        score = clamp((sent_v - 75.0) / 2.5)
        state = "Depressed sentiment" if sent_v < 65 else ("Neutral" if sent_v < 85 else "Optimistic")
        comment = f"UMCSI at {sent_v:.1f}. Consumer confidence remains subdued relative to historical 80+ benchmark."
        indicators.append({
            'id': 'sentiment', 'group': 'Growth', 'name': 'Consumer Sentiment',
            'value': sent_v, 'prev': sent_p, 'date': sent_d, 'score': round(score, 1),
            'state': state, 'comment': comment, 'unit': 'index'
        })

    # Building Permits
    perm_v, perm_p, perm_d = get_latest_pair('permits')
    if perm_v is not None:
        score = clamp((perm_v - 1500.0) / 45.0)
        state = "Housing expansion" if perm_v >= 1550 else ("Stable housing" if perm_v >= 1400 else "Housing slowdown")
        comment = f"Building permits at {perm_v:.0f}k annualized. Housing is a leading long-cycle driver."
        indicators.append({
            'id': 'permits', 'group': 'Growth', 'name': 'Building Permits',
            'value': perm_v, 'prev': perm_p, 'date': perm_d, 'score': round(score, 1),
            'state': state, 'comment': comment, 'unit': 'k units'
        })

    # Real GDP
    gdp_v, gdp_p, gdp_d = get_latest_pair('gdp')
    if gdp_v is not None:
        score = clamp((gdp_v - 2.0) * 3.0)
        state = "Above trend growth" if gdp_v >= 2.5 else ("Near trend" if gdp_v >= 1.5 else "Sub-trend growth")
        comment = f"Real GDP growth at {gdp_v:.1f}% annualized vs 2.0% historical potential."
        indicators.append({
            'id': 'gdp', 'group': 'Growth', 'name': 'Real GDP Growth',
            'value': gdp_v, 'prev': gdp_p, 'date': gdp_d, 'score': round(score, 1),
            'state': state, 'comment': comment, 'unit': '% ann.'
        })

    # 2. Inflation Group (Weight: 35%)
    cpi_v, cpi_p, cpi_d = get_latest_pair('cpi')
    if cpi_v is not None:
        score = clamp((cpi_v - 2.0) * 2.5)
        state = "Extreme inflation (>4%)" if cpi_v >= 4.0 else ("Elevated (2.5-4%)" if cpi_v >= 2.5 else "Target zone")
        comment = f"Headline CPI at {cpi_v:.2f}% YoY. Above the Fed's 2.0% target."
        indicators.append({
            'id': 'cpi', 'group': 'Inflation', 'name': 'Headline CPI',
            'value': cpi_v, 'prev': cpi_p, 'date': cpi_d, 'score': round(score, 1),
            'state': state, 'comment': comment, 'unit': '% YoY'
        })

    core_cpi_v, core_cpi_p, core_cpi_d = get_latest_pair('core_cpi')
    if core_cpi_v is not None:
        score = clamp((core_cpi_v - 2.0) * 3.0)
        state = "Core sticky" if core_cpi_v >= 3.0 else ("Moderate" if core_cpi_v >= 2.3 else "Contained")
        comment = f"Core CPI (ex-food/energy) at {core_cpi_v:.2f}% YoY. Key measure for policy persistence."
        indicators.append({
            'id': 'core_cpi', 'group': 'Inflation', 'name': 'Core CPI',
            'value': core_cpi_v, 'prev': core_cpi_p, 'date': core_cpi_d, 'score': round(score, 1),
            'state': state, 'comment': comment, 'unit': '% YoY'
        })

    ppi_v, ppi_p, ppi_d = get_latest_pair('ppi')
    if ppi_v is not None:
        score = clamp((ppi_v - 2.0) * 1.8)
        state = "High upstream pipeline" if ppi_v >= 5.0 else ("Moderate" if ppi_v >= 2.5 else "Subdued")
        comment = f"Finished Goods PPI at {ppi_v:.2f}% YoY. Upstream price pressure feeding into consumer prices."
        indicators.append({
            'id': 'ppi', 'group': 'Inflation', 'name': 'Producer Prices (PPI)',
            'value': ppi_v, 'prev': ppi_p, 'date': ppi_d, 'score': round(score, 1),
            'state': state, 'comment': comment, 'unit': '% YoY'
        })

    core_ppi_v, core_ppi_p, core_ppi_d = get_latest_pair('core_ppi')
    if core_ppi_v is not None:
        score = clamp((core_ppi_v - 2.0) * 2.5)
        state = "Core pipeline sticky" if core_ppi_v >= 3.5 else "Contained pipeline"
        comment = f"Core PPI at {core_ppi_v:.2f}% YoY."
        indicators.append({
            'id': 'core_ppi', 'group': 'Inflation', 'name': 'Core PPI',
            'value': core_ppi_v, 'prev': core_ppi_p, 'date': core_ppi_d, 'score': round(score, 1),
            'state': state, 'comment': comment, 'unit': '% YoY'
        })

    # 3. Employment Group (Weight: 20%)
    jobs_v, jobs_p, jobs_d = get_latest_pair('jobs')
    if jobs_v is not None:
        score = clamp((jobs_v - 110.0) / 15.0)
        state = "Strong job creation (>150k)" if jobs_v >= 150 else ("Adequate (100-150k)" if jobs_v >= 100 else "Labor cooling (<100k)")
        comment = f"Monthly payroll change of {jobs_v:+.0f}k jobs. Breakeven replacement is ~100k-120k."
        indicators.append({
            'id': 'jobs', 'group': 'Employment', 'name': 'Monthly Payroll Change',
            'value': jobs_v, 'prev': jobs_p, 'date': jobs_d, 'score': round(score, 1),
            'state': state, 'comment': comment, 'unit': 'k jobs'
        })

    # 4. Monetary Conditions Group (Weight: 20%)
    m2_v, m2_p, m2_d = get_latest_pair('m2')
    if m2_v is not None:
        score = clamp((m2_v - 4.5) * 1.6)
        state = "Rapid liquidity expansion" if m2_v >= 7.0 else ("Healthy expansion" if m2_v >= 4.0 else "Liquidity contraction")
        comment = f"M2 money supply growing at {m2_v:.2f}% YoY."
        indicators.append({
            'id': 'm2', 'group': 'Monetary', 'name': 'M2 Money Supply',
            'value': m2_v, 'prev': m2_p, 'date': m2_d, 'score': round(score, 1),
            'state': state, 'comment': comment, 'unit': '% YoY'
        })

    ff_v, ff_p, ff_d = get_latest_pair('fedfunds')
    if ff_v is not None:
        score = clamp((ff_v - 2.25) * 2.2)
        state = "Restrictive policy (>3%)" if ff_v >= 3.0 else ("Neutral (2-3%)" if ff_v >= 2.0 else "Accommodative (<2%)")
        comment = f"Effective Fed Funds Rate at {ff_v:.2f}%. Benchmark policy setting."
        indicators.append({
            'id': 'fedfunds', 'group': 'Monetary', 'name': 'Fed Funds Rate',
            'value': ff_v, 'prev': ff_p, 'date': ff_d, 'score': round(score, 1),
            'state': state, 'comment': comment, 'unit': '%'
        })

    t10_v, t10_p, t10_d = get_latest_pair('treasury')
    if t10_v is not None:
        score = clamp((t10_v - 2.5) * 2.4)
        state = "High long yields (>4%)" if t10_v >= 4.0 else ("Normal (2.5-4%)" if t10_v >= 2.5 else "Low yields")
        comment = f"10-Year Treasury Yield at {t10_v:.2f}%. Benchmark global cost of capital."
        indicators.append({
            'id': 'treasury', 'group': 'Monetary', 'name': '10Y Treasury Yield',
            'value': t10_v, 'prev': t10_p, 'date': t10_d, 'score': round(score, 1),
            'state': state, 'comment': comment, 'unit': '%'
        })

    fedassets_v, fedassets_p, fedassets_d = get_latest_pair('fedassets')
    if fedassets_v is not None:
        # Balance sheet level / change
        score = clamp((7.5 - fedassets_v) * 2.5)  # QT (declining assets) is restrictive/hawkish (+)
        state = "Quantitative Tightening (QT)" if fedassets_v < 7.5 else "Expanded Balance Sheet"
        comment = f"Fed total assets at ${fedassets_v:.2f}T. QT runoff tightens financial liquidity."
        indicators.append({
            'id': 'fedassets', 'group': 'Monetary', 'name': 'Federal Reserve Assets',
            'value': fedassets_v, 'prev': fedassets_p, 'date': fedassets_d, 'score': round(score, 1),
            'state': state, 'comment': comment, 'unit': '$ trillion'
        })

    # Group Scores
    growth_list = [i['score'] for i in indicators if i['group'] == 'Growth']
    inflation_list = [i['score'] for i in indicators if i['group'] == 'Inflation']
    emp_list = [i['score'] for i in indicators if i['group'] == 'Employment']
    mon_list = [i['score'] for i in indicators if i['group'] == 'Monetary']

    growth_score = sum(growth_list) / len(growth_list) if growth_list else 0.0
    inflation_score = sum(inflation_list) / len(inflation_list) if inflation_list else 0.0
    emp_score = sum(emp_list) / len(emp_list) if emp_list else 0.0
    mon_score = sum(mon_list) / len(mon_list) if mon_list else 0.0

    # Net composite score (-100 to +100 scale)
    net_score = (growth_score * 0.25 + inflation_score * 0.35 + emp_score * 0.20 + mon_score * 0.20) * 10.0

    # Qualitative Stance
    if net_score >= 45:
        stance = "AGGRESSIVELY HAWKISH / VERY STRONG USD"
        stance_desc = "High inflation pressure combined with restrictive policy and resilient labor provides major tailwind for the US Dollar."
    elif net_score >= 15:
        stance = "MODERATELY HAWKISH / USD BULLISH"
        stance_desc = "Persistent inflation and elevated yields maintain attractive USD carry advantage against G10 peers."
    elif net_score >= -15:
        stance = "NEUTRAL / BALANCED MACRO"
        stance_desc = "Macro drivers are evenly balanced; range-bound trading conditions predominate."
    elif net_score >= -45:
        stance = "MODERATELY DOVISH / USD BEARISH"
        stance_desc = "Cooling growth and easing price pressures point toward Fed easing and USD softening."
    else:
        stance = "AGGRESSIVELY DOVISH / VERY WEAK USD"
        stance_desc = "Severe growth contraction and disinflation necessitate rapid policy rate cuts."

    return {
        'cutoff': cutoff_str,
        'net_score': round(net_score, 1),
        'stance': stance,
        'stance_desc': stance_desc,
        'group_scores': {
            'growth': round(growth_score, 2),
            'inflation': round(inflation_score, 2),
            'employment': round(emp_score, 2),
            'monetary': round(mon_score, 2)
        },
        'indicators': indicators
    }

def compute_macro_regime(series_data, cutoff_str):
    """
    Computes 4-Quadrant Macro Regime (Growth vs Inflation) and historical 3M/6M trail.
    """
    def month_shift(iso_str, n):
        y, m = int(iso_str[:4]), int(iso_str[5:7])
        ordinal = y * 12 + m - 1 + n
        return f"{ordinal // 12:04d}-{ordinal % 12 + 1:02d}"

    cutoffs = [month_shift(cutoff_str, -6), month_shift(cutoff_str, -3), cutoff_str]
    trail = []

    for c in cutoffs:
        endo = compute_endogenous_score(series_data, c)
        gx = endo['group_scores']['growth']
        iy = endo['group_scores']['inflation']
        trail.append({'cutoff': c, 'growth': gx, 'inflation': iy})

    curr = trail[-1]
    gx, iy = curr['growth'], curr['inflation']

    if gx >= 0 and iy >= 0:
        regime_id = 'reflation'
        regime_name = 'Reflation / Economic Boom'
        regime_desc = 'Both growth momentum and inflation pressures are expanding simultaneously.'
        playbook = {
            'fx': 'Bearish USD vs pro-cyclicals (Long AUD, Long CAD, Short USD, Short JPY).',
            'fixed_income': 'Underweight duration (Yields rising), Bear Steepener on 2s10s curve.',
            'equities': 'Overweight Cyclicals, Industrials, Financials, Small-caps (Value > Growth).',
            'commodities': 'Strongly Bullish Commodities (Crude Oil, Copper, Industrial Metals).'
        }
    elif gx < 0 and iy >= 0:
        regime_id = 'stagflation'
        regime_name = 'Stagflation / Late-Cycle Inflation'
        regime_desc = 'Growth is cooling below potential while inflation remains sticky above target.'
        playbook = {
            'fx': 'Bullish USD (Yield advantage + safe haven liquidity), Short low-carry FX (JPY, CHF, EUR).',
            'fixed_income': 'Underweight long bonds (10Y/30Y), Bear Flattener; cash is king.',
            'equities': 'Defensive posture: Healthcare, Consumer Staples, Energy; underweight high-multiple tech.',
            'commodities': 'Bullish Energy (Crude, Natural Gas); Gold outperforms as real-rate stagflation hedge.'
        }
    elif gx < 0 and iy < 0:
        regime_id = 'deflation'
        regime_name = 'Deflation / Contraction'
        regime_desc = 'Both growth and inflation are decelerating; recessionary forces predominate.'
        playbook = {
            'fx': 'Bullish Safe Havens (Long JPY, Long CHF, Long USD defensively), Short Commodity FX (AUD, NZD).',
            'fixed_income': 'Strongly Bullish Long Duration Treasuries (Buy 10Y/30Y Bonds), Bull Steepener.',
            'equities': 'Underweight Equities; Quality balance sheets and dividend aristocrats only.',
            'commodities': 'Bearish Industrial Commodities (Sell Copper, Crude); Gold favored on rate cuts.'
        }
    else:  # gx >= 0 and iy < 0
        regime_id = 'goldilocks'
        regime_name = 'Goldilocks / Disinflationary Expansion'
        regime_desc = 'Healthy growth expansion accompanied by falling or contained inflation.'
        playbook = {
            'fx': 'Mildly Soft USD, Strong Risk-On FX (Long AUD/USD, Long EUR/USD, Carry trades thrive).',
            'fixed_income': 'Neutral / Bull Flattener; stable yields provide attractive coupon returns.',
            'equities': 'Strongly Bullish Equities, Mega-cap Tech, Nasdaq, Growth stocks outperform.',
            'commodities': 'Selective: Moderate copper/materials, subdued gold and energy.'
        }

    return {
        'regime_id': regime_id,
        'regime_name': regime_name,
        'regime_desc': regime_desc,
        'coordinates': {'growth': gx, 'inflation': iy},
        'trail': trail,
        'playbook': playbook
    }

def compute_exogenous_pairs(series_data, cutoff_str):
    """
    Computes Exogenous Cross-Border Driver Scorecards for AUD/USD, EUR/USD, and USD/JPY.
    Replicates Video 34 & 35 methodologies.
    """
    endo = compute_endogenous_score(series_data, cutoff_str)
    us_growth = endo['group_scores']['growth']
    us_t10 = next((i['value'] for i in endo['indicators'] if i['id'] == 'treasury'), 4.68)
    us_ff = next((i['value'] for i in endo['indicators'] if i['id'] == 'fedfunds'), 3.63)
    us_gdp = next((i['value'] for i in endo['indicators'] if i['id'] == 'gdp'), 1.5)

    # Pair 1: AUD/USD
    # Australia approx metrics: GDP ~1.1%, Cash Rate ~4.10%, 10Y ~4.22%
    au_gdp = 1.10
    au_t10 = 4.22
    gdp_diff = au_gdp - us_gdp  # Negative favors USD
    yield_diff = au_t10 - us_t10  # Negative favors USD
    tot_score = -2.5  # Subdued China demand / Iron ore moderation
    aud_usd_score = round(clamp((gdp_diff * 4.0) + (yield_diff * 6.0) + (tot_score * 0.8), -10, 10) * 10, 1)

    # Pair 2: EUR/USD
    # Eurozone: GDP ~0.5%, ECB Rate ~3.00%, German 10Y ~2.40%
    eu_gdp = 0.50
    eu_t10 = 2.40
    eu_rate = 3.00
    eu_gdp_diff = eu_gdp - us_gdp
    eu_rate_diff = eu_rate - us_ff
    eu_yield_diff = eu_t10 - us_t10
    eur_usd_score = round(clamp((eu_gdp_diff * 3.5) + (eu_rate_diff * 5.0) + (eu_yield_diff * 3.0), -10, 10) * 10, 1)

    # Pair 3: USD/JPY
    # Japan: 10Y ~1.05%, BOJ Policy ~0.25%
    jp_t10 = 1.05
    us_jp_yield_diff = us_t10 - jp_t10  # Massive positive carry for USD
    usd_jpy_score = round(clamp((us_jp_yield_diff - 1.5) * 3.0, -10, 10) * 10, 1)

    return [
        {
            'pair': 'AUD/USD',
            'name': 'Australian Dollar vs US Dollar',
            'proxy': 'Global Growth & Commodity Terms of Trade Proxy',
            'net_score': aud_usd_score,
            'bias': 'BEARISH AUD/USD' if aud_usd_score < -15 else ('BULLISH AUD/USD' if aud_usd_score > 15 else 'NEUTRAL'),
            'confidence': f"{abs(aud_usd_score):.0f}%",
            'drivers': [
                {'name': 'Relative GDP Growth', 'au': f"{au_gdp:.2f}%", 'us': f"{us_gdp:.2f}%", 'spread': f"{gdp_diff:+.2f}%", 'favors': 'USD' if gdp_diff < 0 else 'AUD'},
                {'name': '10Y Yield Spread (Carry)', 'au': f"{au_t10:.2f}%", 'us': f"{us_t10:.2f}%", 'spread': f"{yield_diff*100:+.0f} bps", 'favors': 'USD' if yield_diff < 0 else 'AUD'},
                {'name': 'Terms of Trade (Iron Ore/Coal)', 'status': 'Moderating China demand', 'favors': 'USD'}
            ],
            'thesis': f"US yield advantage of {abs(yield_diff*100):.0f} bps and resilient US domestic growth favor USD over AUD."
        },
        {
            'pair': 'EUR/USD',
            'name': 'Euro vs US Dollar',
            'proxy': 'Central Bank Divergence & Relative Growth Proxy',
            'net_score': eur_usd_score,
            'bias': 'BEARISH EUR/USD' if eur_usd_score < -15 else ('BULLISH EUR/USD' if eur_usd_score > 15 else 'NEUTRAL'),
            'confidence': f"{abs(eur_usd_score):.0f}%",
            'drivers': [
                {'name': 'Policy Rate Differential', 'eu': f"{eu_rate:.2f}%", 'us': f"{us_ff:.2f}%", 'spread': f"{eu_rate_diff*100:+.0f} bps", 'favors': 'USD'},
                {'name': 'Relative GDP Growth', 'eu': f"{eu_gdp:.2f}%", 'us': f"{us_gdp:.2f}%", 'spread': f"{eu_gdp_diff:+.2f}%", 'favors': 'USD'},
                {'name': '10Y Yield Differential', 'eu': f"{eu_t10:.2f}%", 'us': f"{us_t10:.2f}%", 'spread': f"{eu_yield_diff*100:+.0f} bps", 'favors': 'USD'}
            ],
            'thesis': f"The Fed's policy rate is {abs(eu_rate_diff*100):.0f} bps higher than the ECB, creating strong structural dollar carry demand."
        },
        {
            'pair': 'USD/JPY',
            'name': 'US Dollar vs Japanese Yen',
            'proxy': 'Pure Yield Differential & Carry Trade Proxy',
            'net_score': usd_jpy_score,
            'bias': 'BULLISH USD/JPY' if usd_jpy_score > 15 else ('BEARISH USD/JPY' if usd_jpy_score < -15 else 'NEUTRAL'),
            'confidence': f"{abs(usd_jpy_score):.0f}%",
            'drivers': [
                {'name': '10Y Yield Spread', 'jp': f"{jp_t10:.2f}%", 'us': f"{us_t10:.2f}%", 'spread': f"{us_jp_yield_diff*100:+.0f} bps", 'favors': 'USD'},
                {'name': 'Carry Incentive', 'status': 'Substantial positive carry to Long USD/JPY', 'favors': 'USD'},
                {'name': 'Intervention Risk', 'status': 'Elevated if pair accelerates past 160.00', 'favors': 'JPY Risk'}
            ],
            'thesis': f"A massive +{us_jp_yield_diff*100:.0f} bps yield spread drives persistent JPY funding into USD assets, tempered only by MoF intervention threats."
        },
        {
            'pair': 'GBP/USD',
            'name': 'British Pound vs US Dollar',
            'proxy': 'Front-End Carry Premium vs UK Structural Growth Inertia',
            'net_score': -28.0,
            'bias': 'BEARISH GBP/USD',
            'confidence': '28%',
            'drivers': [
                {'name': 'Policy Rate Spread', 'foreign': 'BoE: 4.75%', 'us': f"Fed: {us_ff:.2f}%", 'spread': f"+{(4.75 - us_ff)*100:+.0f} bps", 'favors': 'GBP'},
                {'name': '10Y Gilt vs Treasury Spread', 'foreign': 'Gilt: 4.15%', 'us': f"US 10Y: {us_t10:.2f}%", 'spread': f"{(4.15 - us_t10)*100:+.0f} bps", 'favors': 'USD'},
                {'name': 'Relative GDP Growth', 'foreign': 'UK: 0.70%', 'us': f"US: {us_gdp:.2f}%", 'spread': f"{0.70 - us_gdp:+.2f}%", 'favors': 'USD'},
                {'name': 'Fiscal Headroom & Debt', 'foreign': 'UK Debt ~100% GDP', 'us': 'Dollar Reserve Monopoly', 'spread': 'Fiscal Friction', 'favors': 'USD'}
            ],
            'thesis': f"Although the Bank of England maintains a +{(4.75 - us_ff)*100:.0f} bps short-term policy rate premium over the Fed, UK economic stagnation (0.7% vs {us_gdp:.1f}% US) and a +{abs((4.15 - us_t10)*100):.0f} bps US 10Y Treasury yield advantage sustain fundamental downside pressure on GBP/USD."
        },
        {
            'pair': 'XAU/USD',
            'name': 'Gold vs US Dollar',
            'proxy': 'Real Yield Opportunity Cost vs Sovereign Debasement Hedge',
            'net_score': round(max(-100.0, min(100.0, -45.0 - (max(1.8, us_t10 - 2.4) - 2.0) * 20.0 - 25.0 - 15.0 + 20.0)), 1),
            'bias': 'BEARISH XAU/USD (LIQUIDATION PRESSURE)',
            'confidence': '65%',
            'drivers': [
                {'name': 'US 10Y Real Yield (TIPS)', 'foreign': 'Zero Nominal Yield', 'us': f"US TIPS: ~+{max(1.8, us_t10 - 2.4):.2f}%", 'spread': 'Severe Real Rate Drag', 'favors': 'USD'},
                {'name': 'Front-End Real Financing Carry', 'foreign': 'Negative Carrying Friction', 'us': f"Real Cash: +{us_ff - 2.9:.2f}%", 'spread': 'Punitive Carrying Cost', 'favors': 'USD'},
                {'name': 'Inflation Momentum & Disinflation', 'foreign': 'Disinflationary Unwind', 'us': 'CPI Cooling Towards Target', 'spread': 'Hedge Demand Collapsing', 'favors': 'USD'},
                {'name': 'Central Bank Bid & US Debt', 'foreign': 'Official Bid (>1,000t/yr)', 'us': 'US Debt > $35T (120% GDP)', 'spread': 'Cyclical Rates Override Floor', 'favors': 'Neutral'}
            ],
            'thesis': f"Heavy macroeconomic selling pressure on Gold (XAU/USD): Surging US 10Y real TIPS yields (~+{max(1.8, us_t10 - 2.4):.2f}%) and high front-end cash rates create severe opportunity carry costs against zero-yielding bullion. While structural central bank buying and $35T US debt provide a secular floor, cyclical real rate tightening and cooling inflation are driving institutional liquidation in Gold."
        }
    ]

def compute_kelly_sizing(account_balance, win_rate, reward_to_risk, stop_loss_pips=50, pip_value=10.0):
    """
    Implements Video 18 - Kelly Criterion with reverse causality.
    """
    w = max(0.01, min(0.99, win_rate))
    r = max(0.1, reward_to_risk)
    
    full_kelly = w - ((1.0 - w) / r)
    half_kelly = full_kelly * 0.5
    quarter_kelly = full_kelly * 0.25
    
    breakeven_w = 1.0 / (1.0 + r)
    expectancy_r = (w * r) - (1.0 - w)
    
    # Safe allocation
    safe_fraction = max(0.0, half_kelly)
    risk_dollars = account_balance * safe_fraction
    
    # Lot sizing for FX standard lots ($10/pip for 1.0 lot)
    dollars_per_pip_risk = risk_dollars / max(1, stop_loss_pips)
    lots = dollars_per_pip_risk / pip_value if pip_value > 0 else 0
    max_concurrent = math.floor(1.0 / safe_fraction) if safe_fraction > 0.01 else 1
    
    return {
        'account_balance': account_balance,
        'win_rate': round(w * 100, 1),
        'reward_to_risk': round(r, 2),
        'full_kelly_pct': round(full_kelly * 100, 2),
        'half_kelly_pct': round(half_kelly * 100, 2),
        'quarter_kelly_pct': round(quarter_kelly * 100, 2),
        'breakeven_win_rate': round(breakeven_w * 100, 1),
        'expectancy_r': round(expectancy_r, 2),
        'recommended_risk_pct': round(safe_fraction * 100, 2),
        'risk_dollars': round(risk_dollars, 2),
        'stop_loss_pips': stop_loss_pips,
        'recommended_lots': round(lots, 2),
        'max_concurrent_positions': min(20, max_concurrent)
    }

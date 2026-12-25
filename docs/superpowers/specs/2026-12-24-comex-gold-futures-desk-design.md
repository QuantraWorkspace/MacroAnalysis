# COMEX gold futures on the gold desk

Date: 2026-12-24

## Goal

Add a COMEX gold futures block to the XAU/USD desk so a trader can see the liquid contract, delayed last, settlement, volume, open interest, roll status, and the active month curve. The monthly long/cash call and the current hero price rule stay unchanged.

## Scope

Gold desk only. Copper, Treasuries, FX, crude, and equity index futures stay out of this pass. DXY is an ICE product and is not added.

## Data

- CME delayed quotes: `https://www.cmegroup.com/CmeWS/mvc/quotes/v2/437`
- CME daily settlements: `https://www.cmegroup.com/CmeWS/mvc/Settlements/Futures/Settlements/437/FUT?tradeDate=MM/DD/YYYY`
- Fetch with the app user agent, same as the existing ZQ settlement feed.
- Walk settlements back until a session has month rows. Empty holiday dates stay empty.
- Quotes are 10-minute delayed. Settlements carry their trade date.
- Cache the combined payload. If a live download fails, keep the last good snapshot and mark it stale.
- Never invent last, settle, volume, or open interest.

### Fields

Quotes, per listed month: contract code, expiration month, last, prior settle, volume, last trade date, front-month flag, update time.

Settlements, per listed month: month, settle, volume, open interest, change.

A dash or blank last price is unavailable, not zero.

### Liquid month and roll

The liquid month is the listed month with the highest open interest. If settlements are missing, use the month with the highest quote volume.

The nearest listed month is the quote marked front month when that flag is present. If that flag is missing, it is the first listed month whose last trade date is still ahead.

Roll is flagged when the liquid month is not the nearest listed month.

### Active curve

The curve lists months that have a last price, volume, or open interest. Months with no last, no volume, and no open interest stay off the table.

## UI

Keep the current hero: live chart first, otherwise the fresher of XAUS or Yahoo GC=F, with the source labelled.

Place the COMEX gold futures block after the monthly rule and macro direction.

Tiles for the liquid month:
- contract code and expiration month
- delayed last
- settlement
- volume
- open interest
- roll status

Curve table columns: month, last, settle, volume, open interest, last trade date.

Footer: COMEX gold futures, delayed quotes or daily settlements, and contract rolls are not spot XAU/USD moves.

## Failure

- Quotes fail: settlement tiles and curve still show. Delayed last stays unavailable.
- Settlements fail: delayed last and volume still show. Open interest stays unavailable. Liquid month falls back to highest quote volume.
- Both fail: the block says COMEX gold futures unavailable.
- The rest of the gold desk still loads.

## Unchanged

Hero price, 1d/1w/1m moves, monthly rule, macro direction, fair value, copper/gold, COT, liquidity, and daily decomposition stay on their current feeds.

## Tests

Parse frozen quote and settlement payloads. Pin liquid-month and roll selection. Pin the gold desk HTML for tiles, curve, stale snapshot, and unavailable gaps. No live network in unit tests.

Browser check: gold desk shows the COMEX block, hero price rule is unchanged, missing CME fields stay labelled unavailable.

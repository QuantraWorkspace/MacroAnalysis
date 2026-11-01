"""Read-only import of MetaTrader 4/5 account statements (HTML report or CSV) into the trade journal.

No broker credentials, no connection, no trading: the user saves a statement from the terminal and picks the file.
CLI (JSON on stdin {content, filename}): mt_import.py preview | import
Supported: MT4 "Detailed Statement" (Closed Transactions, Open Trades) and MT5 "Trade History Report" (Positions,
Open Positions), plus CSV with the same column names. Times are broker server time as written in the file.
Duplicates (same platform + ticket) are skipped.
"""
from html.parser import HTMLParser
import csv
import io
import json
import re
import sys

from config import IMPORT_MAX_ROWS, IMPORT_SYMBOL_ALIASES, IMPORT_TAG

SECTIONS = {'closed transactions': 'closed', 'positions': 'closed', 'open trades': 'open', 'open positions': 'open'}
STOP_SECTIONS = ('orders', 'deals', 'working orders', 'summary', 'results', 'pending orders')


class Rows(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows, self.row, self.cell = [], None, None

    def handle_starttag(self, tag, attrs):
        if tag == 'tr':
            self.row = []
        elif tag in ('td', 'th') and self.row is not None:
            self.cell = []
            span = int(dict(attrs).get('colspan') or 1)
            self.row.append(('', span))

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in ('td', 'th') and self.row is not None and self.cell is not None:
            text = ' '.join(''.join(self.cell).split())
            self.row[-1] = (text, self.row[-1][1])
            self.cell = None
        elif tag == 'tr' and self.row is not None:
            flat = []
            for text, span in self.row:
                flat.extend([text] + [''] * (span - 1) if span > 1 else [text])
            self.rows.append(flat)
            self.row = None


def table_rows(content, filename=''):
    if filename.lower().endswith('.csv') or ('<' not in content[:2000] and (',' in content[:500] or ';' in content[:500] or '\t' in content[:500])):
        dialect = csv.Sniffer().sniff(content[:2000], delimiters=',;\t')
        return [[c.strip() for c in r] for r in csv.reader(io.StringIO(content), dialect)]
    p = Rows()
    p.feed(content)
    return p.rows


def num(s):
    s = (s or '').replace(' ', '').replace('\u00a0', '')
    m = re.match(r'^-?\d+(?:\.\d+)?', s.split('/')[0])
    return float(m.group()) if m else None


def iso(t):
    m = re.match(r'(\d{4})[.\-/](\d{2})[.\-/](\d{2})[ T](\d{2}):(\d{2})(?::(\d{2}))?', t or '')
    return f'{m[1]}-{m[2]}-{m[3]}T{m[4]}:{m[5]}:{m[6] or "00"}' if m else None


def symbol(s):
    s = re.sub(r'[^A-Z]', '', (s or '').upper())
    for k, v in IMPORT_SYMBOL_ALIASES.items():
        if s.startswith(k) and not s.startswith('XAUUSD'):
            return v
    return s[:6] if len(s) >= 6 else s


def header_map(row):
    low = [c.lower().strip() for c in row]
    if 'type' not in low or not ({'item', 'symbol'} & set(low)):
        return None
    idx = {}
    for i, c in enumerate(low):
        c = c.replace(' / ', '/').replace(' ', '')
        key = {'ticket': 'ticket', 'position': 'ticket', 'order': 'ticket', 'item': 'symbol', 'symbol': 'symbol', 'type': 'type',
               'size': 'lots', 'volume': 'lots', 's/l': 'stop', 't/p': 'target', 'profit': 'profit', 'marketprice': 'close_price',
               'opentime': 'open_time', 'closetime': 'close_time', 'openprice': 'open_price', 'closeprice': 'close_price'}.get(c)
        if c in ('time', 'price'):
            first = f'open_{c}'
            key = first if first not in idx else f'close_{c}'
        if key and key not in idx:
            idx[key] = i
    return idx if {'symbol', 'type', 'lots'} <= set(idx) else None


def parse(content, filename=''):
    rows = table_rows(content, filename)
    platform = 'MT5' if re.search(r'Trade History Report|Positions', content[:20000]) and 'Closed Transactions' not in content else 'MT4'
    section, hdr, trades, skipped = None, None, [], 0
    for r in rows[:IMPORT_MAX_ROWS * 3]:
        cells = [c for c in r if c]
        if len(cells) == 1:
            name = cells[0].lower().rstrip(':')
            if name in SECTIONS:
                section, hdr = SECTIONS[name], None
            elif name.startswith(STOP_SECTIONS):
                section, hdr = None, None
            continue
        h = header_map(r)
        if h:
            hdr = h
            section = section or 'closed'
            continue
        if not hdr or not section:
            continue
        get = lambda k: r[hdr[k]] if k in hdr and hdr[k] < len(r) else ''  # noqa: E731
        typ = get('type').lower()
        if typ not in ('buy', 'sell'):
            if typ:
                skipped += 1
            continue
        t = dict(symbol=symbol(get('symbol')), direction='long' if typ == 'buy' else 'short', lots=num(get('lots')),
                 entry=num(get('open_price')), stop=num(get('stop')) or None, target=num(get('target')) or None,
                 openedAt=iso(get('open_time')), ticket=get('ticket'), brokerProfit=num(get('profit')))
        if section == 'closed':
            t.update(exit=num(get('close_price')), closedAt=iso(get('close_time')))
        if not t['lots'] or not t['entry'] or not t['openedAt']:
            skipped += 1
            continue
        trades.append(t)
        if len(trades) >= IMPORT_MAX_ROWS:
            break
    return dict(platform=platform, trades=trades, skipped=skipped)


def run(cmd, body, db_path=None):
    from journal import add, list_trades
    content = body.get('content') or ''
    if not content.strip():
        raise ValueError('The file is empty.')
    res = parse(content, body.get('filename') or '')
    existing = ' '.join((t.get('notes') or '') for t in list_trades(db_path)['trades'])
    new, dup, rows = [], 0, []
    for t in res['trades']:
        tag = f"{IMPORT_TAG} {res['platform']} #{t['ticket']}" if t['ticket'] else None
        if tag and tag in existing:
            dup += 1
            rows.append(dict(t, status='duplicate'))
            continue
        new.append((t, tag))
        rows.append(dict(t, status='new'))
    if cmd == 'import':
        for t, tag in new:
            row = {k: v for k, v in t.items() if k not in ('ticket', 'brokerProfit') and v is not None}
            row['notes'] = f"{tag or IMPORT_TAG + ' ' + res['platform']} (server time; broker P&L {t['brokerProfit']})"
            add(row, db_path)
    return dict(platform=res['platform'], found=len(res['trades']), new=len(new), duplicates=dup, skipped=res['skipped'],
                imported=len(new) if cmd == 'import' else 0, preview=rows[:50],
                note='Read-only file import: no broker login or connection. Times are broker server time.')


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'preview'
    try:
        if cmd not in ('preview', 'import'):
            raise ValueError('Unknown command.')
        print(json.dumps(run(cmd, json.loads(sys.stdin.read() or '{}'))))
    except ValueError as e:
        print(json.dumps(dict(error=str(e))))

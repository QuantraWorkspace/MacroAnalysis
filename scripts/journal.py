"""Trade journal in the local SQLite database (table trade_journal). Paper/real trades are user-entered.

CLI (JSON on stdin for writes):  journal.py list | add | update | close | delete
P&L is in the pair's quote currency (USD for XAUUSD and xxxUSD pairs).
"""
from datetime import datetime, timezone
import json
import secrets
import sys

from config import JOURNAL_DEFAULT_CONTRACT

FX_CONTRACT = 100_000.0
FIELDS = ('symbol', 'direction', 'lots', 'entry', 'stop', 'target', 'exit', 'openedAt', 'closedAt', 'notes', 'biasAtEntry', 'status')

SCHEMA = """CREATE TABLE IF NOT EXISTS trade_journal (
  id TEXT PRIMARY KEY, symbol TEXT NOT NULL, direction TEXT NOT NULL, lots REAL NOT NULL, entry REAL NOT NULL,
  stop REAL, target REAL, exit REAL, openedAt TEXT NOT NULL, closedAt TEXT, notes TEXT, biasAtEntry TEXT,
  status TEXT NOT NULL DEFAULT 'open', updatedAt TEXT NOT NULL)"""


def conn(db_path=None):
    from database import get_connection
    c = get_connection(db_path)
    c.execute(SCHEMA)
    return c


def contract_size(symbol):
    return JOURNAL_DEFAULT_CONTRACT.get(symbol.upper(), FX_CONTRACT)


def pnl(t):
    if t.get('exit') is None:
        return None
    sign = 1 if t['direction'] == 'long' else -1
    return round((t['exit'] - t['entry']) * sign * t['lots'] * contract_size(t['symbol']), 2)


def validate(t, partial=False):
    out = {}
    for k in FIELDS:
        if k in t:
            out[k] = t[k]
    if not partial:
        for k in ('symbol', 'direction', 'lots', 'entry'):
            if out.get(k) in (None, ''):
                raise ValueError(f'{k} is required.')
    if 'direction' in out and out['direction'] not in ('long', 'short'):
        raise ValueError('direction must be long or short.')
    for k in ('lots', 'entry', 'stop', 'target', 'exit'):
        if out.get(k) not in (None, ''):
            try:
                out[k] = float(out[k])
            except (TypeError, ValueError):
                raise ValueError(f'{k} must be a number.') from None
            if k == 'lots' and out[k] <= 0:
                raise ValueError('lots must be positive.')
        elif k in out:
            out[k] = None
    if 'symbol' in out:
        out['symbol'] = str(out['symbol']).upper().replace('/', '')[:10]
    if 'biasAtEntry' in out and not isinstance(out['biasAtEntry'], str):
        out['biasAtEntry'] = json.dumps(out['biasAtEntry'])[:2000]
    return out


def _now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def list_trades(db_path=None):
    with conn(db_path) as c:
        rows = [dict(r) for r in c.execute('SELECT id, symbol, direction, lots, entry, stop, target, exit, openedAt, closedAt, notes, biasAtEntry, status FROM trade_journal ORDER BY openedAt DESC')]
    for r in rows:
        r['pnl'] = pnl(r)
        try:
            r['biasAtEntry'] = json.loads(r['biasAtEntry']) if r['biasAtEntry'] else None
        except ValueError:
            pass
    closed = [r for r in rows if r['status'] == 'closed' and r['pnl'] is not None]
    wins = [r for r in closed if r['pnl'] > 0]
    stats = dict(open=sum(r['status'] == 'open' for r in rows), closed=len(closed), wins=len(wins),
                 winRate=round(len(wins) / len(closed) * 100, 1) if closed else None,
                 netPnl=round(sum(r['pnl'] for r in closed), 2), avgPnl=round(sum(r['pnl'] for r in closed) / len(closed), 2) if closed else None)
    return dict(trades=rows, stats=stats, pnlNote='P&L in the quote currency: USD for XAUUSD and xxxUSD pairs.')


def add(t, db_path=None):
    t = validate(t)
    tid = secrets.token_hex(6)
    t.setdefault('openedAt', _now())
    t['status'] = 'closed' if t.get('exit') is not None else 'open'
    if t['status'] == 'closed':
        t.setdefault('closedAt', _now())
    cols = ['id', *t.keys(), 'updatedAt']
    with conn(db_path) as c:
        c.execute(f'INSERT INTO trade_journal ({",".join(cols)}) VALUES ({",".join("?" * len(cols))})', [tid, *t.values(), _now()])
    return tid


def update(tid, t, db_path=None):
    t = validate(t, partial=True)
    t.pop('status', None)
    if not t:
        raise ValueError('Nothing to update.')
    with conn(db_path) as c:
        n = c.execute(f'UPDATE trade_journal SET {",".join(f"{k}=?" for k in t)}, updatedAt=? WHERE id=?', [*t.values(), _now(), tid]).rowcount
    if not n:
        raise ValueError('Trade not found.')


def close(tid, exit_price, closed_at=None, db_path=None):
    exit_price = validate({'exit': exit_price}, partial=True)['exit']
    if exit_price is None:
        raise ValueError('exit is required.')
    with conn(db_path) as c:
        n = c.execute("UPDATE trade_journal SET exit=?, closedAt=?, status='closed', updatedAt=? WHERE id=?", [exit_price, closed_at or _now(), _now(), tid]).rowcount
    if not n:
        raise ValueError('Trade not found.')


def delete(tid, db_path=None):
    with conn(db_path) as c:
        c.execute('DELETE FROM trade_journal WHERE id=?', [tid])


def main(argv, stdin):
    cmd = argv[1] if len(argv) > 1 else 'list'
    body = json.loads(stdin or '{}') if cmd != 'list' else {}
    if cmd == 'add':
        add(body.get('trade') or {})
    elif cmd == 'update':
        update(body.get('id'), body.get('trade') or {})
    elif cmd == 'close':
        close(body.get('id'), body.get('exit'), body.get('closedAt'))
    elif cmd == 'delete':
        delete(body.get('id'))
    elif cmd != 'list':
        raise ValueError('Unknown journal command.')
    return list_trades()


if __name__ == '__main__':
    try:
        print(json.dumps(main(sys.argv, '' if sys.stdin.isatty() else sys.stdin.read())))
    except ValueError as e:
        print(json.dumps({'error': str(e)}))
    except Exception:
        print(json.dumps({'error': 'Journal unavailable.'}))

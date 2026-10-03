"""Local watchlist preferences and a paper-only XAU/USD journal."""
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import fcntl
import json
import math
import re
import secrets

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / '.local' / 'workspace' / 'journal.json'
TIMEFRAMES = ('5m', '15m', '1h', '4h', '1d')


def timestamp(value):
    try:
        parsed=datetime.fromisoformat(value.replace('Z','+00:00'))
        if not parsed.tzinfo: raise ValueError()
        if parsed > datetime.now(timezone.utc): raise ValueError()
        return parsed.astimezone(timezone.utc).isoformat()
    except (ValueError, AttributeError, TypeError):
        raise ValueError('Use a valid timestamp with timezone that is not in the future.') from None


def price(value, label, allow_zero=False):
    if type(value) not in (float,int) or not math.isfinite(value) or value < 0 or (value==0 and not allow_zero):
        raise ValueError(f'{label} must be a finite {"nonnegative" if allow_zero else "positive"} number.')
    if value > 1e9: raise ValueError(f'{label} is too large.')
    return value


def defaults():
    return {'version':1,'preferences':{'indicators':['cpi','jobs','treasury'],'goldTimeframe':'1h','releaseAlertMinutes':0},'trades':{}}


@contextmanager
def locked():
    STORE.parent.mkdir(parents=True, exist_ok=True)
    with STORE.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        data=json.loads(STORE.read_text()) if STORE.exists() else defaults()
        yield data
        temp=STORE.with_suffix('.tmp');temp.write_text(json.dumps(data,allow_nan=False));temp.replace(STORE)


def view(data):
    trades=sorted(data['trades'].values(),key=lambda t:t['openedAt'],reverse=True)
    closed=[t for t in trades if t['status']=='closed']
    return dict(preferences=data['preferences'],trades=trades,
                summary=dict(open=len(trades)-len(closed),closed=len(closed),netPnl=sum(t['netPnl'] for t in closed)))


def read():
    # Viewing a fresh workspace should not create files.
    return view(json.loads(STORE.read_text()) if STORE.exists() else defaults())


def write(payload, series_ids):
    if not isinstance(payload,dict):raise ValueError('Invalid workspace request.')
    action=payload.get('action')
    with locked() as data:
        if action=='preferences':
            ids=payload.get('indicators')
            minutes=payload.get('releaseAlertMinutes',0)
            if not isinstance(ids,list) or len(ids)>30 or any(not isinstance(i,str) or i not in series_ids for i in ids):raise ValueError('Select valid indicators.')
            if payload.get('goldTimeframe') not in TIMEFRAMES:raise ValueError('Select a supported gold timeframe.')
            if type(minutes) is not int or minutes not in (0,5,15,30,60):raise ValueError('Select a supported release reminder.')
            data['preferences']=dict(indicators=list(dict.fromkeys(ids)),goldTimeframe=payload['goldTimeframe'],releaseAlertMinutes=minutes)
        elif action=='open':
            if payload.get('side') not in ('long','short'):raise ValueError('Select Long or Short.')
            opened=timestamp(payload.get('openedAt'))
            notes=payload.get('notes','')
            if not isinstance(notes,str) or not 1<=len(notes.strip())<=2000:raise ValueError('Describe the paper trade in up to 2,000 characters.')
            snapshot_id=payload.get('snapshotId') or None
            linked=None
            if snapshot_id:
                if not isinstance(snapshot_id,str):raise ValueError('Invalid analysis snapshot.')
                from app_accuracy import LEDGER
                saved=json.loads(LEDGER.read_text()) if LEDGER.exists() else {'technical':{}}
                snapshot=saved['technical'].get(snapshot_id)
                if not snapshot:raise ValueError('Saved analysis snapshot not found.')
                if datetime.fromisoformat(snapshot['analyzedAt']) > datetime.fromisoformat(opened):raise ValueError('Linked analysis must have completed before the paper entry.')
                linked={k:snapshot[k] for k in ('id','timeframe','bias','asOf','analyzedAt')}
            trade=dict(id=secrets.token_hex(12),symbol='XAU/USD',side=payload['side'],openedAt=opened,
                entry=price(payload.get('entry'),'Entry price'),quantity=price(payload.get('quantity'),'Quantity in ounces'),
                notes=notes.strip(),snapshot=linked,status='open',createdAt=datetime.now(timezone.utc).isoformat())
            data['trades'][trade['id']]=trade
        elif action=='close':
            trade_id=payload.get('tradeId')
            if not isinstance(trade_id,str) or not re.fullmatch(r'[a-f0-9]{24}',trade_id):raise ValueError('Invalid paper trade.')
            trade=data['trades'].get(trade_id)
            if not trade or trade['status']!='open':raise ValueError('Select an open paper trade.')
            closed=timestamp(payload.get('closedAt'))
            if datetime.fromisoformat(closed)<datetime.fromisoformat(trade['openedAt']):raise ValueError('Exit cannot precede entry.')
            exit_price=price(payload.get('exit'),'Exit price')
            costs=price(payload.get('costs',0),'Total fees and extra costs',True)
            notes=payload.get('closeNotes','')
            if not isinstance(notes,str) or len(notes)>2000:raise ValueError('Exit notes must be at most 2,000 characters.')
            gross=(exit_price-trade['entry'])*trade['quantity']*(1 if trade['side']=='long' else -1)
            if not math.isfinite(gross-costs):raise ValueError('Paper result is not finite.')
            trade.update(status='closed',closedAt=closed,exit=exit_price,costs=costs,grossPnl=gross,netPnl=gross-costs,closeNotes=notes.strip())
        else:raise ValueError('Unsupported workspace action.')
        return view(data)

if __name__=='__main__':
    import sys
    try:
        if len(sys.argv)>1 and sys.argv[1]=='write':
            from database import get_macro_snapshot
            raw=sys.stdin.read(20001)
            if len(raw)>20000:raise ValueError('Workspace request is too large.')
            data=get_macro_snapshot('current') or {'series':[]}
            result=write(json.loads(raw),[s['id'] for s in data['series']])
        else:result=read()
        print(json.dumps(result,allow_nan=False))
    except ValueError as error:print(json.dumps({'error':str(error)}))
    except (OSError,KeyError):print(json.dumps({'error':'Workspace request could not be saved or read. Check local data.'}))

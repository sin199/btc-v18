"""One OKX public-market snapshot or offline replay. No account, broker or order input."""
from datetime import datetime, timezone
from pathlib import Path
import gzip
import hashlib
import json
import math
import os
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(1,str(HERE.parent/'forward'))
import feeds

STEP, SYMBOL = 300000, 'BTC-USDT-SWAP'
FIRST = int(datetime(2026,12,30,17,tzinfo=timezone.utc).timestamp())*1000
SLOTS = tuple(FIRST+i*STEP for i in range(240))
HORIZONS = (30,45,60)
LATEST = SLOTS[-1]+3600000+600000
WINDOW = 90000
COUNT = 1152


def require(condition,reason):
    if not condition:
        raise ValueError(reason)


def now():
    return time.time_ns()//1000000


def stamp(x=None):
    return datetime.fromtimestamp((x if x is not None else now())/1000,
                                  tz=timezone.utc).isoformat(timespec='milliseconds')


def encoded(x):
    return (json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)+'\n').encode()


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def save_once(path,record):
    """Write atomically, refusing to replace an earlier object."""
    path.parent.mkdir(exist_ok=True,parents=True)
    data=encoded(record)
    if path.suffix=='.gz':
        data=gzip.compress(data,mtime=0)
    temp=path.with_name('.'+path.name+f'.{os.getpid()}.tmp')
    with temp.open('xb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    try:
        os.link(temp,path)
    finally:
        temp.unlink()


def read(p):
    data=p.read_bytes()
    return json.loads(gzip.decompress(data) if p.suffix=='.gz' else data)


def market(end,count=COUNT):
    pages,clocks=[],[]
    for j in range(0,count,300):
        limit=min(300,count-j)
        raw,received=feeds._fetch('okx','market/history-candles',instId=SYMBOL,bar='5m',
                                  limit=limit,after=end-j*STEP)
        feeds._require(len(raw)==limit and received>=end,'incomplete or future OKX archive')
        for k,r in enumerate(raw):
            feeds._require(isinstance(r,list) and len(r)>=9 and r[8]=='1','bar not final')
            t=feeds._integer(r[0])+STEP
            o,h,l,c,contracts,vol,value=map(feeds._positive,r[1:8])
            feeds._require(t==end-(j+k)*STEP and t%STEP==0 and
                           l<=min(o,c)<=max(o,c)<=h and l-.01<=value/vol<=h+.01 and
                           math.isclose(.01*contracts,vol,rel_tol=1e-10,abs_tol=1e-8),
                           'OKX bar timestamp, volume or price inconsistent')
            pages.append([t,o,h,l,c,vol])
        clocks.append(received)
        if j+limit<count:
            time.sleep(.12)
    return pages[::-1],clocks


def decisions(parts):
    data=b''.join(encoded({k:r[k] for k in ('bars','clock','q')}) for r in parts)
    rows=subprocess.check_output(['node',str(HERE/'score.mjs')],input=data,
                                 timeout=10+len(parts)*2).splitlines()
    require(len(parts)==len(rows),'missing model output')
    return [json.loads(x) for x in rows]


def validate(obj,slot,lock,strict=True):
    """Re-validate the recorded clock, symbol, evidence and score against their slot."""
    t=obj['t']
    require(t==slot and obj['lock']==lock and obj['symbol']==SYMBOL and
            obj['venue']=='okx' and obj['schema']==1,'mismatched snapshot')
    issued=obj['issued']
    q=obj['q']
    times=[t,obj['started'],*obj['pages'],obj['before_quote'],q['receivedAt'],issued]
    require(all(type(x) is int for x in times) and times==sorted(times) and
            issued<t+(WINDOW if strict else STEP) and len(obj['pages'])==4,'late snapshot')
    require(t<=obj['clock_before']<=obj['clock']<t+STEP and
            obj['started']-2000<=obj['clock_before']<=obj['pages'][0]+2000 and
            obj['pages'][-1]-2000<=obj['clock']<=obj['before_quote']+2000,
            'unreliable UTC clock')
    require(type(q['trade_id']) is int and q['trade_id']>0 and type(q['t']) is int and
            t<=q['t']<=q['receivedAt']<=issued<=q['t']+5000 and
            q['receivedAt']-obj['before_quote']<=5000 and
            0<q['price']<float('inf') and q['venue']=='okx','stale or inconsistent entry trade')
    bars=obj['bars']
    require(len(bars)==COUNT and all(row[0]==t-(COUNT-1-j)*STEP and
            all(math.isfinite(x) and x>0 for x in row) and
            row[3]<=min(row[1],row[4])<=max(row[1],row[4])<=row[2]
            for j,row in enumerate(bars)),'invalid candle window')
    d=obj['decision']
    require(d['context']['t']==t and d['context']['close']==bars[-1][4] and
            d['guard']['version']=='V23-G2' and d['c1']['t']==t and
            d['c1']['version']=='V23-C1' and d['c1']['venue']=='okx','invalid signal mark')
    require(not d['c1']['side'] or d['c1']['side']==d['guard']['shown'][0],
            'C1 rejected by G2')
    require(d['q1']['version']=='V23-Q1' and d['q1']['venue']=='okx' and d['q1']['t']==t and
            (not d['q1']['side'] or d['q1']['side']==d['guard']['shown'][0]),
            'Q1 rejected by G2')
    return obj


def snapshot(slot=None,lock=None):
    started=now()
    before=feeds._clock('okx')
    t=before//STEP*STEP
    feeds._require((slot is None or t==slot) and started>=t,'slot rolled over')
    bars,pages=market(t)
    clock=feeds._clock('okx')
    mark=now()
    feeds._require(before<=clock<t+STEP and clock>before,'stale market time')
    data,received=feeds._fetch('okx','market/trades',instId=SYMBOL,limit=1)
    trade,ts,price=feeds._trade('okx',feeds._one(data))
    feeds._require(t<=ts<=received<=ts+5000 and received-mark<=5000,'old trade')
    q=dict(t=ts,trade_id=trade,price=price,receivedAt=received,venue='okx')
    r=dict(venue='okx',schema=1,symbol=SYMBOL,t=t,started=started,pages=pages,bars=bars,
           clock_before=before,clock=clock,before_quote=mark,q=q,lock=lock)
    r['decision']=decisions([r])[0]
    r['issued']=now()
    feeds._require(r['issued']<=ts+5000,'trade expired during scoring')
    feeds._require(r['issued']<t+(WINDOW if slot is not None else STEP),'decision out of time')
    return validate(r,t,lock,slot is not None)


def compact(r):
    d=r['decision']
    c=d['c1']
    return dict(t=stamp(r['t']),issued=stamp(r['issued']),quote=r['q']['price'],
                age_ms=r['issued']-r['q']['t'],close=d['context']['close'],
                g2=d['guard']['shown'],reasons=d['guard']['reasons'],d1=d['d1'],
                c1=[int(x>0)-int(x<0) for x in c['scores']],levels=c['levels'],groups=c['groups'],
                reason=c['reason'],plan=c['plan'],q1=d['q1']['reason'],q1_plan=d['q1']['plan'],original=d['original']['reason'])


if __name__=='__main__':
    sample=snapshot()
    print(json.dumps(compact(sample),ensure_ascii=False,indent=2))

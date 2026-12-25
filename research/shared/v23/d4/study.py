"""Signed V23 D4 research observations. Only live market input, no backfill."""
from pathlib import Path
import argparse
import heapq
from functools import lru_cache
import json
import math
import time
from decimal import Decimal,InvalidOperation
from datetime import datetime

import predictor as model
from predictor import d1,d2,pd,np,prior,require,H,HERE
from capture import live, follow, market, ledger, feeds, observe, source_path

START = int(datetime.fromisoformat('2026-12-25T12:30:00+00:00').timestamp()*1000)
SLOTS = range(START, START+14*model.DAY*d1.STEP, d1.STEP)
END = SLOTS[-1]+observe.WINDOW+max(H)*60000+observe.GRACE
MODELS = ('d1','d2','d3','d4')
FLOW_ENDPOINT = 'rubik/stat/taker-volume-contract'
LOCK = HERE/'LOCK.sha256'


def frozen():
    for line in LOCK.read_text().splitlines():
        value,name = line.split(None,1)
        require(d1.digest(HERE/name)==value,'frozen file changed '+name)
    prior.frozen()
    return d1.digest(LOCK)


def models():
    return (*follow.models(),model.load())


@lru_cache(maxsize=1)
def thresholds(lock):
    require(lock==frozen(),'changed model')
    return tuple(h['threshold'] for h in model.load()['heads'])


def select_flow(rows,bar):
    """Rubik uses OPEN timestamps. Select strictly lagged, consecutive, closed intervals."""
    last=bar-(1+model.LAG)*d1.STEP
    grid=range(last-(model.FLOW-1)*d1.STEP,last+1,d1.STEP)
    keep={}
    require(isinstance(rows,list),'flow response')
    for z in rows:
        require(isinstance(z,list) and len(z)==3,'flow fields')
        t=feeds._integer(z[0])
        require(t%d1.STEP==0 and t<=bar,'flow timestamp')
        if t in grid:
            require(t not in keep,'duplicate flow')
            keep[t]=z
    require(sorted(keep)==list(grid),'incomplete taker history')
    return [keep[t] for t in grid]


def parse_flow(rows,bars,bar):
    require(rows==select_flow(rows,bar) and len(bars)==model.DAY+1,'raw flow ordering')
    vol=[]
    for row,candle in zip(rows,bars[-model.FLOW-model.LAG:-model.LAG],strict=True):
        t,s,b=row
        require(int(t)+d1.STEP==candle[0],'taker timestamp offset')
        require(all(isinstance(x,str) and len(x)<=48 for x in (s,b)),'taker volume fields')
        try:
            pair=[Decimal(x) for x in (s,b)]
        except (InvalidOperation,TypeError) as exc:
            raise ValueError('invalid taker size') from exc
        require(all(a.is_finite() and 0<=a<10**12 for a in pair),'nonnegative quantities')
        lots=[round(x,2) for x in pair]
        require(all(abs(x-y)<Decimal('.000001') for x,y in zip(pair,lots)),'contract precision')
        # BTC-USDT-SWAP one contract is 0.01 BTC; Rubik returns contracts, bars BTC.
        require(abs(sum(lots)/100-Decimal(str(candle[5])))<=Decimal('0.0000001'),
                'taker total does not match fixed BTC volume')
        vol.append(float(lots[1]/100))
    return vol


def features_snapshot(bar):
    b,source=market.snapshot(bar)
    bars=[list(row) for row in b.itertuples(index=False,name=None)]
    flow,ts=feeds._fetch('okx',FLOW_ENDPOINT,instId=model.SYMBOL,period='5m')
    rows=select_flow(flow,bar)
    source['received']['taker']=ts
    return b,source,bars,rows


def decisions(b,buys,weights):
    return dict(**prior.predict(b,weights[:3]),d4=model.predict(b,buys,weights[3]))


def validate(r,lock,at,models=None):
    bar,q,s,t = r['bar'],r['quote'],r['source'],r['issued']
    require(r['version']==model.VERSION and r['lock']==lock and r['venue']=='okx'
            and r['symbol']==model.SYMBOL, 'wrong study')
    require(type(bar) is int and bar in SLOTS and type(t) is int and bar<=t<=at
            and t<bar+observe.WINDOW, 'issue window')
    require(set(s['received'])==set(market.SOURCES)|{'taker'}
            and all(type(x) is int for x in [s['clock'],*s['received'].values()])
            and bar<=s['clock']<=t+2000
            and all(bar<=x<=r['requested'] for x in s['received'].values()), 'feed times')
    require(all(type(x) is int for x in [r['requested'],q['trade_id'],q['t'],q['received']])
            and 0<q['trade_id'] and r['requested']<=q['received']<=t
            and bar<=q['t']<=q['received']<=t<=q['t']+feeds.QUOTE_AGE
            and 0<r['price']==q['price'] and math.isfinite(r['price']), 'stale shared quote')
    require(r['columns']==d2.COLS+d2.EXTRA and len(r['bars'])==d1.HISTORY+1
            and all(type(row[0]) is int and row[0]==bar+(j-d1.HISTORY)*d1.STEP
                    and len(row)==len(r['columns']) for j,row in enumerate(r['bars'])), 'input clock')
    buys=parse_flow(r['taker'],r['bars'],bar)
    for k in MODELS:
        sides=r[k]['directions']
        require(len(sides)==3 and all(type(x) is int and x in (-1,1) for x in sides),
                'invalid direction')
    m=r['d4']
    require(type(m['reference']) is int and m['reference'] in (-1,1)
            and all(len(m[key])==3 for key in ('strong','continuation_logits','linear','tree'))
            and all(type(x) is bool for x in m['strong']),'signal fields')
    for j,val in enumerate(m['continuation_logits']):
        require(math.isfinite(val) and m['strong'][j]==(abs(val)>=thresholds(lock)[j])
                and m['directions'][j]==(m['reference'] if val>0 else -m['reference'])
                and val==(m['linear'][j]+m['tree'][j])/2,'direction mismatch')
    if models is not None:
        expected=decisions(pd.DataFrame(r['bars'],columns=r['columns']),buys,models)
        for k in MODELS:
            require(r[k].keys()==expected[k].keys(), 'unexpected fields')
            for name,values in expected[k].items():
                if name in ('directions','agreement','reference','strong'):
                    require(values==r[k][name], 'decision mismatch')
                else:
                    np.testing.assert_allclose(values,r[k][name],atol=1e-11,rtol=0)
    return r


def originals(folder,models=None):
    lock=frozen()
    for path in sorted((folder/'issues').glob('*.json')):
        r=validate(json.loads(path.read_text()),lock,observe.now(),models)
        require(path==source_path(folder,r['bar']),'wrong issue path')
        yield r


def issue(folder,bar,lock,weights):
    p=source_path(folder,bar)
    if bar not in SLOTS or not bar<=observe.now()<bar+observe.WINDOW or p.exists():
        return None
    require(lock==frozen(),'changed study')
    b,source,rows,raw=features_snapshot(bar)
    outputs=decisions(b,parse_flow(raw,rows,bar),weights)
    requested=observe.now()
    if requested>=bar+observe.WINDOW:
        return None
    q=market.quote()
    t=observe.now()
    record=dict(version=model.VERSION,lock=lock,venue='okx',symbol=model.SYMBOL,bar=bar,
                issued=t,requested=requested,quote=q,price=q['price'],columns=list(b),
                bars=rows,taker=raw,source=source,**outputs)
    validate(record,lock,t)
    observe.create(p,record)
    return record


def collect(folder,until=END+240_000):
    """One finite, foreground observation. Resume absent terminal trades, never missed calls."""
    lock,weights=frozen(),models()
    now=observe.now()
    require(now<until<=END+240_000,'invalid stop time')
    queue=[]
    signed=set()
    def register(row):
        signed.add(row['bar'])
        for h in H:
            if not ledger.answer_path(folder,row,h).exists():
                heapq.heappush(queue,(ledger.due(row,h)+20_000,row['bar'],h,0))
    for path in (folder/'issues').glob('*.json'):
        # Skip fully settled entries while resuming. A separate audit revalidates all files.
        bar=int(path.stem.split('-')[-1])
        require(bar in SLOTS and path==source_path(folder,bar),'unrecognized original')
        signed.add(bar)
        if not all(ledger.answer_path(folder,dict(bar=bar),h).exists() for h in H):
            register(validate(json.loads(path.read_text()),lock,observe.now()))
    slots=[t for t in SLOTS if t not in signed and t+observe.WINDOW>now and t<until]
    live.log('start',lock,len(signed),'existing,',len(slots),'unexpired')
    retry=0
    while observe.now()<until and (slots or queue):
        at=observe.now()
        if slots and at>=slots[0]:
            bar=slots[0]
            if at>=bar+observe.WINDOW:
                live.log('missed',bar)
                slots.pop(0)
                retry=0
                continue
            when=min(bar+observe.WINDOW,max(bar+3500,retry))
            if at<when:
                time.sleep(min(when-at,until-at)/1000)
                continue
            try:
                r=issue(folder,bar,lock,weights)
                if r:
                    register(r)
                    live.log('issued',bar,r['issued'],r['price'],r['d4']['directions'],r['d4']['strong'])
                    slots.pop(0)
                    retry=0
                    continue
            except live.ERRORS as e:
                live.log('issue error',bar,str(e))
            retry=observe.now()+3500
            continue
        safe=not slots or slots[0]-at>45000
        if queue and queue[0][0]<=at and safe:
            _,bar,h,count=heapq.heappop(queue)
            row=validate(json.loads(source_path(folder,bar).read_text()),lock,at)
            try:
                q=ledger.settle(folder,row,h)
            except live.ERRORS as e:
                live.log('settlement error',bar,h,str(e))
                q=None
            if q:
                live.log('verified',bar,h,q['trade_id'])
            else:
                live.log('unverified',bar,h,count+1)
                wait=live.RETRY[min(count,len(live.RETRY)-1)]*1000
                heapq.heappush(queue,(observe.now()+wait,bar,h,count+1))
            continue
        wake=[until]
        if slots:
            wake.append(slots[0])
        if queue and safe:
            wake.append(queue[0][0])
        time.sleep(max(0,min(wake)-at)/1000)
    live.log('finished',len(signed),'issued,',len(queue),'remaining')


def check(folder,mode):
    weights=models() if mode=='replay' else None
    counts={h:0 for h in H}
    wanted=set()
    n=0
    for r in originals(folder,weights):
        n+=1
        for h in H:
            path=ledger.answer_path(folder,r,h)
            wanted.add(path)
            if path.exists() or mode=='settle':
                counts[h]+=int(ledger.settle(folder,r,h) is not None)
    require(set((folder/'answers').glob('*.json'))<=wanted,'orphaned answer')
    print('signed',n,'verified',counts)


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('mode',choices=('collect','settle','check','replay'))
    ap.add_argument('folder',type=Path)
    ap.add_argument('--until-ms',type=int,default=END+240_000)
    a=ap.parse_args()
    if a.mode=='collect':
        collect(a.folder,a.until_ms)
    else:
        check(a.folder,a.mode)

"""Read only historical public OKX trades for the released, verified opportunities."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import gzip
import json
import subprocess
import sys
import threading
import time
from urllib.parse import urlencode
from freeze import ROOT, STAGE, SYMBOL, CUTOFF, START, Path, read, verify

HOST='https://www.okx.com/api/v5/'
BOOK='market/history-trades'
guard=threading.Lock()
ready=0.


def endpoint(path,**params):
    return HOST+path+'?'+urlencode(dict(instId=SYMBOL,**params))


def get(url):
    global ready
    for trial in range(4):
        with guard:
            time.sleep(max(0,ready-time.monotonic()))
            ready=time.monotonic()+.15
        try:
            raw=subprocess.check_output(['curl','-fsS','--max-time','12',url],stderr=subprocess.PIPE)
            doc=json.loads(raw)
            if doc['code']=='0' and doc['data']:
                return doc['data']
        except (ValueError,KeyError,subprocess.CalledProcessError):
            pass
        time.sleep(1+trial)
    raise ValueError('failed public query '+url)


def tick(item):
    assert item['instId']==SYMBOL and item['side'] in ('buy','sell')
    assert Decimal(item['sz'])>0 and Decimal(item['px'])>0
    return [int(item['tradeId']),int(item['ts']),item['px']]


def collect(t):
    a=endpoint(BOOK,type=2,after=t,limit=1)
    anchor,=map(tick,get(a))
    assert anchor[1]<t
    b=endpoint(BOOK,type=1,after=anchor[0]+4,limit=6)
    seq=sorted(map(tick,get(b)))
    assert len(seq)==6 and seq[2]==anchor and seq[3][1]>=t
    assert all(x[0]+1==y[0] and x[1]<=y[1] for x,y in zip(seq,seq[1:]))
    return dict(due=t,by_time=a,anchor=anchor,by_id=b,trades=seq)


def targets():
    known=set()
    with gzip.open(STAGE/'answers.jsonl.gz','rt') as stream:
        for line in stream:
            x=json.loads(line)
            assert x['due']<=CUTOFF
            known.add((x['sha256'],x['horizon'],x['due']))
    assert len(known)==399
    times=set()
    for row in read(ROOT/'frozen.csv'):
        t=int(row['issued'])
        for h in (30,45,60):
            if (row['sha256'],h,t+h*60000) not in known:
                continue
            for delay in [15000,89000]:
                times.add(t+delay)
                if h==60 and t+3600000+delay+15000<=CUTOFF:
                    times.add(t+3600000+delay)
    return sorted(times)


def funding():
    url=endpoint('public/funding-rate-history',after=CUTOFF,limit=4)
    data=get(url)
    assert all(q['instId']==SYMBOL and q['instType']=='SWAP' for q in data)
    assert int(data[-1]['fundingTime'])<START
    events=[]
    for r in data:
        t=int(r['fundingTime'])
        if START<t<CUTOFF:
            u=endpoint('market/history-mark-price-candles',bar='1m',after=t,limit=2)
            candles=get(u)
            assert int(candles[0][0])==t-60000 and candles[0][-1]=='1'
            events.append(dict(until=t,rate=r['realizedRate'],url=u,history=candles))
    assert [r['until'] for r in events]==[1798243200000,1798214400000]
    return dict(url=url,history=data,events=events)


def main(cache,out):
    verify('INPUTS.sha256','FROZEN.sha256','CODE.sha256')
    cache.mkdir(parents=True,exist_ok=True)
    ts=targets()
    print(len(ts),'requested delayed timestamps',flush=True)
    def lookup(t):
        dest=cache/(str(t)+'.json')
        if dest.exists():
            r=json.loads(dest.read_bytes())
            assert r['due']==t
            return r
        try:
            doc=collect(t)
        except (ValueError,KeyError,AssertionError,IndexError) as exc:
            print(t,type(exc).__name__,str(exc)[:100],flush=True)
            return dict(due=t,error=type(exc).__name__)
        dest.write_text(json.dumps(doc))
        return doc
    costs=funding()
    ticks=[]
    with ThreadPoolExecutor(6) as pool:
        for x in pool.map(lookup,ts):
            ticks.append(x)
            if len(ticks)%60==0:
                print('processed',len(ticks),flush=True)
    out.mkdir(exist_ok=False)
    with (out/'ticks.jsonl').open('x') as f:
        for r in ticks:
            print(json.dumps(r,sort_keys=True,separators=(',',':')),file=f)
    (out/'funding.json').write_text(json.dumps(costs,sort_keys=True,indent=2)+'\n')
    print('unresolved',sum('error' in r for r in ticks))


if __name__=='__main__':
    main(*map(Path,sys.argv[1:]))

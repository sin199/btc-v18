"""Append-only paper forecasts. No replay or API parameter for backdating an issue."""
import argparse
import json
import math
import os
import time
import tempfile
from pathlib import Path
import model
import feeds
from model import (STEP, HORIZONS, SYMBOL, HERE, VERSION, CUTOFF, digest, load, predict)

WINDOW=90_000
GRACE=15_000


def now():
    return time.time_ns()//1_000_000


def create(path,row):
    """Exclusive atomic link. Concurrent processes cannot replace signed-off calls."""
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd,'w') as file:
            json.dump(row,file,sort_keys=True,allow_nan=False,separators=(',',':'))
            file.write('\n')
            file.flush()
            os.fsync(file.fileno())
        os.link(tmp,path)
    finally:
        os.unlink(tmp)


def issue(k,folder):
    call=now()
    bar=call//STEP*STEP
    dest=folder/'issues'/f'{k}-{bar}.json'
    if dest.exists() or not CUTOFF<bar<=call<bar+WINDOW:
        return None
    weights=load(k)
    b=feeds.load_bars(k)
    if b.t.iat[-1]!=bar:
        raise ValueError('unexpected closing time')
    decision=predict(weights,b)
    bars=b.to_dict('records')
    q=feeds.quote(k)
    at=now()
    if not (bar<=q['t']<=q['received']<=at<bar+WINDOW and at-q['t']<=5000):
        raise ValueError('stale quote or late observation')
    row=dict(venue=k,symbol=SYMBOL[k],version=VERSION,weights=digest(HERE/'weights'/(k+'.json')),
             issued=at,bar=bar,quote=q,price=q['price'],bars=bars,**decision)
    create(dest,row)
    return row


def read_call(path):
    r=json.loads(path.read_text())
    k=r['venue']
    if not (path.name==f"{k}-{r['bar']}.json" and r['version']==VERSION and
            r['weights']==digest(HERE/'weights'/(k+'.json')) and r['symbol']==SYMBOL[k] and
            CUTOFF<r['bar']<=r['quote']['t']<=r['quote']['received']<=r['issued']<r['bar']+WINDOW and
            r['issued']-r['quote']['t']<=5000 and 0<r['price']==r['quote']['price'] and
            len(r['directions'])==3 and set(r['directions'])<={1,-1}):
        raise ValueError(f'invalid call {path}')
    return r


def adjudicate(r,j,q):
    due=r['issued']+HORIZONS[j]*60_000
    if not (q['previous_t']<due<=q['t']<=min(q['received'],due+GRACE) and
            q['trade_id']==q['previous_trade_id']+1 and math.isfinite(q['price']) and q['price']>0):
        raise ValueError('unverified first trade')
    change=q['price']-r['price']
    return dict(**q,correct=r['directions'][j]*change>0,up=change>0,down=change<0)


def rows(folder,settle=False):
    result=[]
    for p in sorted((folder/'issues').glob('*.json')):
        r=read_call(p)
        k=r['venue']
        outcomes=[]
        for j,h in enumerate(HORIZONS):
            due=r['issued']+h*60_000
            out=folder/'answers'/f'{p.stem}-{h}.json'
            if settle and not out.exists() and now()>=due:
                try:
                    q=feeds.settlement(k,due)
                    if q:
                        adjudicate(r,j,q)
                        create(out,dict(sha256=digest(p),horizon=h,trade=q))
                except (feeds.FeedError,FileExistsError) as e:
                    print('settlement pending:',e,flush=True)
            if out.exists():
                item=json.loads(out.read_text())
                if item['sha256']!=digest(p) or item['horizon']!=h or now()<due:
                    raise ValueError('broken issue link')
                outcomes.append(adjudicate(r,j,item['trade']))
            else:
                outcomes.append(None if now()<=due+GRACE else {'missing':True})
        result.append({**{k:v for k,v in r.items() if k!='bars'},'results':outcomes})
    return sorted(result,key=lambda x:x['issued'])


def summary(records):
    data=[]
    for k in SYMBOL:
        for j,h in enumerate(HORIZONS):
            group=[(r['directions'][j],r['results'][j]) for r in records if r['venue']==k]
            done=[(s,x) for s,x in group if x and not x.get('missing')]
            counts={a:sum(x[a] for _,x in done) for a in ['correct','up','down']}
            data.append(dict(venue=k,horizon=h,issued=len(group),verified=len(done),
                pending=sum(x is None for _,x in group),missing=sum(bool(x and x.get('missing')) for _,x in group),
                by_side={s:[sum(x['correct'] for a,x in done if a==s),sum(a==s for a,_ in done)] for s in [1,-1]},
                accuracy=counts['correct']/len(done) if done else None,**counts))
    return data


def compact(row):
    return {key:row[key] for key in ('venue','issued','bar','price','directions','agreement','scores')}


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('command',choices=['issue','settle','status','observe'])
    ap.add_argument('--folder',type=Path,default=HERE/'ledger')
    ap.add_argument('--venue',choices=SYMBOL,action='append')
    ap.add_argument('--minutes',type=int,default=60,help='length of issue window, then allow final calls to mature')
    a=ap.parse_args()
    until=now()+a.minutes*60_000
    tried={}
    while True:
        if a.command in ('issue','observe') and now()<until:
            for k in a.venue or SYMBOL:
                if now()%STEP<WINDOW and now()>=tried.get(k,0):
                    try:
                        r=issue(k,a.folder)
                        if r: print(json.dumps(compact(r)),flush=True)
                        tried[k]=(now()//STEP+1)*STEP+3000
                    except (feeds.FeedError,ValueError,FileExistsError) as e:
                        print(k,str(e),flush=True)
                        tried[k]=now()+(STEP if '451' in str(e) else 10_000)
        data=rows(a.folder,a.command in ('observe','settle'))
        if a.command!='observe' or (now()>=until and not any(None in r['results'] for r in data)):
            print(json.dumps(summary(data)))
            break
        time.sleep(3)


if __name__=='__main__':
    main()

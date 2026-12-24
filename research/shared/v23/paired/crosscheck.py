"""Additional OKX history queries for existing IDs. Never issue a forecast or edit a call."""
import argparse
import gzip
from http.client import HTTPException
import json
from pathlib import Path
import ledger
from ledger import require, HORIZONS
from d2 import VENUE, d1
import feeds
import market
import observe

ERRORS = (feeds.FeedError, HTTPException, OSError)


def requests(folder, originals=ledger.originals):
    for r in originals(folder):
        base = ledger.name(r['bar'])
        sha = d1.digest(folder/'issues'/(base+'.json'))
        yield (base+'-0',r,0,sha,r['quote'])
        for h in HORIZONS:
            path = ledger.answer_path(folder,r,h)
            if path.exists():
                item = json.loads(path.read_text())
                q = ledger.verify_answer(folder,r,h,item)
                yield (base+'-'+str(h),r,h,d1.digest(path),q)


def page(target):
    """Fetch a wider, shifted ID page. Do not substitute a close if the ID is absent."""
    high = target+4
    rows,received = feeds._fetch(VENUE,'market/history-trades',instId=market.SWAP,
                                 type=1,after=high,limit=8)
    feeds._require(isinstance(rows,list),'invalid trade page')
    ticks = sorted(feeds._trade(VENUE,x) for x in rows)
    feeds._require(any(n==target for n,_,_ in ticks),'requested ID unavailable')
    return dict(after=high,limit=8,received=received,ticks=[list(t) for t in ticks])


def validate(req,data):
    stem,r,h,sha,q = req
    require(data['key']==stem and data['sha256']==sha,'proof link')
    ts = data['page']
    high = q['trade_id']+4
    require(ts['after']==high and ts['limit']==8 and 1<=len(ts['ticks'])<=8,
            'wrong extra ID window')
    seen = {}
    last_t = 0
    for n,t,px in ts['ticks']:
        feeds._integer(n)
        feeds._integer(t)
        feeds._positive(px)
        require(n<high and n not in seen and last_t<=t<=ts['received']<=observe.now(),
                'unordered trade check')
        if seen:
            require(n==max(seen)+1,'nonconsecutive history')
        seen[n]=(t,px)
        last_t=t
    require(seen.get(q['trade_id'])==(q['t'],q['price']),'conflicting trade evidence')
    if h:
        require(seen.get(q['previous_trade_id'])==(q['previous_t'],q['previous_price']),
                'conflicting predecessor')
        require('open' not in data,'unexpected alternative at maturity')
    else:
        alt = data.get('open')
        if alt:
            market.valid_trade(alt,r['issued'],observe.now())
            require(alt['received']<=alt['cross_received']<=observe.now(),'cross confirmation')
            for prefix in ('previous_',''):
                number=alt[prefix+'trade_id']
                if number in seen:
                    require(seen[number]==(alt[prefix+'t'],alt[prefix+'price']),
                            'overlapping evidence disagrees')
            if q['t']<r['issued']:
                require(alt['previous_trade_id']>=q['trade_id'],'opening pair before quote')
    return data


def collect(folder,cache,originals=ledger.originals):
    checked,added,missing = 0,0,0
    for req in requests(folder,originals):
        stem,r,h,sha,q = req
        path = cache/(stem+'.json')
        if path.exists():
            validate(req,json.loads(path.read_text()))
            checked += 1
            continue
        if observe.now() < r['issued']+17000:
            continue
        try:
            data = dict(key=stem,sha256=sha,page=page(q['trade_id']))
            if not h:
                data['open'] = market.first(r['issued'])
                if not data['open']:
                    print(stem,'first trade not confirmed')
                    missing += 1
                    continue
        except ERRORS as e:
            print(stem,'additional query unavailable:',e,flush=True)
            missing += 1
            continue
        # Contradictory evidence fails here, outside the network retry path.
        validate(req,data)
        observe.create(path,data)
        added += 1
        if added%50==0:
            print('added',added,flush=True)
    print('prior',checked,'added',added,'missing',missing)


def read_cache(path):
    if path.is_dir():
        for p in sorted(path.glob('*.json')):
            yield json.loads(p.read_text())
    else:
        with gzip.open(path,'rt') as f:
            for line in f:
                yield json.loads(line)


def verify(folder,cache,originals=ledger.originals):
    reqs = {r[0]:r for r in requests(folder,originals)}
    data = {}
    for item in read_cache(cache):
        k = item['key']
        require(k in reqs and k not in data,'unmatched or duplicate cross-check')
        data[k] = validate(reqs[k],item)
    return data,sorted(reqs.keys()-data.keys())


def pack(data,path):
    with path.open('xb') as f, gzip.GzipFile(filename='',mode='wb',fileobj=f,mtime=0) as out:
        for k in sorted(data):
            out.write((json.dumps(data[k],sort_keys=True,separators=(',',':'),allow_nan=False)
                       +'\n').encode('ascii'))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('mode',choices=['fetch','verify'])
    ap.add_argument('folder',type=Path)
    ap.add_argument('cache',type=Path)
    ap.add_argument('--export',type=Path)
    args=ap.parse_args()
    require((args.folder/'issues').is_dir(),'missing ledger')
    if args.mode=='fetch':
        args.cache.mkdir(parents=True,exist_ok=True)
        collect(args.folder,args.cache)
    data,missing = verify(args.folder,args.cache)
    print('cross-checked',len(data),'not available',len(missing))
    if missing:
        print(missing[:5])
    if args.export:
        pack(data,args.export)
        require(verify(args.folder,args.export)==(data,missing),'round-trip mismatch')


if __name__=='__main__':
    main()

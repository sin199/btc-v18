"""Fixed, earlier OKX BTC five-minute samples for TRANSFER.md. Public data only."""
from datetime import datetime, timezone
from pathlib import Path
import argparse
import gzip
import hashlib
import io
import math
import json
import time
from urllib.error import URLError, HTTPError

from capture import STEP, SYMBOL, encoded, feeds, market, read, save_once
from c1_model import pd, validate

BOUNDARY = int(datetime(2023,12,17,tzinfo=timezone.utc).timestamp())*1000
YEAR = 365*288
COLUMNS = ['t', 'open', 'high', 'low', 'close', 'volume']


def ranges(count):
    if count not in (YEAR*2, YEAR*3):
        raise ValueError('only predeclared periods')
    for i in range(0,count,300):
        yield BOUNDARY-i*STEP, min(300,count-i)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def page_frame(rows,end,n):
    if len(rows)!=n or any(len(r)!=6 or type(r[0]) is not int or
          r[0] != end-(n-1-i)*STEP for i,r in enumerate(rows)):
        raise ValueError('incomplete or shifted input page')
    return pd.DataFrame(rows,columns=COLUMNS)


def inventory_page(raw,end,n):
    """Keep confirmed non-trading bars for the availability map only."""
    feeds._require(len(raw)==n,'missing inventory rows')
    rows=[]
    for i,r in enumerate(raw):
        feeds._require(isinstance(r,list) and len(r)>=9 and r[8]=='1','unconfirmed')
        t=feeds._integer(r[0])+STEP
        o,h,l,c=map(feeds._positive,r[1:5])
        feeds._require(t==end-i*STEP and l<=min(o,c)<=max(o,c)<=h,'time or price')
        sizes=r[5:8]
        if all(isinstance(v,str) and v.strip() and float(v)==0 for v in sizes):
            feeds._require(l==h,'non-flat zero-volume candle')
            vol=0.
        else:
            contracts,vol,value=map(feeds._positive,sizes)
            feeds._require(l-.01<=value/vol<=h+.01 and
                math.isclose(.01*contracts,vol,rel_tol=1e-10,abs_tol=1e-8),'volume or value')
        rows.append([t,o,h,l,c,vol])
    return rows[::-1]


def validate_inventory(b):
    import numpy as np
    if (list(b.columns)!=COLUMNS or not np.isfinite(b.to_numpy()).all()
        or not b.t.diff().iloc[1:].eq(STEP).all() or (b.t%STEP!=0).any()
        or (b.volume<0).any() or (b.low<=0).any()
        or (b.low>b[['open','close']].min(axis=1)).any()
        or (b.high<b[['open','close']].max(axis=1)).any()
        or ((b.volume==0)&(b.high!=b.low)).any()):
        raise ValueError('inconsistent availability map')


def acquire(end,n,inventory=False):
    for attempt in range(3):
        # Leave the start of each five-minute bar free of history requests.
        until = time.time()%300
        if until<55 or until>=288:
            time.sleep((56-until)%300)
        try:
            if inventory:
                raw,received=feeds._fetch('okx','market/history-candles',instId=SYMBOL,
                                bar='5m',limit=n,after=end)
                feeds._require(received>=end,'future inventory')
                return inventory_page(raw,end,n)
            return market(end,n)[0]
        except feeds.FeedError as exc:
            why=exc.__cause__
            transient=(isinstance(why,(TimeoutError,ConnectionError))
                     or (isinstance(why,URLError) and not isinstance(why,HTTPError))
                     or (isinstance(why,HTTPError) and why.code in (502,503,504)))
            if not transient or attempt==2:
                raise
            print('transport',end,str(exc),flush=True)
            time.sleep(5+attempt*5)
    raise AssertionError('unreachable')


def collect(cache,offline=False,later_only=False,inventory=False):
    cache.mkdir(exist_ok=True,parents=True)
    m=2 if later_only else 3
    pages,manifest=[],[]
    for i,(end,n) in enumerate(ranges(YEAR*m)):
        path=cache/f'{end}-{n}.json.gz'
        if not path.exists():
            longer=cache/f'{end}-300.json.gz'
            if n<300 and longer.exists():
                # Partial last page of a declared shorter range.
                raw=read(longer)
                if sha(encoded(raw['rows']))!=raw['sha256']:
                    raise ValueError('corrupt earlier page')
                page_frame(raw['rows'],end,300)
                rows=raw['rows'][-n:]
            elif offline:
                raise ValueError('missing archived page '+path.name)
            else:
                rows=acquire(end,n,inventory)
                time.sleep(.5)
            save_once(path,dict(rows=rows,sha256=sha(encoded(rows))))
        packet=read(path)
        rows=packet['rows']
        if packet.get('sha256')!=sha(encoded(rows)):
            raise ValueError('unexpected cache change')
        pages.append(page_frame(rows,end,n))
        manifest.append(dict(end=end,n=n,sha256=packet['sha256']))
        if i%50==0:
            print('OKX history pages',len(pages),pd.Timestamp(end,unit='ms'),flush=True)
    frame=pd.concat(pages[::-1],ignore_index=True)
    (validate_inventory if inventory else validate)(frame)
    if len(frame)!=YEAR*m or frame.t.iat[-1]!=BOUNDARY:
        raise ValueError('incomplete period')
    data=frame.to_csv(index=False,lineterminator='\n').encode()
    return data,dict(pages=manifest,symbol=SYMBOL,start=int(frame.t.iat[0]),
        end=BOUNDARY,n=len(frame),sha256=sha(data),step=STEP)


def checked(path,later_only=False,inventory=False):
    raw=gzip.decompress((path/'bars.csv.gz').read_bytes())
    j=json.loads((path/'archive.json').read_bytes())
    m=2 if later_only else 3
    if (sha(raw)!=j['sha256'] or j['symbol']!=SYMBOL or j['step']!=STEP or
        j['n']!=YEAR*m or j['start']!=BOUNDARY-(YEAR*m-1)*STEP or j['end']!=BOUNDARY):
        raise ValueError('wrong archive')
    frame=pd.read_csv(io.BytesIO(raw),float_precision='round_trip')
    (validate_inventory if inventory else validate)(frame)
    if (list(frame.columns)!=COLUMNS or len(frame)!=j['n']
        or frame.t.iat[-1]!=BOUNDARY):
        raise ValueError('incorrect candles')
    pages=list(ranges(len(frame)))
    if len(j['pages'])!=len(pages):
        raise ValueError('page count')
    idx=len(frame)
    for page,(end,n) in zip(j['pages'],pages):
        rows=[list(r) for r in frame.iloc[idx-n:idx].itertuples(name=None,index=False)]
        if page!=dict(end=end,n=n,sha256=sha(encoded(rows))):
            raise ValueError('individual page mismatch')
        idx-=n
    return frame


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cache',type=Path)
    parser.add_argument('dest',type=Path)
    parser.add_argument('--offline',action='store_true')
    parser.add_argument('--later-only',action='store_true')
    parser.add_argument('--inventory',action='store_true',help='retain zero-activity bars for the availability check only')
    args=parser.parse_args()
    if args.dest.exists():
        raise FileExistsError(args.dest)
    data,manifest=collect(args.cache,args.offline,args.later_only,args.inventory)
    args.dest.mkdir(parents=True,exist_ok=False)
    with (args.dest/'bars.csv.gz').open('xb') as f:
        f.write(gzip.compress(data,mtime=0))
    save_once(args.dest/'archive.json',manifest)
    b=checked(args.dest,args.later_only,args.inventory)
    print(len(b),'bars from',pd.Timestamp(b.t.iat[0],unit='ms'),'to',
        pd.Timestamp(b.t.iat[-1],unit='ms'),manifest['sha256'])


if __name__=='__main__':
    main()

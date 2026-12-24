"""One 48-slot OKX paper replication. All models run before the one shared quote."""
from pathlib import Path
import argparse
import heapq
import json
import sys
import time
from datetime import datetime

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'d3'))
import follow
from follow import d1, d2, candidate, require, ledger, np, pd, market, live, observe, feeds

VERSION = 'V23-confirmation-34740a5'
START = int(datetime.fromisoformat('2026-12-25T01:10:00+00:00').timestamp()*1000)
SLOTS = range(START,START+48*d1.STEP,d1.STEP)
H = ledger.HORIZONS
MODELS = ('d1','d2','d3')
END = SLOTS[-1]+observe.WINDOW+max(H)*60_000+240_000


def frozen():
    lock = HERE/'LOCK.sha256'
    for line in lock.read_text().splitlines():
        value, name = line.split(None,1)
        require(d1.digest(HERE/name)==value, 'changed confirmation file '+name)
    follow.frozen()  # includes the nested D1 & D2 locks
    return d1.digest(lock)


def predict(frame, models):
    both = d2.compare(frame,*models[:2])
    third = candidate.predict(frame,models[1],both['d2']['directions'],models[2])
    return dict(**both,d3=third)


def source_path(folder, bar):
    return folder/'issues'/(ledger.name(bar)+'.json')


def validate(r,lock,at,models=None):
    bar,q,s,t = r['bar'],r['quote'],r['source'],r['issued']
    require(r['version']==VERSION and r['lock']==lock and r['venue']==d2.VENUE
            and r['symbol']==market.SWAP, 'wrong study')
    require(type(bar) is int and bar in SLOTS and type(t) is int and bar<=t<=at
            and t<bar+observe.WINDOW, 'issue window')
    require(set(s['received'])==set(market.SOURCES) and bar<=s['clock']<=t+2000
            and all(bar<=x<=r['requested'] for x in s['received'].values()), 'feed times')
    require(all(type(x) is int for x in [r['requested'],q['trade_id'],q['t'],q['received']])
            and 0<q['trade_id'] and r['requested']<q['received']<=t
            and bar<=q['t']<=q['received']<=t<=q['t']+feeds.QUOTE_AGE
            and 0<r['price']==q['price'] and np.isfinite(r['price']), 'fresh shared quote')
    require(r['columns']==d2.COLS+d2.EXTRA and len(r['bars'])==d1.HISTORY+1
            and all(type(row[0]) is int and row[0]==bar+(j-d1.HISTORY)*d1.STEP
                    and len(row)==len(r['columns']) for j,row in enumerate(r['bars'])), 'input clock')
    for k in MODELS:
        sides = r[k]['directions']
        require(len(sides)==3 and all(type(x) is int and x in (-1,1) for x in sides),
                'invalid direction')
    if models is not None:
        expected = predict(pd.DataFrame(r['bars'],columns=r['columns']),models)
        for k in MODELS:
            require(r[k].keys()==expected[k].keys(), 'unexpected fields')
            for name,values in expected[k].items():
                if name in ('directions','agreement'):
                    require(values==r[k][name], 'decision mismatch')
                else:
                    np.testing.assert_allclose(values,r[k][name],atol=1e-11,rtol=0)
    return r


def originals(folder,models=None):
    lock = frozen()
    for p in sorted((folder/'issues').glob('*.json')):
        r = validate(json.loads(p.read_text()),lock,observe.now(),models)
        require(p==source_path(folder,r['bar']), 'issue filename')
        yield r


def issue(folder,bar,lock,models):
    p = source_path(folder,bar)
    if bar not in SLOTS or not bar<=observe.now()<bar+observe.WINDOW or p.exists():
        return None
    require(lock==frozen(),'study changed')
    b,source = market.snapshot(bar)
    require(b.t.iat[-1]==bar,'unexpected last bar')
    decisions = predict(b,models)
    rows = [list(row) for row in b.itertuples(index=False,name=None)]
    requested = observe.now()
    if requested>=bar+observe.WINDOW:
        return None
    q = market.quote()
    t = observe.now()
    r = dict(version=VERSION,lock=lock,venue=d2.VENUE,symbol=market.SWAP,
             bar=bar,issued=t,requested=requested,quote=q,price=q['price'],
             columns=list(b),bars=rows,source=source,**decisions)
    validate(r,lock,t)
    observe.create(p,r)
    return r


def collect(folder):
    """Use one bounded foreground process. Defer lookups until issue windows have closed."""
    lock,models = frozen(),follow.models()
    signed = {r['bar']:r for r in originals(folder,models)}
    slots = [t for t in SLOTS if t not in signed and t+observe.WINDOW>observe.now()]
    queue = []

    def register(r):
        for h in H:
            if ledger.answer_path(folder,r,h).exists():
                ledger.settle(folder,r,h)
            else:
                # This affects query time only. Actual maturity is always signed_ms + h.
                heapq.heappush(queue,(ledger.due(r,h)+20_000,r['bar'],h,0))

    for r in signed.values():
        register(r)
    live.log('start',lock,len(signed),'existing,',len(slots),'unexpired')
    retry = 0
    while observe.now()<END and (slots or queue):
        at = observe.now()
        # A new observation takes priority over every historical lookup.
        if slots and at>=slots[0]:
            bar = slots[0]
            if at>=bar+observe.WINDOW:
                live.log('skipped',bar)
                slots.pop(0)
                continue
            when = min(bar+observe.WINDOW,max(bar+3000,retry))
            if at<when:
                time.sleep((when-at)/1000)
                continue
            try:
                r = issue(folder,bar,lock,models)
                if r:
                    signed[bar] = r
                    live.log('issued',bar,r['issued'],r['price'],*(r[k]['directions'] for k in MODELS))
                    slots.pop(0)
                    register(r)
                    continue
            except live.ERRORS as e:
                live.log('issue error',bar,str(e))
            retry = observe.now()+4000
            continue
        if queue and queue[0][0]<=at and (not slots or slots[0]-at>45000):
            _,bar,h,count = heapq.heappop(queue)
            try:
                q = ledger.settle(folder,signed[bar],h)
            except live.ERRORS as e:
                live.log('settlement error',bar,h,str(e))
                q = None
            if q:
                live.log('verified',bar,h,q['trade_id'])
            else:
                wait = live.RETRY[min(count,len(live.RETRY)-1)]*1000
                live.log('unverified',bar,h,count+1)
                heapq.heappush(queue,(observe.now()+wait,bar,h,count+1))
            continue
        wake = [END]
        if slots:
            wake.append(slots[0])
        if queue and (not slots or slots[0]-at>45000):
            wake.append(queue[0][0])
        time.sleep(max(0,min(wake)-at)/1000)
    live.log('finished',len(signed),'issued,',len(queue),'unresolved retries')


def check(folder,fetch=False):
    signed = list(originals(folder,follow.models()))
    wanted = {ledger.answer_path(folder,r,h) for r in signed for h in H}
    require(set((folder/'answers').glob('*.json'))<=wanted,'orphaned answer')
    counts = {h:0 for h in H}
    for r in signed:
        for h in H:
            if fetch or ledger.answer_path(folder,r,h).exists():
                counts[h] += int(ledger.settle(folder,r,h) is not None)
    live.log('confirmation',len(signed),'signed, verified',counts)


if __name__=='__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('mode',choices=['collect','check','settle'])
    ap.add_argument('folder',type=Path)
    a = ap.parse_args()
    if a.mode=='collect':
        collect(a.folder)
    else:
        check(a.folder,a.mode=='settle')

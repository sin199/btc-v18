"""Bounded, forward-only OKX research. No model fitting, trading or historical issuance."""
import argparse
import fcntl
import heapq
import json
import math
from datetime import datetime
from http.client import HTTPException
from pathlib import Path
import sys
import time

from d5_model import HERE, HORIZONS, STEP, VERSION, d1, np, pd
from fit import load, predict
from core import COLS, validate as validate_frame

sys.path.insert(0, str(HERE.parent/'paired'))
import feeds
import observe
import market
import ledger
from ledger import require

START = int(datetime.fromisoformat('2026-12-29T11:30:00+00:00').timestamp()*1000)
SLOTS = range(START, START+240*STEP, STEP)
STOP = int(datetime.fromisoformat('2026-12-30T08:32:00+00:00').timestamp()*1000)
LOCK = HERE/'PROSPECT.sha256'
DATA = HERE/'stream'
KEYS = ('d1','d5')
BATCH_SIZE = 5
DELAY = 3_500
RETRY = (15, 60, 180, 900, 3600)


def frozen():
    for line in LOCK.read_text().splitlines():
        expected, filename = line.split(None,1)
        require(d1.digest(HERE/filename)==expected, 'changed dependency '+filename)
    return d1.digest(LOCK)


def source_path(folder, bar):
    return folder/'issues'/(ledger.name(bar)+'.json')


def models():
    return d1.load('okx'), load('okx')


def decisions(frame, weights):
    return {'d1': d1.predict(weights[0], frame), 'd5': predict(weights[1], frame)}


def validate(r, lock, at, models=None):
    bar, t, q, s = r['bar'], r['issued'], r['quote'], r['source']
    require(r['lock']==lock and r['venue']=='okx' and r['symbol']==market.SWAP
            and r['version']==[d1.VERSION,VERSION], 'wrong study')
    stamps = [bar,t,r['requested'],s['clock'],s['received'],q['t'],q['received'],q['trade_id']]
    require(all(type(x) is int and x>0 for x in stamps) and bar in SLOTS
            and bar<=t<=at and t<bar+observe.WINDOW, 'issue window')
    require(bar<=s['received']<=r['requested']<=q['received']<=t
            and bar<=s['clock']<=r['requested']+2000, 'feed timing')
    require(bar<=q['t']<=q['received']<=t<=q['t']+feeds.QUOTE_AGE
            and 0<q['price']==r['price'] and math.isfinite(q['price']), 'starting trade')
    require(r['columns']==COLS and len(r['bars'])==289 and all(
        len(row)==6 and type(row[0]) is int and row[0]==bar+(i-288)*STEP
        for i,row in enumerate(r['bars'])), 'wrong bar window')
    for key in KEYS:
        direction = r[key]['directions']
        require(len(direction)==3 and all(type(x) is int and x in (-1,1) for x in direction),
                'invalid direction')
        scores = np.asarray(r[key]['scores'])
        require(scores.shape==((3,2) if key=='d1' else (3,)) and np.isfinite(scores).all(),
                'invalid margins')
        flags = r[key]['agreement' if key=='d1' else 'strong']
        require(len(flags)==3 and all(type(x) is bool for x in flags), 'invalid flag')
        if key=='d1':
            require(((scores>=0)&(scores<=1)).all() and
                    ((scores[:,0]>.5)==(scores[:,1]>.5)).tolist()==flags, 'D1 votes')
            side = scores.sum(axis=1)>1
        else:
            require(r[key]['version']==VERSION, 'invalid version')
            side = scores>0
        require(np.where(side,1,-1).tolist()==direction, 'direction and margins disagree')
    if models is not None:
        frame = pd.DataFrame(r['bars'],columns=COLS)
        validate_frame(frame)
        expected = decisions(frame, models)
        for key in KEYS:
            require(expected[key].keys()==r[key].keys(), 'unexpected model field')
            for name, value in expected[key].items():
                if name=='scores':
                    np.testing.assert_allclose(r[key][name],value,rtol=0,atol=1e-11)
                else:
                    require(r[key][name]==value, 'model replay mismatch '+name)
    return r


def originals(folder, models=None):
    lock = frozen()
    for p in sorted((folder/'issues').glob('*.json')):
        row = validate(json.loads(p.read_bytes()), lock, observe.now(), models)
        require(p==source_path(folder,row['bar']), 'wrong issue path')
        yield row


def issue(folder, bar, lock, weights):
    path = source_path(folder,bar)
    if bar not in SLOTS or not bar<=observe.now()<bar+observe.WINDOW or path.exists():
        return None
    require(frozen()==lock,'changed study')
    frame = feeds.load_bars('okx')
    source = dict(received=observe.now(), clock=feeds._clock('okx'))
    feeds._require(frame.t.iat[-1]==bar and bar<=source['clock']<bar+STEP, 'wrong live bar')
    outputs = decisions(frame,weights)
    bars = [list(row) for row in frame.itertuples(index=False,name=None)]
    requested = observe.now()
    if requested>=bar+observe.WINDOW:
        return None
    quote = market.quote()
    issued = observe.now()
    if issued>=bar+observe.WINDOW or not bar<=quote['t']<=issued<=quote['t']+feeds.QUOTE_AGE:
        return None
    row = dict(bar=bar, lock=lock, version=[d1.VERSION,VERSION], venue='okx',symbol=market.SWAP,
               source=source, columns=COLS, bars=bars, requested=requested, quote=quote,
               issued=issued, price=quote['price'], **outputs)
    validate(row,lock,issued)
    observe.create(path,row)
    return row


def log(*args):
    print(observe.now(), *args, flush=True)


def network(call, *args):
    try:
        return call(*args)
    except (feeds.FeedError, HTTPException, TimeoutError, ConnectionError) as exc:
        denied = ('HTTP 401','HTTP 403','HTTP 407','HTTP 451','Permission denied')
        if any(part in str(exc) for part in denied) or 'disagrees' in str(exc):
            raise
        log('public request not verified',type(exc).__name__,str(exc)[:120])
        return None


def collect(folder, root):
    import proof
    lock = frozen()
    weights = models()
    n = proof.resume(folder,root)
    queue, rows = [], {}
    def add(row):
        bar = row['bar']
        rows[bar] = row
        for h in HORIZONS:
            p = ledger.answer_path(folder,row,h)
            if p.exists():
                ledger.verify_answer(folder,row,h,json.loads(p.read_bytes()))
            else:
                heapq.heappush(queue,(ledger.due(row,h)+20_000,bar,h,0))
    for r in originals(folder,weights):
        add(r)
    slots = [bar for bar in SLOTS if bar not in rows and observe.now()<bar+observe.WINDOW]
    log('start',lock,len(rows),'already issued,',len(slots),'unexpired,',n,'batches')
    attempt = 0
    # Reserve 30 seconds for the last three REST round-trips.
    while observe.now()<STOP-30_000 and (slots or queue or n*BATCH_SIZE<len(SLOTS)):
        at = observe.now()
        if slots and at>=slots[0]:
            bar = slots[0]
            if at>=bar+observe.WINDOW:
                log('missed',bar)
                slots.pop(0)
                attempt = 0
                continue
            when = min(bar+observe.WINDOW,max(bar+DELAY,attempt))
            if at<when:
                time.sleep((when-at)/1000)
                continue
            row = network(issue,folder,bar,lock,weights)
            if not row:
                attempt = observe.now()+4_000
                continue
            add(row)
            slots.pop(0)
            attempt = 0
            log('issued',bar,row['issued'],len(rows))
            continue
        batch = SLOTS[n*BATCH_SIZE:(n+1)*BATCH_SIZE]
        if batch and (not slots or slots[0]>batch[-1]) and (not slots or slots[0]-at>140_000):
            ack = proof.publish(folder,root,n+1,rows)
            log('confirmed',ack['batch'],ack['commit'],ack.get('activity_ms'))
            n += 1
            continue
        safe = not slots or slots[0]-at>45_000
        if safe and queue and queue[0][0]<=at:
            _,bar,h,k = heapq.heappop(queue)
            trade = network(ledger.settle,folder,rows[bar],h)
            if trade:
                log('verified',bar,h,trade['trade_id'])
            else:
                wait = RETRY[min(k,len(RETRY)-1)]*1000
                heapq.heappush(queue,(observe.now()+wait,bar,h,k+1))
                log('unverified',bar,h,k+1)
            continue
        wake = [STOP-30_000]
        if slots:
            wake.append(slots[0])
        if queue and safe:
            wake.append(queue[0][0])
        time.sleep(max(0,min(wake)-observe.now())/1000)
    log('finished',len(rows),'issued,',n,'batches,',len(queue),'unverified')


def check(folder, replay=False):
    counts = dict.fromkeys(HORIZONS,0)
    expected = set()
    issued = 0
    for row in originals(folder,models() if replay else None):
        issued += 1
        for h in HORIZONS:
            path = ledger.answer_path(folder,row,h)
            if path.exists():
                item = json.loads(path.read_bytes())
                ledger.verify_answer(folder,row,h,item)
                require(item['trade']['cross_received']<=STOP, 'late retrieval')
                counts[h] += 1
                expected.add(path)
    require(set((folder/'answers').glob('*.json'))==expected,'unexpected answer')
    print('issued',issued,'verified',counts)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=('collect','check','replay'))
    parser.add_argument('--base',help='frozen parent of the first batch, required to collect')
    parser.add_argument('--input',type=Path,default=DATA,help='read-only check or replay input')
    args = parser.parse_args()
    if args.mode=='collect':
        import proof
        require(args.input==DATA and args.base and observe.now()<STOP, 'invalid observation')
        with proof.lock_path(DATA).open('a') as guard:
            fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
            collect(DATA,args.base)
    else:
        check(args.input,args.mode=='replay')

"""D3 paper observation. Read only already published-to-disk D1/D2 inputs, never past slots."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import heapq
import json
from pathlib import Path
import time
import candidate
from candidate import d2, d1, np, pd, HERE, require
import feeds
import ledger
import live
import market
import observe

SLOTS = ledger.SLOTS[50:]
LOCK = HERE/'LOCK.sha256'


def frozen():
    for line in LOCK.read_text().splitlines():
        value, filename = line.split(None, 1)
        require(d1.digest(HERE/filename) == value, 'changed D3 file '+filename)
    ledger.frozen()
    return d1.digest(LOCK)


def models():
    return d1.load(d2.VENUE), d2.load(), candidate.load()


def path(folder, bar):
    return folder/'issues'/(ledger.name(bar)+'.json')


def parent(source, bar, at, fitted=None):
    p = path(source, bar)
    row = ledger.validate(json.loads(p.read_text()), ledger.frozen(), at,
                          None if fitted is None else fitted[:2])
    require(row['bar'] == bar, 'wrong D2 original')
    return row, d1.digest(p)


def compute(r, fitted):
    frame = pd.DataFrame(r['bars'], columns=r['columns'])
    return candidate.predict(frame, fitted[1], r['d2']['directions'], fitted[2])


def validate(r, lock, at, source, fitted=None):
    bar, q, t = r['bar'], r['quote'], r['issued']
    require(r['version'] == candidate.VERSION and r['lock'] == lock
            and r['venue'] == d2.VENUE and r['symbol'] == market.SWAP, 'wrong D3 study')
    require(type(bar) is int and bar in SLOTS and type(t) is int and bar <= t <= at
            and t < bar+observe.WINDOW, 'D3 issue window')
    src, digest = parent(source, bar, t, fitted)
    require(r['source_sha256'] == digest and r['source_issued'] == src['issued']
            and all(r[k] == src[k] for k in ('d1', 'd2')), 'D2 link mismatch')
    require(all(type(v) is int for v in (q['t'], q['received'], q['trade_id'], r['requested']))
            and src['issued'] <= r['requested'] < q['received'] <= t
            and src['quote']['t'] <= q['t'] <= q['received'] <= t <= q['t']+feeds.QUOTE_AGE
            and src['quote']['trade_id'] <= q['trade_id']
            and 0 < q['price'] == r['price'] and np.isfinite(q['price']), 'invalid D3 quote')
    if q['trade_id'] == src['quote']['trade_id']:
        require(all(q[k] == src['quote'][k] for k in ('t','price')), 'same trade changed')
    v = r['d3']
    require(len(v['directions']) == 3 and all(type(s) is int and s in (-1, 1)
            for s in v['directions']), 'invalid D3 directions')
    for key in ('logits','base','removed','added','hours'):
        require(len(v[key]) == (2 if key == 'hours' else 3) and np.isfinite(v[key]).all(),
                'invalid D3 components')
    if fitted is not None:
        expected = compute(src, fitted)
        require(expected['directions'] == v['directions'], 'D3 decision mismatch')
        for k in expected.keys()-{'directions'}:
            np.testing.assert_allclose(v[k], expected[k], rtol=0, atol=1e-11)
    return r


def issue(source, folder, bar, fitted, lock):
    at = observe.now()
    p = path(folder, bar)
    if (bar not in SLOTS or not bar <= at < bar+observe.WINDOW
            or p.exists() or not path(source,bar).exists()):
        return None
    require(frozen() == lock, 'lock changed')
    src, digest = parent(source,bar,at,fitted)
    decision = compute(src, fitted)
    requested = observe.now()
    if requested >= bar+observe.WINDOW:
        return None
    quote = market.quote()
    at = observe.now()
    row = dict(version=candidate.VERSION, lock=lock, venue=d2.VENUE, symbol=market.SWAP,
               bar=bar, issued=at, source_sha256=digest, source_issued=src['issued'],
               requested=requested, quote=quote, price=quote['price'], d1=src['d1'],
               d2=src['d2'], d3=decision)
    validate(row,lock,at,source)
    observe.create(p,row)
    return row


def originals(source, folder, fitted=None):
    lock = frozen()
    for p in sorted((folder/'issues').glob('*.json')):
        r = validate(json.loads(p.read_text()),lock,observe.now(),source,fitted)
        require(p == path(folder,r['bar']), 'D3 filename')
        yield r


def collect(source, folder):
    lock, fitted = frozen(), models()
    rows = {r['bar']:r for r in originals(source,folder,fitted)}
    slots = [bar for bar in SLOTS if bar not in rows and bar+observe.WINDOW > observe.now()]
    queue = []

    def remember(row):
        for h in ledger.HORIZONS:
            if ledger.answer_path(folder,row,h).exists():
                ledger.settle(folder,row,h)  # verify existing trade pair from disk
            else:
                # Avoid concurrent queries from the main arm. Maturity is still issued + h.
                heapq.heappush(queue,(ledger.due(row,h)+50_000, row['bar'], h, 0))

    for r in rows.values():
        remember(r)
    live.log('D3 start',lock,len(rows),'existing,',len(slots),'unexpired')
    retry, pending = 0, None
    with ThreadPoolExecutor(max_workers=1) as worker:
        while observe.now() < live.END and (slots or queue or pending):
            now = observe.now()
            if slots and now >= max(retry,slots[0]+3_000):
                bar = slots[0]
                if now >= bar+observe.WINDOW:
                    live.log('missed',bar)
                    slots.pop(0)
                    continue
                try:
                    r = issue(source,folder,bar,fitted,lock)
                    if r:
                        live.log('issued',bar,r['issued'],r['price'],r['d3']['directions'])
                        rows[bar] = r
                        slots.pop(0)
                        remember(r)
                        continue
                    retry = observe.now()+200
                except live.ERRORS as e:
                    live.log('issue error',bar,str(e))
                    retry = observe.now()+2000
            if pending and pending.done():
                try:
                    trade = pending.result()
                except live.ERRORS as e:
                    live.log('settlement error',active,h,str(e))
                    trade = None
                if trade:
                    live.log('verified',active,h,trade['trade_id'])
                else:
                    delay = live.RETRY[min(retries,len(live.RETRY)-1)]*1000
                    live.log('unverified',active,h,retries+1)
                    heapq.heappush(queue,(observe.now()+delay,active,h,retries+1))
                pending = None
            if not pending and queue and observe.now() >= queue[0][0]:
                _,active,h,retries = heapq.heappop(queue)
                pending = worker.submit(ledger.settle,folder,rows[active],h)
            wake = [live.END]
            if slots:
                wake.append(max(slots[0]+3000,retry))
            if pending:
                wake.append(observe.now()+250)
            elif queue:
                wake.append(queue[0][0])
            time.sleep(max(0,min(wake)-observe.now())/1000)
    live.log('D3 finished',len(rows),'issued,',len(queue),'unresolved retries')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('mode',choices=['collect','settle','check'])
    ap.add_argument('source',type=Path,help='D2 study folder')
    ap.add_argument('folder',type=Path,help='separate D3 study folder')
    args = ap.parse_args()
    require(args.folder.resolve() != args.source.resolve(), 'need separate D3 folder')
    if args.mode == 'collect':
        return collect(args.source,args.folder)
    rows = list(originals(args.source,args.folder,models()))
    counts = {h:0 for h in ledger.HORIZONS}
    for r in rows:
        for h in ledger.HORIZONS:
            if args.mode == 'check' and not ledger.answer_path(args.folder,r,h).exists():
                continue
            counts[h] += int(ledger.settle(args.folder,r,h) is not None)
    live.log('D3',len(rows),'issued, verified',counts)


if __name__ == '__main__':
    main()

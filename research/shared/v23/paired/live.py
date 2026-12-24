"""A bounded paper-only run. No Git, account, messaging, or scheduling service."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import heapq
from http.client import HTTPException
from pathlib import Path
import time
import d2
from d2 import d1, VENUE
import ledger as book
from observe import now, WINDOW
from feeds import FeedError

END = book.LAST+WINDOW+max(book.HORIZONS)*60_000+120_000
RETRY = (15, 60, 180, 900, 3600)
ERRORS = (ValueError, OSError, FeedError, HTTPException)


def log(*args):
    print(now(), *args, flush=True)


def schedule(queue, folder, r):
    for h in book.HORIZONS:
        path = book.answer_path(folder,r,h)
        if path.exists():
            book.settle(folder,r,h)  # verifies existing evidence without changing it
        else:
            heapq.heappush(queue,(book.due(r,h)+17_000,r['bar'],h,0))


def collect(folder):
    lock = book.frozen()
    models = (d1.load(VENUE), d2.load())
    rows = {r['bar']:r for r in book.originals(folder,models)}
    queue, inflight = [], None
    for r in rows.values():
        schedule(queue,folder,r)
    slots = [bar for bar in book.SLOTS if bar not in rows and now() < bar+WINDOW]
    attempt = 0
    log('start', lock, len(rows), 'existing,', len(slots), 'unexpired slots')
    with ThreadPoolExecutor(max_workers=1) as worker:
        while now() < END and (slots or queue or inflight):
            if slots and now() >= max(attempt, slots[0]+3_000):
                bar = slots[0]
                if now() >= bar+WINDOW:
                    log('skipped',bar)
                    slots.pop(0)
                    continue
                try:
                    r = book.issue(folder,models,lock)
                    if r:
                        book.require(r['bar'] == bar,'clock jump')
                        rows[bar] = r
                        log('issued',bar,r['issued'],r['price'],r['d1']['directions'],r['d2']['directions'])
                        slots.pop(0)
                        schedule(queue,folder,r)
                        continue
                except ERRORS as e:
                    log('issue error',bar,str(e))
                attempt = now()+4_000
            if inflight and inflight.done():
                try:
                    trade = inflight.result()
                except ERRORS as e:
                    log('settlement error',active,h,str(e))
                    trade = None
                if trade:
                    log('verified',active,h,trade['trade_id'])
                else:
                    wait = RETRY[min(retries,len(RETRY)-1)]*1000
                    log('unverified',active,h,'attempt',retries+1)
                    heapq.heappush(queue,(now()+wait,active,h,retries+1))
                inflight = None
            if not inflight and queue and queue[0][0] <= now():
                _,active,h,retries = heapq.heappop(queue)
                inflight = worker.submit(book.settle,folder,rows[active],h)
            wake = [END]
            if slots:
                wake.append(max(slots[0]+3_000,attempt))
            if inflight:
                wake.append(now()+250)
            elif queue:
                wake.append(queue[0][0])
            time.sleep(max(0,min(wake)-now())/1000)
    log('finished',len(rows),'issued,',len(queue),'unresolved retries')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=['collect','settle','check'])
    ap.add_argument('folder',type=Path)
    args = ap.parse_args()
    if args.mode == 'collect':
        collect(args.folder)
        return
    records = list(book.originals(args.folder,(d1.load(VENUE),d2.load())))
    counts = {h:0 for h in book.HORIZONS}
    for r in records:
        for h in book.HORIZONS:
            if args.mode == 'check' and not book.answer_path(args.folder,r,h).exists():
                continue
            try:
                counts[h] += int(book.settle(args.folder,r,h) is not None)
            except FeedError as e:
                if args.mode == 'check':
                    raise
                log('feed error',r['bar'],h,e)
    log(len(records),'issued, verified', counts)


if __name__ == '__main__':
    main()

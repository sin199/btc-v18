"""Shared-price, same-clock, exclusive pair ledger. An expiry never edits an issue."""
from datetime import datetime
import json
import numpy as np
import pandas as pd
import d2
from d2 import d1, HERE, VENUE
import feeds
import market
import observe

START = int(datetime.fromisoformat('2026-12-24T02:10:00+00:00').timestamp()*1000)
SLOTS = range(START, START+264*d1.STEP, d1.STEP)
LAST = SLOTS[-1]
HORIZONS = d1.HORIZONS
LOCK = HERE/'LOCK.sha256'


def require(value, message):
    if not value:
        raise ValueError(message)


def frozen():
    for line in LOCK.read_text().splitlines():
        value, filename = line.split(None, 1)
        require(d1.digest(HERE/filename) == value, 'changed file '+filename)
    return d1.digest(LOCK)


def name(bar):
    return f'{VENUE}-{bar}'


def validate(r, lock, at, models=None):
    bar, q = r['bar'], r['quote']
    require(r['lock'] == lock and r['version'] == [d1.VERSION, d2.VERSION]
            and r['venue'] == VENUE and r['symbol'] == market.SWAP, 'wrong study')
    require(type(bar) is int and bar in SLOTS and bar <= r['issued'] <= at
            and r['issued'] < bar+observe.WINDOW, 'issue window')
    require(set(r['source']['received']) == set(market.SOURCES)
            and bar <= r['source']['clock'] <= r['issued']+2000
            and all(bar <= t <= q['received'] for t in r['source']['received'].values()),
            'bar metadata')
    require(bar <= q['t'] <= q['received'] <= r['issued'] <= q['t']+feeds.QUOTE_AGE
            and 0 < q['price'] == r['price'] and np.isfinite(q['price'])
            and feeds._integer(q['trade_id']) == q['trade_id'], 'starting trade')
    require(r['columns'] == d2.COLS+d2.EXTRA and len(r['bars']) == d1.HISTORY+1
            and r['bars'][-1][0] == bar, 'input window')
    require(all(type(row[0]) is int and row[0] == bar+(i-d1.HISTORY)*d1.STEP
                for i,row in enumerate(r['bars'])), 'input clock')
    for k in ['d1','d2']:
        sides = r[k]['directions']
        require(len(sides) == 3 and all(type(s) is int and s in (-1, 1) for s in sides),
                'invalid directions')
        score = np.array(r[k]['scores'])
        require(score.shape == ((3, 2) if k == 'd1' else (3,))
                and ((0 <= score) & (score <= 1)).all(), 'invalid model scores')
    if models is not None:
        frame = pd.DataFrame(r['bars'], columns=r['columns'])
        check = d2.compare(frame, *models)
        for k in ('d1','d2'):
            require(check[k]['directions'] == r[k]['directions'], 'side mismatch')
            np.testing.assert_allclose(check[k]['scores'], r[k]['scores'], rtol=0, atol=1e-11)
        require(check['d1']['agreement'] == r['d1']['agreement'], 'D1 votes mismatch')
    return r


def issue(folder, models, lock):
    now = observe.now()
    bar = now//d1.STEP*d1.STEP
    path = folder/'issues'/(name(bar)+'.json')
    if bar not in SLOTS or now >= bar+observe.WINDOW or path.exists():
        return None
    require(frozen() == lock, 'study lock changed')
    b, source = market.snapshot(bar)
    require(b.t.iat[-1] == bar, 'wrong final bar')
    decisions = d2.compare(b, *models)
    # Materialize the full inputs before taking the common reference trade.
    bars = [list(row) for row in b.itertuples(index=False, name=None)]
    quote = market.quote()
    at = observe.now()
    row = dict(lock=lock, version=[d1.VERSION, d2.VERSION], venue=VENUE, symbol=market.SWAP,
               bar=bar, issued=at, source=source, quote=quote, price=quote['price'],
               columns=list(b), bars=bars, **decisions)
    validate(row, lock, at)
    observe.create(path, row)
    return row


def originals(folder, models=None):
    lock = frozen()
    for path in sorted((folder/'issues').glob('*.json')):
        r = validate(json.loads(path.read_text()), lock, observe.now(), models)
        require(path.name == name(r['bar'])+'.json', 'issue filename')
        yield r


def due(r,h):
    require(h in HORIZONS, 'unknown horizon')
    return r['issued'] + h*60_000


def answer_path(folder,r,h):
    return folder/'answers'/f"{name(r['bar'])}-{h}.json"


def verify_answer(folder,r,h,item):
    at = observe.now()
    deadline = due(r,h)
    src = folder/'issues'/(name(r['bar'])+'.json')
    require(item['sha256'] == d1.digest(src) and item['horizon'] == h
            and item['due'] == deadline <= at, 'wrong issue or maturity')
    trade = item['trade']
    market.valid_trade(trade, deadline, at)
    require(trade['received'] <= trade['cross_received'] <= at
            and trade['previous_trade_id'] >= r['quote']['trade_id'], 'invalid cross-check')
    return trade


def settle(folder,r,h):
    path = answer_path(folder,r,h)
    deadline = due(r,h)
    if path.exists():
        return verify_answer(folder,r,h,json.loads(path.read_text()))
    if observe.now() < deadline:
        return None
    trade = market.first(deadline)
    if trade is None:
        return None
    src = folder/'issues'/(name(r['bar'])+'.json')
    require(json.loads(src.read_text()) == r, 'changed issue')
    item = dict(sha256=d1.digest(src), horizon=h, due=deadline, trade=trade)
    verify_answer(folder,r,h,item)
    observe.create(path,item)
    return trade

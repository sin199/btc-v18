"""OKX public feeds for D2. Reject incomplete clocks, inputs and trade pairs."""
from concurrent.futures import ThreadPoolExecutor
import math
import pandas as pd
from d2 import COLS, EXTRA, VENUE, d1
import feeds

SWAP = d1.SYMBOL[VENUE]
SOURCES = {
    'swap': ('market/candles', SWAP),
    'index': ('market/index-candles', 'BTC-USDT'),
    'mark': ('market/mark-price-candles', SWAP),
}
check, integer, positive = feeds._require, feeds._integer, feeds._positive


def parse(kind, rows, bar):
    check(isinstance(rows, list), 'malformed page')
    result = {}
    for row in rows:
        swap = kind == 'swap'
        check(isinstance(row, list) and len(row) == (9 if swap else 6), 'bad record')
        t = integer(row[0]) + d1.STEP
        check(t % d1.STEP == 0 and t <= bar+d1.STEP, 'bad candle clock')
        if not bar-d1.HISTORY*d1.STEP <= t <= bar:
            continue
        check(t not in result and row[-1] == '1', f'duplicate or unconfirmed {kind}')
        o, h, l, c = map(positive, row[1:5])
        check(l <= min(o,c) <= max(o,c) <= h, 'bad OHLC')
        if swap:
            positive(row[5])
            v = positive(row[6])
            wap = positive(row[7])/v
            check(l-.01 <= wap <= h+.01, 'bad swap VWAP')
            result[t] = [t,o,h,l,c,v,wap]
        else:
            result[t] = c
    check(len(result) == 1+d1.HISTORY, f'gapped {kind}')
    return result


def snapshot(bar):
    clock = feeds._clock(VENUE)
    check(bar <= clock < bar+d1.STEP, 'unexpected exchange time')

    def get(kind):
        path, symbol = SOURCES[kind]
        data, received = feeds._fetch(VENUE, path, instId=symbol, bar='5m', limit=300)
        check(bar <= received < bar+d1.STEP, 'response outside bar')
        return parse(kind, data, bar), received

    with ThreadPoolExecutor(max_workers=3) as pool:
        pages = dict(zip(SOURCES, pool.map(get, SOURCES)))
    swap, index, mark = (pages[k][0] for k in SOURCES)
    data = [swap[t]+[index[t],mark[t]] for t in sorted(swap)]
    times = {k: v[1] for k,v in pages.items()}
    return pd.DataFrame(data, columns=COLS+EXTRA), dict(clock=clock, received=times)


def quote():
    rows, received = feeds._fetch(VENUE, 'market/trades', instId=SWAP, limit=1)
    number, t, price = feeds._trade(VENUE, feeds._one(rows))
    check(0 <= received-t <= feeds.QUOTE_AGE, 'stale or future start')
    return dict(trade_id=number,t=t,price=price,received=received)


def valid_trade(trade, due, at):
    for key in ('previous_t', 'previous_trade_id', 'trade_id', 't', 'received'):
        integer(trade[key])
    for key in ('price', 'previous_price'):
        check(math.isfinite(trade[key]) and trade[key] > 0, 'invalid trade price')
    check(trade['trade_id'] == trade['previous_trade_id']+1
          and trade['previous_t'] < due <= trade['t'] <= due+feeds.WINDOW
          and trade['t'] <= trade['received'] <= at, 'invalid expiry pair')


def first(due):
    """Use the D1 settlement procedure and independently retain the predecessor price."""
    pair = feeds.settlement(VENUE, due)
    if not pair:
        return None
    # Bound both ends. OKX before alone returns the latest page.
    data, received = feeds._fetch(VENUE, 'market/history-trades', instId=SWAP, type=1,
                                  before=pair['previous_trade_id']-1, after=pair['trade_id']+1, limit=2)
    check(isinstance(data, list) and len(data) == 2, 'pair by ID unavailable')
    prev, end = sorted(feeds._trade(VENUE, row) for row in data)
    check(prev[:2] == (pair['previous_trade_id'], pair['previous_t'])
          and end == (pair['trade_id'], pair['t'], pair['price']), 'trade evidence disagrees')
    trade = dict(**pair, previous_price=prev[2], cross_received=received)
    valid_trade(trade, due, feeds._now())
    return trade

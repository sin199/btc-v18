"""Validate and replay the two matched public OKX streams."""
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
import asyncio
import json
import math
import time

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

SYMBOL = 'BTC-USDT-SWAP'
URLS = {
    'books': 'wss://ws.okx.com/ws/v5/public',
    'trades-all': 'wss://ws.okx.com/ws/v5/business',
}
WIDTH = 120_000
MAX_FRAMES = 30_000
MAX_FRAME_BYTES = 196_608


def now_ms():
    return time.time_ns() // 1_000_000


class NoEvidence(ValueError):
    pass


class AccessDenied(NoEvidence):
    pass


def insist(condition, reason):
    if not condition:
        raise NoEvidence(reason)


def number(value):
    try:
        n = Decimal(value)
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise NoEvidence('invalid decimal') from exc
    insist(n.is_finite() and n >= 0, 'invalid decimal')
    return n


@dataclass
class Replay:
    rows: list = field(default_factory=list)
    bids: dict = field(default_factory=dict)
    asks: dict = field(default_factory=dict)
    seq: int | None = None
    last_ns: int = -1
    received: int = -1

    @staticmethod
    def levels(ladder, delta):
        checked = set()
        for cell in delta:
            insist(isinstance(cell, list) and len(cell) >= 2, 'invalid order-book level')
            price, size = map(number, cell[:2])
            insist(price > 0 and price not in checked, 'invalid order-book price')
            checked.add(price)
            if size:
                ladder[price] = size
            else:
                ladder.pop(price, None)

    def book(self, action, data):
        ts = int(data['ts'])
        previous, seq = int(data['prevSeqId']), int(data['seqId'])
        if self.seq is None:
            insist(action == 'snapshot' and previous == -1, 'book snapshot missing')
        else:
            insist(action == 'update' and previous == self.seq and seq >= previous,
                    'order-book sequence break or reset')
            if seq == previous:
                insist(not data['bids'] and not data['asks'], 'change with no new book sequence')
        self.levels(self.bids, data['bids'])
        self.levels(self.asks, data['asks'])
        insist(self.bids and self.asks, 'one side of the order book is missing')
        bid, ask = max(self.bids), min(self.asks)
        insist(bid < ask, 'locked or crossed book')
        insist(not self.rows or ts >= self.rows[-1]['t'], 'book time reversed')
        self.seq = seq
        self.rows.append({'t': ts, 'seq': seq, 'bid': float(bid), 'ask': float(ask)})

    def trade(self, data):
        ts, ident = int(data['ts']), int(data['tradeId'])
        px, amount = float(number(data['px'])), float(number(data['sz']))
        insist(data['instId'] == SYMBOL and data['side'] in ('buy', 'sell') and ident > 0,
                'invalid trade')
        insist(math.isfinite(px) and math.isfinite(amount) and px > 0 and amount > 0, 'invalid trade size or price')
        insist(not self.rows or (ident == self.rows[-1]['id'] + 1 and ts >= self.rows[-1]['t']),
                'trade ID gap, duplicate or reversed time')
        self.rows.append({'t': ts, 'id': ident, 'side': 1 if data['side'] == 'buy' else -1,
                          'price': px, 'size': amount})

    def accept(self, channel, packet):
        rx, ns, data = packet
        insist(isinstance(rx, int) and isinstance(ns, int) and rx > 0 and ns >= self.last_ns,
                'invalid received clock')
        insist(rx >= self.received - 200, 'device clock reversed')
        self.received, self.last_ns = rx, ns
        if data.get('event') == 'error':
            raise NoEvidence('exchange rejected the public subscription')
        if 'event' in data:
            return
        insist(data.get('arg') == {'channel': channel, 'instId': SYMBOL}, 'wrong instrument or channel')
        batch = data['data']
        insist(isinstance(batch, list) and len(batch) == 1, 'expected one update per packet')
        (item,) = batch
        insist(0 < int(item['ts']) <= rx + 2_000, 'market time outside clock bound')
        if channel == 'books':
            self.book(data['action'], item)
        else:
            self.trade(item)


def replay_stream(channel, packets):
    insist(channel in URLS and len(packets) <= MAX_FRAMES, 'invalid stream')
    state = Replay()
    for packet in packets:
        state.accept(channel, packet)
    return state.rows


def before_bar(bar, books, trades):
    """Take only the complete 120 s inputs available before the issue."""
    first = bar - WIDTH
    features = []
    for name, rows in (('books', books), ('trades-all', trades)):
        prior = [r for r in rows if r['t'] < bar]
        insist(prior and prior[0]['t'] < first and prior[-1]['t'] >= bar - 2_000 and rows[-1]['t'] >= bar,
                name + ' has no contiguous coverage of the feature window')
        features.append(prior)
    return features


async def listen(channel, stop, packets):
    """Keep one connection epoch. A gap or disconnect invalidates this window."""
    url = URLS[channel]
    try:
        async with connect(url, open_timeout=8, close_timeout=1, ping_interval=None,
                           max_size=MAX_FRAME_BYTES, max_queue=128) as ws:
            request = {'op': 'subscribe', 'args': [{'channel': channel, 'instId': SYMBOL}]}
            await ws.send(json.dumps(request))
            while True:
                remaining = stop - time.monotonic()
                if remaining <= 0:
                    return
                try:
                    message = await asyncio.wait_for(ws.recv(), min(12, remaining))
                except TimeoutError:
                    if remaining <= 12:
                        return
                    await ws.send('ping')
                    continue
                stamp, ns = now_ms(), time.monotonic_ns()
                if message == 'pong':
                    continue
                data = json.loads(message)
                insist(isinstance(data, dict), 'invalid message')
                packets.append([stamp, ns, data])
                insist(len(packets) < MAX_FRAMES, 'too many messages for a window')
                if data.get('event') == 'error':
                    if str(data.get('code')) in ('60005', '60009', '60011'):
                        raise AccessDenied(channel + ' access rejected')
                    raise NoEvidence(channel + ' subscription refused')
    except InvalidStatus as exc:
        if exc.response.status_code in (401, 403, 418, 451):
            raise AccessDenied(f'{channel} HTTP {exc.response.status_code}') from exc
        raise NoEvidence(f'{channel} HTTP {exc.response.status_code}') from exc
    except (OSError, TimeoutError, ConnectionClosed) as exc:
        raise NoEvidence(channel + ' connection ended before collection finished') from exc


async def take(bar):
    begin = now_ms()
    packets = {channel: [] for channel in URLS}
    monotonic_begin = time.monotonic_ns()
    stop = time.monotonic() + (bar + 5_000 - begin) / 1000
    tasks = [listen(channel, stop, packets[channel]) for channel in URLS]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    end = now_ms()
    insist(abs(end - begin - (time.monotonic_ns() - monotonic_begin) / 1_000_000) < 300,
            'device clock changed during capture')
    for r in results:
        if isinstance(r, AccessDenied):
            raise r
    failures = {k: str(r) for k, r in zip(URLS, results) if isinstance(r, Exception)}
    return {'bar': bar, 'begin': begin, 'end': end, 'packets': packets, 'failures': failures}


def feature_inputs(source):
    if source['failures']:
        raise NoEvidence('incomplete WebSocket stream')
    rows = []
    for channel in URLS:
        packets = source['packets'][channel]
        insist(all(source['begin'] <= packet[0] <= source['end'] for packet in packets),
                'receive time outside captured interval')
        rows.append(replay_stream(channel, packets))
    return before_bar(source['bar'], *rows)

"""Independent offline verification of the previously immature B14 final alerts."""
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime, timezone
from decimal import Decimal as D
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
STEP = 300_000
T = 1798847100000  # 2027-01-01 23:45 UTC
BEGIN, END, SETTLE = T - 27 * STEP, T + 37 * STEP, 1798848000000
URL = {
    'bn-candles': f'https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT&interval=5m&startTime={BEGIN}&endTime={END-1}&limit=64',
    'okx-candles': f'https://www.okx.com/api/v5/market/history-candles?instId=BTC-USDT-SWAP&bar=5m&after={END}&limit=64',
    'bn-funding': f'https://fapi.binance.com/fapi/v1/fundingRate?symbol=BTCUSDT&startTime={BEGIN}&endTime={END}&limit=5',
    'okx-funding': f'https://www.okx.com/api/v5/public/funding-rate-history?instId=BTC-USDT-SWAP&after={END}&limit=3',
    'okx-mark': f'https://www.okx.com/api/v5/market/history-mark-price-candles?instId=BTC-USDT-SWAP&bar=5m&after={SETTLE}&limit=1',
}


def write(p, rows):
    with p.open('w', newline='') as fd:
        w = csv.DictWriter(fd, fieldnames=rows[0], lineterminator='\n')
        w.writeheader()
        w.writerows(rows)


def fetch(dst):
    dst.mkdir(parents=True, exist_ok=True)
    def get(name):
        raw = subprocess.check_output(['curl', '-q', '-fsSL', '--retry', '2', '--max-time', '30', URL[name]])
        assert json.loads(raw)
        (dst/(name+'.json')).write_bytes(raw)
        return dict(name=name, sha256=hashlib.sha256(raw).hexdigest(), url=URL[name])
    with ThreadPoolExecutor(max_workers=5) as pool:
        write(dst/'sources.csv', list(pool.map(get, URL)))


def load(src):
    data = {}
    with (src/'sources.csv').open() as f:
        for source in csv.DictReader(f):
            name = source['name']
            raw = (src/(name+'.json')).read_bytes()
            assert source['url']==URL[name] and hashlib.sha256(raw).hexdigest()==source['sha256']
            r = json.loads(raw)
            if name.startswith('okx'):
                assert r['code']=='0'
                r = r['data']
                if name in ('okx-candles','okx-mark'):
                    assert all(row[-1]=='1' for row in r)
                    r = r[::-1]
            data[name] = r
    assert data.keys()==URL.keys()
    return data


def utc(t):
    return datetime.fromtimestamp(t//1000, timezone.utc).strftime('%Y-%m-%dT%H:%MZ')


def evaluate(r, data):
    v, side = r['venue'], int(r['Flow'])
    assert side==int(r['B13']) and side in (-1,1)
    lo, hi = D(r['lo']), D(r['hi'])
    candles = data[v+'-candles']
    assert [int(a[0]) for a in candles]==list(range(BEGIN, END, STEP))
    if v=='bn':
        assert all(row[6] == row[0]+STEP-1 for row in candles)
        rate, = data['bn-funding']
        assert rate['symbol']=='BTCUSDT' and abs(int(rate['fundingTime'])-SETTLE)<1000
        mark,fund = D(rate['markPrice']),D(rate['fundingRate'])
    else:
        rate, = [row for row in data['okx-funding'] if BEGIN<=int(row['fundingTime'])<END]
        assert rate['instId']=='BTC-USDT-SWAP' and int(rate['fundingTime'])==SETTLE
        markrow, = data['okx-mark']
        assert int(markrow[0])+STEP==SETTLE
        mark,fund = D(markrow[4]),D(rate['realizedRate'])
    bars = [tuple(map(D, row[1:5])) for row in candles]
    assert all(0<low<=min(o,c)<=max(o,c)<=high for o,high,low,c in bars)
    assert max(b[1] for b in bars[:24])==hi and min(b[2] for b in bars[:24])==lo
    assert all(b[1]<=hi and b[2]>=lo for b in bars[24:27])
    assert bars[26][3]==D(r['price'])
    a = T + STEP
    row = dict(venue=v,t=T,signal_utc=utc(T),arrival=a,arrival_utc=utc(a),
               lo=lo,hi=hi,B13=r['B13'],Flow=r['Flow'],price=r['price'])
    if bars[27][1]>hi or bars[27][2]<lo:
        return dict(row,state='expired',strict=0)
    p = bars[27][3]
    stop,target = p*(1-side*D('.005')),p*(1+side*D('.01'))
    first,lead=0,-1
    for j,(_,h,l,_) in enumerate(bars[28:52]):
        if h>hi or l<lo:
            first=2 if h>hi and l<lo else (1 if h>hi else -1)
            lead=j*5
            break
    for k,(o,h,l,c) in enumerate(bars[28:]):
        if (l<=stop if side>0 else h>=stop):
            state='stop'
            px=min(o,stop) if side>0 else max(o,stop)
            break
        if (h>=target if side>0 else l<=target):
            state='target'
            px=target
            break
        state='timeout'
        px=c
    closed=a+(k+1)*STEP
    strict = int(state=='target' and first==side and 5<=lead<=5*k)
    cost = side*mark*fund*10000/p if a<SETTLE<=closed else D(0)

    def net(fee,slip):
        entry_fill = p*(1+D(slip*side)/10000)
        exit_fill = px*(1-D(slip*side)/10000)
        return (10000*side*(exit_fill-entry_fill)-fee*(entry_fill+exit_fill))/p-cost

    return dict(row,entry=p,stop=stop,target=target,first=first,lead=lead,
                first_start_utc=utc(a+lead*60000) if first else '',state=state,exit=px,
                closed=closed,exit_candle_end_utc=utc(closed),strict=strict,
                end30=bars[33][3],correct30=int((bars[33][3]-p)*side>0),
                rate=fund,mark=mark,charge=cost,net=net(5,2),stress=net(10,5))


def main():
    import argparse
    p=argparse.ArgumentParser()
    p.add_argument('--locked', type=Path, default=ROOT.parent/'locked.csv.gz')
    p.add_argument('--out', type=Path)
    p.add_argument('--fetch', type=Path)
    args=p.parse_args()
    assert hashlib.sha256(args.locked.read_bytes()).hexdigest()=='08ca3abb62af25df85c2d27bdeb64bd179d699d47d4a7a490d3f0f355c6ee40e'
    with gzip.open(args.locked, 'rt') as stream:
        alerts=[r for r in csv.DictReader(stream)
                if SETTLE-36*STEP<=int(r['t'])<SETTLE and any(int(r[x]) for x in ('B13','Flow','Scout'))]
    assert sorted((r['venue'],int(r['t'])) for r in alerts)==[('bn',T),('okx',T)]
    if args.fetch:
        fetch(args.fetch)
    data=load(args.fetch or ROOT/'raw')
    rows=[evaluate(r,data) for r in alerts]
    if args.out:
        write(args.out,rows)
    else:
        with (ROOT/'result.csv').open() as f:
            assert list(csv.DictReader(f))==[{k:str(v) for k,v in row.items()} for row in rows]
    print('checked',len(rows),'venue observations at one locked time')


if __name__=='__main__':
    main()

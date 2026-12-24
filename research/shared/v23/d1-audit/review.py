"""Read-only V23 D1 research snapshot. Only committed OKX issues are eligible."""
import argparse
import csv
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
from urllib.request import Request, urlopen
from urllib.parse import urlencode

HERE = Path(__file__).resolve().parent
D1 = HERE.parent / 'forward'
sys.path.insert(0, str(D1))
import observe
import feeds
import model
import pandas as pd

ORIGINS = {1797831900000: '676b17f84bd5ee348c942c719bfcf605dcf2d079',
           1797832200000: '4e264662237e3bf263af363f25823094270d5d4d'}
NAME = 'BTC-USDT-SWAP'
URL = 'https://www.okx.com/api/v5/market/history-trades?'
H = (30, 45, 60)


def require(test, reason):
    if not test:
        raise ValueError(reason)


def now():
    return time.time_ns() // 1000000


def issue(bar):
    original = D1 / 'ledger/issues' / f'okx-{bar}.json'
    sha = ORIGINS[bar]
    name = 'research/shared/v23/forward/ledger/issues/' + original.name
    data = subprocess.check_output(['git', 'show', sha + ':' + name], cwd=HERE)
    stamp = int(subprocess.check_output(['git', 'show', '-s', '--format=%ct', sha], cwd=HERE))*1000
    require(data == original.read_bytes(), 'issue changed')
    row = observe.read_call(original)
    require(row['issued'] <= stamp+999 < row['issued'] + 1800000, 'publication timing')
    require(row['venue']=='okx' and row['symbol']==NAME and row['bars'][-1]['t']==bar, 'venue/clock')
    weights = model.load('okx')
    python = model.predict(weights, pd.DataFrame(row['bars']))
    js = (D1/'features.js').read_text() + '\n' + (D1/'direction.js').read_text()
    js += "\nconsole.log(JSON.stringify(predict(...JSON.parse(require('fs').readFileSync(0,'utf8')))))"
    node = json.loads(subprocess.check_output(['node','-e',js],input=json.dumps([weights,row['bars']]).encode()))
    for answer in [python, node]:
        for field in ['directions','agreement']:
            require(answer[field]==row[field], 'direction mismatch')
        require(max(abs(answer['scores'][j][k]-row['scores'][j][k])
                    for j in range(3) for k in range(2)) < 1e-10, 'score mismatch')
    return row, hashlib.sha256(data).hexdigest(), stamp


def endpoint(kind, after):
    return URL + urlencode(dict(instId=NAME,type=kind,after=after,limit=100))


def page(url):
    req = Request(url, headers={"User-Agent": "BTC-V23-Research/1.0", "Cache-Control": "no-cache"})
    with urlopen(req, timeout=10) as r:
        require(r.status==200 and r.geturl()==url,'unexpected response')
        payload = json.load(r)
    require(payload['code']=='0' and isinstance(payload['data'], list),'bad API response')
    return payload['data']


def pair(trades, due):
    seq = []
    for r in trades:
        require(r['instId']==NAME and 0 < Decimal(r['px']) < Decimal('Infinity')
                and 0 < Decimal(r['sz']) < Decimal('Infinity'), 'trade fields')
        seq.append((int(r['tradeId']),int(r['ts']),r['px']))
    seq.sort()
    for prev, cur in zip(seq,seq[1:]):
        require(cur[0]>prev[0] and cur[1]>=prev[1],'ordering')
    for prev, cur in zip(seq,seq[1:]):
        if prev[1]<due<=cur[1]:
            require(cur[0]==prev[0]+1 and cur[1]<=due+15000,'gap or late fill')
            return prev,cur
    return None


def capture(due):
    # Start near the deadline to avoid paging through 15s of heavy volume.
    # Expand to the full allowance only when that first second has no trade.
    require(now()>due+15000,'cannot fetch future outcomes')
    pages, trades = [], []
    link=endpoint(2,due+1001)
    for _ in range(12):
        chunk=page(link)
        if link==endpoint(2,due+1001) and not any(int(x['ts'])>=due for x in chunk):
            pages.append(link)
            link=endpoint(2,due+15001)
            continue
        require(len(chunk)>0,'empty page')
        pages.append(link)
        trades.extend(chunk)
        proof=pair(trades,due)
        if proof:
            break
        if min(int(r['ts']) for r in chunk)<due:
            raise ValueError('no timely trade')
        link=endpoint(1,min(int(r['tradeId']) for r in chunk))
    require(proof is not None,'pagination exhausted')
    ids={x[0] for x in proof}
    raw=[r for r in trades if int(r['tradeId']) in ids]
    reference=feeds.settlement('okx',due)
    require(reference is not None,'original settlement unavailable')
    return dict(pages=pages, adjacent=raw, reference=reference, retrieved=now())


def validate(row, j, item, cutoff):
    due=row['issued']+H[j]*60000
    require(due+15000<cutoff and due<=item['retrieved']<=now(),'maturity')
    require(item['pages'][0] in (endpoint(2,due+15001),endpoint(2,due+1001)),'wrong query')
    previous, answer=pair(item['adjacent'],due)
    q=item['reference']
    require((q['previous_trade_id'],q['previous_t'],q['trade_id'],q['t'])==
            (previous[0],previous[1],answer[0],answer[1]),'conflicting prints')
    require(Decimal(str(q['price']))==Decimal(answer[2]) and q['received']<=item['retrieved'],'quote mismatch')
    result=observe.adjudicate(row,j,q)
    movement=Decimal(answer[2])-Decimal(str(row['price']))
    require(result['correct']==(movement*row['directions'][j]>0),'outcome mismatch')
    return dict(status='verified',exit=answer[2],trade_delay_ms=answer[1]-due,
                correct=int(result['correct']),always_up=int(movement>0),always_down=int(movement<0))


def replay(record):
    cutoff=record['asof']
    require(0<cutoff<=now(),'invalid clock')
    events=[]
    for bar in ORIGINS:
        row,digest,stamp=issue(bar)
        require(record['issues'][str(bar)]==digest and stamp<=cutoff,'unbound issue')
        for j,h in enumerate(H):
            due=row['issued']+h*60000
            data=dict(bar=bar,issued=row['issued'],published=stamp,quote_age_ms=row['issued']-row['quote']['t'],
                      price=row['price'],minutes=h,direction=row['directions'][j],due=due)
            key=f'{bar}-{h}'
            if cutoff<=due+15000:
                require(key not in record['evidence'],'unripe evidence')
                data.update(status='pending' if cutoff<due else 'in_grace')
            elif key not in record['evidence']:
                data.update(status='missing')
            else:
                data.update(validate(row,j,record['evidence'][key],cutoff))
            events.append(data)
    return events


def run(out, offline):
    if offline:
        record=json.loads((out/'proof.json').read_text())
    else:
        record=dict(asof=now(),issues={},evidence={})
        for bar in ORIGINS:
            row,digest,_=issue(bar)
            record['issues'][str(bar)]=digest
            for h in H:
                due=row['issued']+h*60000
                if due+15000 < record['asof']:
                    try:
                        record['evidence'][f'{bar}-{h}']=capture(due)
                    except (OSError, ValueError, feeds.FeedError) as e:
                        print('missing',bar,h,e,file=sys.stderr)
    events=replay(record)
    if not offline:
        out.mkdir(exist_ok=False)
        (out/'proof.json').write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n')
        with (out/'results.csv').open('x',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for row in events for k in row)),lineterminator='\n')
            writer.writeheader()
            writer.writerows(events)
    with (out/'results.csv').open() as f:
        actual=[{k:v for k,v in row.items() if v} for row in csv.DictReader(f)]
    require(actual==[{k:str(v) for k,v in row.items()} for row in events],'results mismatch')
    print(datetime.fromtimestamp(record['asof']/1000, timezone.utc).isoformat())
    for r in events:
        print(r['bar'],r['minutes'],r['status'],r.get('exit'),r.get('correct'))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('out',type=Path)
    parser.add_argument('--offline',action='store_true')
    args=parser.parse_args()
    run(args.out,args.offline)

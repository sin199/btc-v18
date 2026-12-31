"""Dedicated D7 forward scoring from previously verified real trade pairs. No issuance or network."""
import argparse
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
import csv
import hashlib
import json
import math
from pathlib import Path
import subprocess
import time

import numpy as np

HERE = Path(__file__).resolve().parent
FIRST = 1798707600000
STEP = 300000
SLOTS = tuple(FIRST+i*STEP for i in range(265))
CUTOFF = int(datetime(2027,1,1,8,20,tzinfo=timezone.utc).timestamp()*1000)
HORIZONS = (30, 45, 60)
CLOCKS = {'display': 0, 'first': 0, 'delay2': 2, 'delay5': 5}
MODELS = ('d1', 'g2', 'd7', 'g3')
CONTROLS = ('up', 'down', 'trend', 'fade')
FUNDING_MS = 8*3600000
CST = timezone(timedelta(hours=8))
SEED = 20261231
REPS = 10000


def require(test, why):
    if not test:
        raise ValueError(why)


def rate(hits, n):
    return None if not n else hits/n


def mean(values):
    nums = [x for x in values if x is not None]
    return None if not nums else math.fsum(nums)/len(nums)


def beijing(ms):
    return datetime.fromtimestamp(ms/1000,CST).isoformat(timespec='milliseconds') if ms is not None else ''


def read(path):
    return json.loads(path.read_bytes())


def verify(folder):
    out = subprocess.check_output(['node', str(HERE/'verify.mjs'), str(folder.resolve())], cwd=HERE)
    return json.loads(out)


@dataclass
class Observation:
    bar: int
    issue: dict
    digest: str
    points: dict


def inputs(folder, asof):
    """Accept a fixed snapshot, keep the original issue hash and each observed trade timestamp."""
    rows = {}
    defects = {}
    for bar in SLOTS:
        name = f'okx-{bar}.json'
        origin = folder/'issues'/name
        receipt = folder/'receipts'/name
        missing = folder/'missing'/name
        if not origin.exists():
            if missing.exists():
                m = read(missing)
                if m['recorded'] <= asof:
                    defects[bar] = m['reason']
            continue
        if not receipt.exists():
            defects[bar] = 'no receipt'
            continue
        r = read(receipt)
        if r['saved']>asof:
            continue
        if not r['valid']:
            defects[bar] = 'late receipt'
            continue
        data = origin.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        require(r['hash']==digest, 'receipt digest')
        issue = json.loads(data)
        require(issue['bar']==bar and r['issued']==issue['issued'], 'clock mismatch')
        points = {}
        for f in sorted((folder/'pairs').glob(f'{bar}-*.json')):
            p = read(f)
            require(p['issueSha256']==digest and p['bar']==bar and p['offset'] not in points,
                    'unbound or duplicate pair')
            if p['pages'][-1]['received']<=asof:
                points[p['offset']] = p['next']
        rows[bar] = Observation(bar, issue, digest, points)
    return rows, defects


def extra_mark(folder, asof):
    path = folder/'final-funding-mark.json'
    if not path.exists():
        return None
    p = read(path)
    event = 1798790400000
    if p['received'] > asof:
        return None
    url = ('https://www.okx.com/api/v5/market/mark-price-candles?'
           f'instId=BTC-USDT-SWAP&bar=5m&after={event}&limit=1')
    require(p['url']==url and p['status']==200 and p['purpose']=='fees only' and p['event']==event and
            event+90000<=p['requested']<=p['received']<=CUTOFF and
            hashlib.sha256(p['body'].encode()).hexdigest()==p['sha256'], 'invalid mark evidence')
    data=json.loads(p['body'])
    require(data['code']=='0' and len(data['data'])==1,'invalid mark data')
    row=data['data'][0]
    require(len(row)==6 and int(row[0])+STEP==event and row[5]=='1','mark not confirmed at funding')
    o,h,l,c=map(float, row[1:5])
    require(math.isfinite(h) and 0<l<=min(o,c)<=max(o,c)<=h,'invalid mark values')
    return event,c


def funding(folder, observations, asof):
    file = folder/'funding.json'
    if not file.exists():
        return {}
    page = read(file)['pages'][0]
    if page['received'] > asof:
        return {}
    rates = {}
    for r in json.loads(page['body'])['data']:
        ts = int(r['fundingTime'])
        require(r['instId']=='BTC-USDT-SWAP' and ts not in rates and ts%FUNDING_MS==0,
                'unexpected OKX funding schedule')
        rate0 = float(r['realizedRate'])
        require(math.isfinite(rate0) and abs(rate0)<.1, 'bad funding rate')
        rates[ts] = rate0
    result = {}
    for item in observations.values():
        if not item.issue['g3']:
            continue
        for p in item.issue['source']:
            if '/mark-price-candles?' not in p['url']:
                continue
            for row in json.loads(p['body'])['data']:
                t = int(row[0])+STEP
                if t not in rates or t<FIRST or t>SLOTS[-1]+66*60000:
                    continue
                mark = float(row[4])
                require(row[-1]=='1' and math.isfinite(mark) and mark>0, 'invalid funding mark')
                require(t not in result or result[t]['mark']==mark,'conflicting mark at funding time')
                result.setdefault(t,dict(rate=rates[t], mark=mark, sourceBar=item.bar))
    extra = extra_mark(folder,asof)
    if extra and extra[0] in rates:
        t,mark=extra
        require(t not in result, 'final mark already covered')
        result[t]=dict(rate=rates[t], mark=mark, sourceFile='final-funding-mark.json')
    return result


def charge(fees, start, end, price):
    cost = 0.
    for t in range((start//FUNDING_MS+1)*FUNDING_MS, end+1, FUNDING_MS):
        if t not in fees:
            return None
        cost += fees[t]['rate']*fees[t]['mark']/price*10000
    return cost


def row_for(item, h, clock, fees, asof):
    i = HORIZONS.index(h)
    issue, points = item.issue, item.points
    call = issue['calls'][i]
    issued = issue['issued']
    q = issue['quote']
    delay = CLOCKS[clock]
    start_at = issued+delay*60000
    due = start_at+h*60000
    start = (dict(id=q['trade_id'], t=q['t'],price=q['price']) if clock=='display'
             else points.get(delay))
    end = points.get(delay+h)
    votes = {k:call[k] for k in MODELS}
    votes.update(up=1,down=-1,trend=call['trend'],fade=-call['trend'])
    row = dict(bar=item.bar,slot=issue['slot'],issued=issued,clock=clock,horizon=h,
               targetStart=start_at,due=due,start=start,end=end,votes=votes,
               g2Reason=call['g2Reason'],g3Reason=call['g3Reason'],
               actual=None,gross=None,funding=None,exit15=None,cost15=None,path=None,
               state='pending' if asof<due+19000 else 'missing')
    if clock=='display':
        early = points.get(15)
        if early:
            row['exit15'] = (early['price']/start['price']-1)*10000
            row['cost15'] = charge(fees,issued,early['t'],start['price'])
        path = [points.get(k) for k in range(5,h+1,5)]
        if all(path):
            row['path'] = [0.]+[(p['price']/start['price']-1)*10000 for p in path]
    if start and end:
        require(start['id']<end['id'] and start['t']<end['t'], 'out of sequence')
        # Ties are wrong for either direction. Compare prices before computing returns.
        a,b = start['price'],end['price']
        row.update(state='verified',actual=int(b>a)-int(a>b),gross=(b/a-1)*10000,
                   funding=charge(fees,max(start_at,start['t']),end['t'],a))
    return row


def eligible(obs, h):
    chosen, after = set(), 0
    for bar in SLOTS:
        if bar in obs and obs[bar].issue['issued']>=after:
            chosen.add(bar)
            after = obs[bar].issue['issued']+h*60000+15000
    return chosen


def table(obs, fees, asof):
    separate = {h:eligible(obs,h) for h in HORIZONS}
    groups = {}
    for h in HORIZONS:
        for clock in CLOCKS:
            data = [row_for(obs[t],h,clock,fees,asof) for t in SLOTS if t in obs]
            for row in data:
                row['separate'] = row['bar'] in separate[h]
            groups[h,clock] = data
    return groups


def has(row, method):
    return row['votes'][method] in (-1,1)


def hit(row, method):
    return row['actual'] is not None and has(row,method) and row['votes'][method]==row['actual']


def compare(rows, method, other):
    common = [r for r in rows if has(r,other)]
    a = sum(hit(r,method) for r in common)
    b = sum(hit(r,other) for r in common)
    fixed = sum(hit(r,method) and not hit(r,other) for r in common)
    broken = sum(not hit(r,method) and hit(r,other) for r in common)
    require(a-b==fixed-broken,'invalid pairing')
    return dict(n=len(common),correct=a,comparator=b,corrected=fixed,broken=broken,delta=a-b,
                gain=rate(a-b,len(common)),disagree=sum(r['votes'][method]!=r['votes'][other] for r in common))


def direction(rows, method):
    valid = [r for r in rows if r['votes'][method] is not None]
    signals = [r for r in valid if has(r,method)]
    watches = [r for r in valid if not has(r,method) and r['state']=='verified']
    checked = [r for r in signals if r['state']=='verified']
    n = len(checked)
    side = lambda r:r['votes'][method]
    hits = sum(hit(r,method) for r in checked)
    pending = sum(r['state']=='pending' for r in signals)
    miss = len(signals)-pending-n
    stats = dict(available=len(valid),absent=len(rows)-len(valid),calls=len(signals),
                 watch=len(valid)-len(signals),coverage=rate(len(signals),len(valid)),
                 checked=n,correct=hits,accuracy=rate(hits,n),pending=pending,missing=miss,
                 verification=rate(n,len(signals)),low=rate(hits,n+miss),high=rate(hits+miss,n+miss),
                 skippedD1Right=sum(hit(r,'d1') for r in watches),
                 skippedD1Wrong=sum(not hit(r,'d1') for r in watches))
    stats['sides'] = {}
    for d,k in [(1,'long'),(-1,'short')]:
        subset = [r for r in checked if side(r)==d]
        ok = sum(hit(r,method) for r in subset)
        stats['sides'][k]=dict(n=len(subset),correct=ok,accuracy=rate(ok,len(subset)),
                                calls=sum(side(r)==d for r in signals))
    stats['same']={k:sum(hit(r,k) for r in checked) for k in CONTROLS+('d1',)}
    stats['paired']={k:compare(checked,method,k) for k in MODELS if k!=method}
    stats['exclusive']={}
    for k in ('g2','g3'):
        if k==method:
            continue
        solo=[r for r in checked if r['votes'][k]==0]
        stats['exclusive'][k]=dict(n=len(solo),correct=sum(hit(r,method) for r in solo))
    return stats


def economics(rows, method):
    output={}
    votes = [r for r in rows if has(r,method)]
    for tag,key,charge_key in [('expiry','gross','funding'),('fixed15','exit15','cost15')]:
        eligible = [r for r in votes if r[key] is not None]
        returns = [r['votes'][method]*r[key] for r in eligible]
        after = [r['votes'][method]*(r[key]-r[charge_key]) for r in eligible if r[charge_key] is not None]
        result = dict(n=len(returns),priced=len(after),gross=mean(returns))
        for cost in (14,30):
            result[f'net{cost}']=mean([x-cost for x in after])
            result[f'profitable{cost}']=sum(x>cost+1e-8 for x in after)
        output[tag]=result
    paths = [[r['votes'][method]*x for x in r['path']] for r in votes if r['path'] is not None]
    peaks = [max(p) for p in paths]
    output['path']=dict(n=len(paths),favourable=mean(peaks),adverse=mean([-min(p) for p in paths]),
                        reach14=sum(x+1e-8>=14 for x in peaks),reach30=sum(x+1e-8>=30 for x in peaks))
    return output


def checks(rows):
    return {k:dict(direction(rows,k),economics=economics(rows,k)) for k in MODELS}


def resample(n):
    # Circular moving blocks include missed slots and preserve both clocks in each draw.
    rng = np.random.default_rng(SEED)
    starts = rng.integers(0,n,size=(REPS,math.ceil(n/24),1))
    indices = ((starts+np.arange(24))%n).reshape(REPS,-1)[:,:n]
    weights = np.zeros((REPS,n),dtype=np.int32)
    np.add.at(weights, (np.arange(REPS)[:,None],indices),1)
    return weights


def intervals(rows, weights):
    if weights is None:
        return {}
    metrics = {}
    for method in ['g2','g3']:
        for other in [None,'d1','up','down','trend','fade']+(['g2'] if method=='g3' else []):
            den = np.zeros(weights.shape[1],dtype=np.int32)
            num = np.zeros_like(den)
            for r in rows:
                if r['state']!='verified' or not has(r,method):
                    continue
                if other=='g2' and not has(r,other):
                    continue
                i = r['slot']-1
                den[i]=1
                num[i]=int(hit(r,method))-(int(hit(r,other)) if other else 0)
            d = weights @ den
            a = weights @ num
            m = d>0
            if m.any():
                lo,hi = np.quantile(a[m]/d[m],[.025,.975]).tolist()
            else:
                lo=hi=None
            key = method+('_minus_'+other if other else '')
            metrics[key] = dict(low=lo, high=hi, usable=int(m.sum()))
    return metrics


def judge(details, complete, missing):
    result = {}
    for clock in ['delay2','delay5']:
        s = details[30,clock]['all']['g3']
        paired = s['paired']['g2']
        flags = dict(atLeast70=s['checked']>0 and s['correct']*10>=s['checked']*7,
                     atLeast50=s['checked']>=50, twoSided=min(v['n'] for v in s['sides'].values())>=10,
                     common30=paired['n']>=30, beatsG2=paired['delta']>0,
                     beatsBaselines=s['correct']>max(s['same'].values()),
                     collected=missing*20<=len(SLOTS),
                     verified95=s['calls']>0 and s['checked']*20>=s['calls']*19)
        result[clock]=dict(tests=flags,passed=all(flags.values()) if complete else None)
    result['passed'] = all(result[c]['passed'] for c in ['delay2','delay5']) if complete else None
    return result


def statistics(obs,defects,fees,asof,final=False,bootstrap=True):
    groups = table(obs,fees,asof)
    closed = [b for b in SLOTS if b+90000<=asof or b in obs]
    n = len(closed)
    missed = n-len(obs)
    bad_aux = sum(o.issue['g3'] is None for o in obs.values())
    if final:
        require(n==len(SLOTS) and asof>=SLOTS[-1]+66*60000 and
                all(asof>=x.issue['issued']+65*60000+19000 for x in obs.values()), 'last trade not mature')
    w = resample(n) if n and bootstrap and final else None
    details = {}
    for key, rows in groups.items():
        details[key]=dict(all=checks(rows),separate=checks([r for r in rows if r['separate']]),
                          intervals=intervals(rows,w))
    metadata = dict(planned=len(SLOTS),elapsed=n,missingIssues=missed,issues=len(obs),
                    missingInputs=bad_aux,available=len(obs)-bad_aux,asOf=asof,final=final,
                    funding=fees,defects=dict(Counter(defects.values())),
                    observationsPerBlock=24,bootstrapDraws=REPS if w is not None else 0)
    result = dict(summary=metadata,
                  outcome=judge(details,final,missed+bad_aux),
                  comparisons={str(h):{clock:details[h,clock] for clock in CLOCKS} for h in HORIZONS})
    return result, groups


def export(out,result,groups,obs,defects):
    out.mkdir(parents=True,exist_ok=False)
    (out/'report.json').write_text(json.dumps(result,indent=2,sort_keys=True,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf8')
    summary=result['summary']
    with (out/'issues.csv').open('x',encoding='utf8',newline='') as f:
        w=csv.writer(f,lineterminator='\n')
        w.writerow(['slot','bar','beijing','issued','status','sha256','trade_id','quote_ms','price','age_ms'])
        for i,b in enumerate(SLOTS):
            item=obs.get(b)
            if item is None:
                w.writerow([i+1,b,beijing(b),'',defects.get(b,'unobserved' if i<summary['elapsed'] else 'not yet'),'','','','',''])
                continue
            q=item.issue['quote']
            w.writerow([i+1,b,beijing(b),item.issue['issued'],'valid' if item.issue['g3'] else 'no auxiliary input',
                        item.digest,q['trade_id'],q['t'],q['price'],item.issue['issued']-q['t']])
    with (out/'observations.csv').open('x',encoding='utf8',newline='') as f:
        w=csv.writer(f,lineterminator='\n')
        w.writerow(['slot','bar','issued','clock','horizon','target_start','due','entry_id','entry_ms','entry',
                    'exit_id','exit_ms','exit','status','actual',*MODELS,'trend','g2_reason','g3_reason',
                    'separate','move_bp','long_funding_bp','exit15_long_bp','exit15_long_funding_bp',
                    'unoriented_path_bp'])
        for rows in groups.values():
            for r in rows:
                start=r['start'] or {}
                end=r['end'] or {}
                w.writerow([r[k] for k in ['slot','bar','issued','clock','horizon','targetStart','due']]+
                           [p.get(k) for p in (start,end) for k in ('id','t','price')]+
                           [r['state'],r['actual'],*(r['votes'][k] for k in MODELS),r['votes']['trend'],
                            r['g2Reason'],r['g3Reason'],int(r['separate']),r['gross'],r['funding'],r['exit15'],
                            r['cost15'],json.dumps(r['path'],separators=(',',':')) if r['path'] else ''])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ledger',type=Path)
    parser.add_argument('out',type=Path)
    parser.add_argument('--asof',type=int)
    parser.add_argument('--final',action='store_true')
    args=parser.parse_args()
    now=time.time_ns()//1000000
    asof=min(CUTOFF,now) if args.asof is None else args.asof
    require(asof<=now and asof<=CUTOFF,'invalid asof')
    stats=verify(args.ledger)
    obs,defects=inputs(args.ledger,asof)
    fees=funding(args.ledger,obs,asof)
    require(len(obs)<=stats['verified'],'unverified input')
    result,groups=statistics(obs,defects,fees,asof,args.final)
    export(args.out,result,groups,obs,defects)
    print(json.dumps(result['summary'],ensure_ascii=False))
    for clock in CLOCKS:
        for h in HORIZONS:
            values=result['comparisons'][str(h)][clock]['all']
            print(clock,h,' '.join(f"{k} {v['correct']}/{v['checked']} pending {v['pending']} missing {v['missing']}"
                                   for k,v in values.items()))


if __name__=='__main__':
    main()

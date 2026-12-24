"""Compare only pairs that were actually issued. Audit trade IDs across all OKX ledgers."""
import argparse
import bisect
import csv
from decimal import Decimal
import gzip
from hashlib import sha256
import json
from pathlib import Path
from statistics import median

H = (30,45,60)


def check(ok,msg):
    if not ok:
        raise ValueError(msg)


def read(file):
    return json.loads(file.read_bytes(),parse_float=Decimal)


def digest(file):
    return sha256(file.read_bytes()).hexdigest()


class Tape:
    def __init__(self):
        self.ticks = {}
        self.crossings = []
        self.end_ids = []
        self.count = 0

    def add(self,num,t,price):
        check(type(num) is int and type(t) is int and min(num,t,price)>0,'invalid trade')
        check(self.ticks.setdefault(num,(t,price))==(t,price),f'conflicting OKX trade {num}')
        self.count += 1

    def pair(self,q,due,terminal):
        for prefix in ('previous_',''):
            self.add(q[prefix+'trade_id'],q[prefix+'t'],q[prefix+'price'])
        check(q['trade_id']==q['previous_trade_id']+1 and q['previous_t']<due<=q['t']<=due+15000,
              'missing adjacent trade')
        self.crossings.append((due,q['trade_id']))
        if terminal:
            self.end_ids.append(q['trade_id'])

    def verify(self):
        ids = sorted(self.ticks)
        times = [self.ticks[n][0] for n in ids]
        check(times==sorted(times),'nonmonotone trade times')
        for due,trade in self.crossings:
            i = bisect.bisect_left(times,due)
            check(0<i<len(ids) and ids[i]==trade and ids[i-1]==trade-1,'crossing changed')
        return dict(trade_references=self.count,distinct_trades=len(ids),
                    checked_crossings=len(self.crossings),outcomes=len(self.end_ids),
                    distinct_end_trades=len(set(self.end_ids)))


def read_extra(path):
    if path.is_dir():
        for f in sorted(path.glob('*.json')):
            yield read(f)
    else:
        with gzip.open(path,'rt') as f:
            for line in f:
                yield json.loads(line,parse_float=Decimal)


def ledger(folder,tape,cache=None):
    calls,answers,keys = {},{},{}
    for path in sorted((folder/'issues').glob('*.json')):
        r = read(path)
        t,q = r['bar'],r['quote']
        check((r['venue'],r['symbol'])==('okx','BTC-USDT-SWAP') and t not in calls
              and path.stem==f'okx-{t}' and q['price']==r['price'],'issue mismatch')
        tape.add(q['trade_id'],q['t'],q['price'])
        key = digest(path)
        keys[path.stem+'-0'] = (key,r['issued'],q['trade_id'])
        calls[t] = dict(sha=key,time=r['issued'],quote=q,
                        src=r.get('source_sha256'),parent=r.get('source_issued'),
                        sides=[r[k]['directions'] for k in ('d1','d2','d3') if k in r])
        for h in H:
            file = folder/'answers'/f'{path.stem}-{h}.json'
            if not file.exists():
                continue
            a = read(file)
            check(a['horizon']==h and a['sha256']==key and a['due']==r['issued']+h*60000,
                  'mislinked maturity')
            tape.pair(a['trade'],a['due'],True)
            answers[t,h] = a['trade']
            keys[file.stem] = (digest(file),None,a['trade']['trade_id'])
    check(len(answers)==len(list((folder/'answers').glob('*.json'))),'unmatched answer')
    seen = set()
    for d in read_extra(cache or folder/'crosscheck.jsonl.gz'):
        k = d['key']
        check(k in keys and k not in seen and d['sha256']==keys[k][0],'unknown auxiliary check')
        seen.add(k)
        page = d['page']['ticks']
        check(keys[k][2] in {u[0] for u in page},'trade not in lookup')
        for n,t,price in page:
            tape.add(n,t,price)
        if keys[k][1] is not None:
            tape.pair(d['open'],keys[k][1],False)
    return calls,answers,dict(issued=len(calls),outcomes=len(answers),extra=len(seen),
             extra_missing=len(keys)-len(seen),distinct_end_trades=len({q['trade_id'] for q in answers.values()}))


def compare(main,later):
    a,first,_ = main
    b,second,_ = later
    rows,stats = [],{}
    for t,r in b.items():
        check(t in a and r['src']==a[t]['sha'] and a[t]['time']==r['parent']<r['time']
              and a[t]['sides']==r['sides'][:2],'changed forecast between clocks')
    for j,h in enumerate(H):
        current = []
        for t in sorted(b):
            if (t,h) not in first or (t,h) not in second:
                continue
            old,new = a[t],b[t]
            p,q = old['quote'],new['quote']
            u,v = first[t,h],second[t,h]
            d2,d3 = new['sides'][1][j],new['sides'][2][j]
            x,y = u['price']-p['price'],v['price']-q['price']
            flag = lambda z:(z>0)-(z<0)
            aa,ab,bb = int(x*d2>0),int(y*d2>0),int(y*d3>0)
            current.append(dict(bar=t,horizon=h,delay_ms=new['time']-old['time'],
                      same_start=int(p['trade_id']==q['trade_id']),same_end=int(u['trade_id']==v['trade_id']),
                      abs_start=abs(p['price']-q['price']),abs_end=abs(u['price']-v['price']),
                      actual_main=flag(x),actual_later=flag(y),changed_actual=int(flag(x)!=flag(y)),
                      d2=d2,d3=d3,d2_original=aa,d2_later=ab,d3_later=bb,clock=ab-aa,direction=bb-ab))
        rows.extend(current)
        def values(key):
            return [r[key] for r in current]
        info = {k:sum(values(k)) for k in ('same_start','same_end','changed_actual','d2_original',
                                           'd2_later','d3_later','clock','direction')}
        info.update(verified_both=len(current),issued_both=len(b))
        for k in ('clock','direction'):
            info[k+'_rescued'] = values(k).count(1)
            info[k+'_broken'] = values(k).count(-1)
        for k in ('abs_start','abs_end','delay_ms'):
            z = values(k)
            info[k+'_max'] = float(max(z)) if z else None
            info[k+'_median'] = float(median(z)) if z else None
        check(info['d3_later']-info['d2_original']==info['clock']+info['direction'],'attribution')
        stats[str(h)] = info
    return rows,stats


if __name__=='__main__':
    ap = argparse.ArgumentParser()
    for key in ('main','later','out'):
        ap.add_argument(key,type=Path)
    ap.add_argument('--common',type=Path)
    for key in ('main','later','common'):
        ap.add_argument('--'+key+'-cache',type=Path)
    a = ap.parse_args()
    tape = Tape()
    batches = {k:ledger(getattr(a,k),tape,getattr(a,k+'_cache'))
               for k in ('main','later','common') if getattr(a,k)}
    pairs,stats = compare(batches['main'],batches['later'])
    summary = dict(all=tape.verify(),studies={k:v[-1] for k,v in batches.items()},clocks=stats)
    a.out.mkdir(parents=True,exist_ok=False)
    (a.out/'combined.json').write_text(json.dumps(summary,indent=2,allow_nan=False)+'\n')
    if pairs:
        with (a.out/'attribution.csv').open('x',newline='') as out:
            w = csv.DictWriter(out,fieldnames=list(pairs[0]),lineterminator='\n')
            w.writeheader()
            w.writerows(pairs)
    print(summary['all'])
    for h,s in stats.items():
        print(h,'paired',s['verified_both'],'labels changed',s['changed_actual'],
              'clock net',s['clock'],'D3 net',s['direction'])

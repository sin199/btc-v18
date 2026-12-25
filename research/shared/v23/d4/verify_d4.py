"""Standalone verifier for a D4 evidence folder. Python standard library only.

Reads raw records, checks quoted and adjacent trades, expiry clocks, first-version
manifest links and the core tables. No exchange, model or evaluation imports.
The independent Git byte comparison is performed separately by d4score.py.
"""
import csv
from decimal import Decimal
from hashlib import sha256
import json
import math
from pathlib import Path
import sys
import time

START=1798201800000
STEP=300000
N=4032
SLOTS=range(START,START+N*STEP,STEP)
H=(30,45,60)
MODELS=('d1','d2','d3','d4')
CONTROLS=('d1','d2','d3','up','down','trend','fade')
ROOT='4ba414b2350f33deaddfbb4f992f4c03b422c90b'
LOCK='74cad2c8ad94f90244c07dbfbb32684badc3aba853441c017e059c72acc61348'
CUTS=(.22939773678309175,.2338559515628324,.2592538331337118)


def check(ok,why):
    if not ok:
        raise ValueError(why)


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def read(p):
    return json.loads(p.read_bytes(),parse_float=Decimal)


def sign(a,b):
    return int(a>b)-int(a<b)


def source(p,t,at):
    r=read(p)
    time0,q,meta=r['issued'],r['quote'],r['source']
    check((r['version'],r['symbol'],r['venue'],r['lock'],r['bar'])==
          ('V23-D4','BTC-USDT-SWAP','okx',LOCK,t),'wrong study or slot')
    check(t<=q['t']<=q['received']<=time0<=at and time0<t+90000 and
          time0-q['t']<=5000 and 0<q['price']==r['price'] and q['trade_id']>0,'initial price')
    check(t<=meta['clock']<=time0+2000 and set(meta['received'])=={'swap','mark','index','taker'}
          and all(t<=u<=r['requested']<=q['received'] for u in meta['received'].values()),
          'initial clock')
    bars=r['bars']
    check(r['columns']==['t','open','high','low','close','volume','vwap','index_px','mark_px']
          and len(bars)==289 and len(r['taker'])==24,'inputs')
    for i,(stamp,o,high,low,c,vol,wap,index,mark) in enumerate(bars):
        check(t-stamp==(288-i)*STEP and 0<low<=min(c,o)<=max(c,o)<=high
              and min(vol,wap,index,mark)>0 and low-Decimal('.01')<=wap<=high+Decimal('.01'),'bar')
    for row,(stamp,sell,buy) in zip(bars[-25:-1],r['taker'],strict=True):
        sizes=[Decimal(sell),Decimal(buy)]
        check(int(stamp)+STEP==row[0] and min(sizes)>=0 and
              all(abs(v-round(v,2))<Decimal('.000001') for v in sizes) and
              abs(sum(sizes)/100-row[5])<=Decimal('.0000001'),'flow')
    for k in MODELS:
        check(len(r[k]['directions'])==3 and set(r[k]['directions'])<={1,-1},'sides')
    ref=next((sign(bars[-1][4],bars[-1-n][4]) for n in (12,6,3,1,24,72)
              if bars[-1][4]!=bars[-1-n][4]),1)
    m=r['d4']
    check(ref==m['reference'],'D4 reference')
    for j in range(3):
        a=1 if sum(map(float,r['d1']['scores'][j]))>1 else -1
        b=sign(r['d2']['scores'][j],Decimal('.5')) or a
        c=sign(r['d3']['logits'][j],0) or b
        z=(float(m['linear'][j])+float(m['tree'][j]))/2
        d=ref if z>0 else -ref
        check([a,b,c,d]==[r[k]['directions'][j] for k in MODELS] and
              math.isfinite(z) and z==float(m['continuation_logits'][j]) and
              (abs(z)>=CUTS[j]) is m['strong'][j],'stored scores and sides')
    return r


def proof(folder,at):
    prev={'commit':ROOT}
    pins={}
    acks=read(folder/'receipts.json')
    check(len(acks)<=807,'receipt count')
    for i,ack in enumerate(acks,1):
        f=read(folder/'batches'/f'{i:03}.json')
        check(f['previous']==prev and f['batch']==ack['batch']==i and f['lock']==LOCK,
              'broken batch link')
        check([x['bar'] for x in f['forecasts']]==list(SLOTS[(i-1)*5:i*5]),'batch order')
        count=0
        for item in f['forecasts']:
            t=item['bar']
            path=folder/'issues'/f'okx-{t}.json'
            if item.get('missing'):
                check(not path.exists() and t+90000<=at,'late replacement')
                continue
            count+=1
            r=read(path)
            issue=r['issued']
            check(item['sha256']==digest(path) and item['price']==r['price'] and item['issued']==issue
                  and all(item[k]==r[k]['directions'] for k in MODELS) and item['strong']==r['d4']['strong'],
                  'manifest does not match original')
            git,confirmed,date=ack['git_ms'],ack['confirmed_ms'],ack.get('http_date_ms')
            check(issue<=confirmed<=at and issue<=git+999 and git<=confirmed,'proof time')
            early=date is not None and date<=at and all(issue<=u<issue+1800000 for u in
                                                         (git+999,confirmed,date+999))
            pins[t]=(early,ack['commit'])
        check(ack['count']==count,'wrong receipt count')
        prev=ack
    check(len(acks)==len(list((folder/'batches').glob('*.json'))),'orphaned batch')
    return pins


def terminal(path,r,h,sha,at):
    a=read(path)
    q=a['trade']
    due=r['issued']+h*60000
    check(a['horizon']==h and a['sha256']==sha and a['due']==due,'wrong maturity')
    check(q['previous_t']<due<=q['t']<=due+15000 and
          q['t']<=q['received']<=q['cross_received']<=at,'maturity clock')
    check(q['trade_id']==q['previous_trade_id']+1 and q['previous_trade_id']>=r['quote']['trade_id']
          and min(q['price'],q['previous_price'])>0,'trade pair')
    return q


def compare_fraction(ref,hit,n):
    check(ref['n']==n and ref['correct']==hit,'denominator or hits')
    if n:
        check(math.isclose(float(ref['accuracy']),hit/n,abs_tol=1e-14,rel_tol=0),'percentage')
    else:
        check(ref['accuracy'] is None,'missing data shown as rate')


def totals(rows,q):
    a=[r for r in rows if 'actual' in r]
    check((len(rows),len(a),sum(r['strong'] for r in rows))==
          (q['issued'],q['verified'],q['strong_issued']),'signed/verified/strong counts')
    def compare(items,k,ref):
        compare_fraction(ref,sum(r['actual']==r[k]!=0 for r in items),len(items))
    for k in ('d4',)+CONTROLS:
        compare(a,k,q[k])
    strong=[r for r in a if r['strong']]
    compare(strong,'d4',q['strong'])
    for k in CONTROLS:
        compare(strong,k,q['strong_controls'][k])
    for side,k in [(1,'up'),(-1,'down')]:
        compare([r for r in a if r['actual']==side],'d4',q[k+'_recall'])
        compare([r for r in a if r['d4']==side],'d4',q[k+'_precision'])
    for k in MODELS[:3]:
        wins=sum(r['actual']==r['d4']!=r[k] for r in a)
        loses=sum(r['actual']==r[k]!=r['d4'] for r in a)
        check(q['changes'][k]['rescued']==wins and q['changes'][k]['broken']==loses,'changed outcomes')
    for k in MODELS:
        compare([r for r in a if r['d2']!=r['d3']],k,q['disagreement'][k])
    check(q['gain']==q['d4']['correct']-max(q[k]['correct'] for k in CONTROLS),'strongest control')


def verify(folder):
    payload=read(folder/'summary.json')
    at=payload['asof']
    check(payload['lock']==LOCK and at<=time.time_ns()//1000000,'lock or report time')
    pins=proof(folder,at)
    groups={h:[] for h in H}
    last=missed=future=0
    after={h:0 for h in H}
    sources=set()
    ends=set()
    with (folder/'comparison.csv').open(encoding='utf-8') as f:
        table=csv.DictReader(f)
        for i,t in enumerate(SLOTS):
            path=folder/'issues'/f'okx-{t}.json'
            issued=path.is_file()
            if issued:
                sources.add(path)
                r=source(path,t,at)
                sha=digest(path)
                check(r['quote']['trade_id']>last,'reused quote')
                last=r['quote']['trade_id']
                trend=sign(r['bars'][-1][4],r['bars'][-13][4])
                early,commit=pins.get(t,(False,''))
            else:
                missed+=int(at>=t+90000)
                future+=int(at<t+90000)
            for j,h in enumerate(H):
                row=next(table)
                check((int(row['slot']),int(row['bar']),int(row['horizon']))==(i+1,t,h),'grid')
                if not issued:
                    check(not row.get('issued') and row['state']==('missed' if at>=t+90000 else 'upcoming'),
                          'unsigned call')
                    continue
                due=r['issued']+h*60000
                keep=r['issued']>=after[h]
                if keep:
                    after[h]=due+15000
                check(int(row['issued'])==r['issued'] and row['sha256']==sha and
                      Decimal(row['price'])==r['price'] and int(row['start_id'])==last and
                      int(row['due'])==due and row['before_30']==str(early) and
                      row.get('commit','')==commit and row['spaced']==str(keep),'wrong source')
                z=dict(up=1,down=-1,trend=trend,fade=-trend,strong=r['d4']['strong'][j],
                       early=early,spaced=keep,day=i//288+1)
                z.update({k:r[k]['directions'][j] for k in MODELS})
                check(all(int(row[k])==z[k] for k in MODELS+('trend','fade')) and
                      row['strong']==str(z['strong']),'report directions')
                groups[h].append(z)
                answer=folder/'answers'/f'okx-{t}-{h}.json'
                if not answer.is_file():
                    name='missing' if at>due+15000 else 'pending'
                    check(row['state']==name and not row.get('actual'),'outcome without trade')
                    z['waiting']=name
                    continue
                ends.add(answer)
                q=terminal(answer,r,h,sha,at)
                z['actual']=sign(q['price'],r['price'])
                check(row['state']=='verified' and int(row['actual'])==z['actual'] and
                      int(row['end_id'])==q['trade_id'] and Decimal(row['end_price'])==q['price'] and
                      int(row['end_t'])==q['t'] and int(row['previous_t'])==q['previous_t'] and
                      int(row['previous_id'])==q['previous_trade_id'] and
                      Decimal(row['previous_price'])==q['previous_price'],'outcome mismatch')
                for k in MODELS+('trend','fade','up','down'):
                    check(int(row['hit_'+k])==int(z[k]==z['actual']!=0),'hit mismatch')
        check(next(table,None) is None,'extra rows')
    check(sources==set((folder/'issues').glob('*.json')) and ends==set((folder/'answers').glob('*.json')),
          'extra sources or answers')
    for h,g in groups.items():
        q=payload['results'][str(h)]
        check(q['missed']==missed and q['upcoming']==future,'missing slots')
        for key in ('pending','missing'):
            check(q[key]==sum(r.get('waiting')==key for r in g),'missing outcomes')
        totals(g,q)
        totals([r for r in g if r['early']],q['strict'])
        totals([r for r in g if r['spaced']],q['spaced'])
        for index,day in enumerate(q['days'],1):
            totals([r for r in g if r['day']==index],day)
    return dict(issues=len(sources),published=len(pins),early=sum(v[0] for v in pins.values()),
                missed=missed,verified=len(ends))


if __name__=='__main__':
    print(verify(Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).resolve().parent))

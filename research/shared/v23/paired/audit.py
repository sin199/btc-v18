"""Offline verification from the bytes of the issued records, independent of the scorer.

No imports from the fitting, signing, evaluation or exchange modules. Prices are
decoded as Decimal. The model is not needed to determine which side was issued.
"""
import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
import math
from pathlib import Path
import time
import numpy as np

ROOT = Path(__file__).resolve().parent
START = int(datetime(2026,12,24,2,10,tzinfo=timezone.utc).timestamp())*1000
STEP = 300000
H = (30,45,60)
CAPACITY=264


def check(x,reason):
    if not x:
        raise ValueError(reason)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes(),parse_float=Decimal)


def source_file(path,lock,*,slots=range(START,START+CAPACITY*STEP,STEP),version=None):
    if version is None:
        version=['V23-D1','V23-D2']
    r=read(path)
    t=r['bar']
    check(path.name==f'okx-{t}.json' and t in slots,'schedule')
    check((r['venue'],r['symbol'],r['version'],r['lock'])==
          ('okx','BTC-USDT-SWAP',version,lock),'instrument or study')
    q=r['quote']
    check(t<=q['t']<=q['received']<=r['issued']<t+90000 and r['issued']-q['t']<=5000
          and q['price']==r['price']>0 and q['trade_id']>0,'starting quote')
    check(r['issued']<=time.time_ns()//1000000,'future issue')
    check(r['columns']==['t','open','high','low','close','volume','vwap','index_px','mark_px']
          and len(r['bars'])==289,'input columns')
    for i,(stamp,o,h,l,c,v,w,j,k) in enumerate(r['bars']):
        check(t-stamp==(288-i)*STEP and 0<l<=min(o,c)<=max(o,c)<=h
              and min(v,w,j,k)>0 and l-Decimal('.01')<=w<=h+Decimal('.01'),'bar alignment')
    for index in range(3):
        p1=sum(r['d1']['scores'][index])/2
        p2=r['d2']['scores'][index]
        old=1 if p1>Decimal('.5') else -1
        new=old if p2==Decimal('.5') else 1 if p2>Decimal('.5') else -1
        check((old,new)==(r['d1']['directions'][index],r['d2']['directions'][index]),
              'scores differ from declared signs')
    return r


def first(row,horizon,path,sha):
    a=read(path)
    q=a['trade']
    due=row['issued']+horizon*60000
    check(a['sha256']==sha and a['horizon']==horizon and a['due']==due,'wrong question')
    check(q['previous_t']<due<=q['t']<=due+15000 and
          q['t']<=q['received']<=q['cross_received']<=time.time_ns()//1000000,
          'nonadjacent clock')
    check(q['trade_id']==q['previous_trade_id']+1 and q['previous_trade_id']>=row['quote']['trade_id']
          and q['price']>0 and q['previous_price']>0,'nonadjacent trade')
    delta=q['price']-row['price']
    return (delta>0)-(delta<0),q


def numeric(a,b):
    if a is None or b is None:
        check(a is b,'unexpected missing value')
    else:
        check(math.isclose(a,b,abs_tol=1e-12,rel_tol=0),f'number differs {a!r} {b!r}')


def check_rates(group,summary):
    n=len(group)
    check(n==summary['verified'],'count')
    hits=Counter()
    for slot,y,a,b,p1,p2,trend in group:
        hits.update(dict(up=int(y>0),down=int(y<0),flat=int(y==0),
                         d1=int(y==a),d2=int(y==b),rescued=int(y==b!=a),
                         broken=int(y==a!=b),same=int(a==b),same_correct=int(a==b==y),
                         trend_hits=int(trend==y!=0),fade_hits=int(-trend==y!=0)))
    for k in ['up','down','flat','rescued','broken','same','same_correct','trend_hits','fade_hits']:
        check(summary[k]==hits[k],k)
    for j,k in enumerate(['d1','d2']):
        m=summary[k]
        check(m['correct']==hits[k],'hits')
        numeric(m['accuracy'],hits[k]/n if n else None)
        e=[(x[4+j]-int(x[1]>0))**2 for x in group if x[1]]
        check(m['brier_n']==len(e),'Brier count')
        numeric(m['brier'],float(sum(e)/len(e)) if e else None)
        for s,key in [(1,'up'),(-1,'down')]:
            calls=[x for x in group if x[2+j]==s]
            right=sum(x[1]==s for x in calls)
            check(m[key+'_correct']==right and m[key+'_verified']==len(calls),'side count')
            numeric(m[key+'_precision'],right/len(calls) if calls else None)
            numeric(m[key+'_recall'],right/hits[key] if hits[key] else None)
    return hits


def check_intervals(group,ref):
    # Recreate the predeclared RNG stream, count block multiplicities, then
    # weight each original indicator. This does not call score.intervals.
    if not group:
        check(ref=={'draws':0},'unexpected interval')
        return
    ix=np.random.default_rng(23047).integers(11,size=(10000,11))
    weights=np.array([np.bincount(draw,minlength=11) for draw in ix])
    columns=[np.array([1,int(y==a),int(y==b),int(y==1),int(y==-1)])
             for _,y,a,b,_,_,_ in group]
    blocks=[(slot-1)//24 for slot,*_ in group]
    t=weights[:,blocks]@np.array(columns)
    n,old,new,up,down=t[t[:,0]>0].T
    check(len(n)==ref['draws'],'draw count')
    for k,vals in dict(d1=old/n,d2=new/n,lift=(new-old)/n,vs_best_fixed=(new-np.maximum(up,down))/n).items():
        np.testing.assert_allclose(np.percentile(vals,[2.5,97.5]),ref[k],atol=1e-14,rtol=0)


def audit(folder,report):
    summary=json.loads((report/'summary.json').read_text())
    with (report/'paired.csv').open() as f:
        lines=list(csv.DictReader(f))
    check(len(lines)==CAPACITY*3,'wrong number of slots')
    index={(int(r['bar']),int(r['horizon'])):r for r in lines}
    check(len(index)==len(lines),'duplicate slot')
    lock=digest(ROOT/'LOCK.sha256')
    all_issues=sorted((folder/'issues').glob('*.json'))
    prior=None
    common,changed=0,0
    groups={h:[] for h in H}
    sparse={h:[] for h in H}
    wait={h:0 for h in H}
    selected=Counter()
    answers=set()
    for path in all_issues:
        r=source_file(path,lock)
        sha=digest(path)
        if prior:
            check(r['bar']>prior['bar'] and r['quote']['trade_id']>prior['quote']['trade_id'],
                  'duplicate or old quote')
            earlier={v[0]:v for v in prior['bars']}
            overlap=[v for v in r['bars'] if v[0] in earlier]
            common+=len(overlap)
            changed+=sum(earlier[v[0]]!=v for v in overlap)
        prior=r
        trend_delta=r['bars'][-1][4]-r['bars'][-13][4]
        trend=(trend_delta>0)-(trend_delta<0)
        for j,h in enumerate(H):
            line=index[r['bar'],h]
            slot=(r['bar']-START)//STEP+1
            old,new=r['d1']['directions'][j],r['d2']['directions'][j]
            check(line['sha256']==sha and int(line['issued'])==r['issued']
                  and int(line['slot'])==slot and (old,new)==(int(line['d1']),int(line['d2']))
                  and int(line['trend'])==trend and int(line['start_id'])==r['quote']['trade_id']
                  and int(line['start_t'])==r['quote']['t'] and Decimal(line['price'])==r['price'],
                  'signed source mismatch')
            target=r['issued']+h*60000
            check(int(line['due'])==target,'wrong due time')
            keep=r['issued']>=wait[h]
            check(int(line['spaced'])==int(keep),'outcome-dependent spacing')
            if keep:
                selected[h]+=1
                wait[h]=target+15000
            dest=folder/'answers'/f'{path.stem}-{h}.json'
            if not dest.exists():
                check(line['state'] in ('missing','pending') and not line.get('end_price'),
                      'unproven expiry')
                continue
            answers.add(dest.name)
            y,q=first(r,h,dest,sha)
            check(line['state']=='verified' and int(line['actual'])==y
                  and Decimal(line['end_price'])==q['price'] and int(line['end_t'])==q['t']
                  and int(line['previous_t'])==q['previous_t']
                  and int(line['previous_id'])==q['previous_trade_id']
                  and Decimal(line['previous_price'])==q['previous_price']
                  and int(line['end_id'])==q['trade_id'] and int(line['hit_d1'])==int(y==old)
                  and int(line['hit_d2'])==int(y==new),'expiry table disagrees with evidence')
            point=(slot,y,old,new,sum(r['d1']['scores'][j])/2,r['d2']['scores'][j],trend)
            groups[h].append(point)
            if keep:
                sparse[h].append(point)
    check(answers=={p.name for p in (folder/'answers').glob('*.json')},'orphan answers')
    for h in H:
        s=summary[str(h)]
        check(s['issued']==len(all_issues) and s['spaced']['issued']==selected[h],'coverage')
        check_rates(groups[h],s)
        check_rates(sparse[h],s['spaced'])
        if 'intervals' in s:
            check_intervals(groups[h],s['intervals'])
    return dict(issues=len(all_issues),answers=len(answers),common_bars=common,revisions=changed,
                verified={str(h):len(groups[h]) for h in H},
                nonoverlap={str(h):len(sparse[h]) for h in H})


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('folder',type=Path)
    ap.add_argument('report',type=Path)
    cfg=ap.parse_args()
    print(json.dumps(audit(cfg.folder,cfg.report),indent=2))

"""Secondary checks on price timing and runs. These never replace the original labels."""
import argparse
import csv
import json
from pathlib import Path
import numpy as np
import crosscheck
import ledger
from ledger import require
import score


def runs(rows,k):
    """Runs are contiguous scheduled slots, regardless of the eventual outcome."""
    groups = []
    active = None
    for r in rows:
        if 'issued' not in r:
            active = None
            continue
        if active is None or r[k]!=active['sign'] or r['slot']!=active['last_slot']+1:
            active = dict(horizon=r['horizon'],model=k,sign=r[k],first_slot=r['slot'],
                          first_issued=r['issued'],count=0,verified=0,correct=0,
                          first_verified=0,first_correct=0)
            groups.append(active)
        active.update(last_slot=r['slot'],last_issued=r['issued'])
        active['count'] += 1
        if r['state']=='verified':
            active['verified'] += 1
            active['correct'] += r['hit_'+k]
            if active['count']==1:
                active['first_verified']=1
                active['first_correct']=r['hit_'+k]
    return groups


def run_stats(rows,k):
    groups = runs(rows,k)
    def total(name):
        return sum(g[name] for g in groups)
    res = dict(segments=len(groups),issued=total('count'),first_verified=total('first_verified'),
               first_correct=total('first_correct'),extra_verified=total('verified')-total('first_verified'),
               extra_correct=total('correct')-total('first_correct'))
    for name,side in [('up',1),('down',-1)]:
        s = [g for g in groups if g['sign']==side]
        res[name+'_issued']=sum(g['count'] for g in s)
        res[name+'_runs']=len(s)
        res[name+'_longest']=max((g['count'] for g in s),default=0)
    require(res['issued']==sum('issued' in r for r in rows)
            and total('verified')==sum(r['state']=='verified' for r in rows)
            and total('correct')==sum(r['hit_'+k] for r in rows if r['state']=='verified'),'invalid run sums')
    return res


def variant(r,checks):
    if 'issued' not in r:
        return None
    name=ledger.name(r['bar'])
    data=checks.get(name+'-0')
    if data is None or not data.get('open'):
        return None
    a=data['open']
    out=dict(slot=r['slot'],bar=r['bar'],horizon=r['horizon'],issued=r['issued'],
             signed_price=r['price'],quote_age_ms=r['quote_age_ms'],start_id=r['start_id'],
             first_id=a['trade_id'],first_t=a['t'],first_price=a['price'],
             first_delay_ms=a['t']-r['issued'],difference=round(a['price']-r['price'],8),
             delta_id=a['trade_id']-r['start_id'])
    if r['state']=='verified':
        actual = int(np.sign(r['end_price']-a['price']))
        out.update(original=r['actual'],alternative=actual,end_price=r['end_price'],
                   endpoint_rechecked=int(name+'-'+str(r['horizon']) in checks))
        for k in score.MODELS:
            out[k+'_signed'] = r['hit_'+k]
            out[k+'_first'] = int(r[k]*actual>0)
    return out


def sensitivity(rows,checks):
    valid = [info for r in rows if (info:=variant(r,checks)) is not None]
    pairs = [v for v in valid if 'alternative' in v]
    res = dict(openings=len(valid),pairs=len(pairs),
               sign_changes=sum(x['original']!=x['alternative'] for x in pairs),
               end_rechecked=sum(ledger.name(r['bar'])+'-'+str(r['horizon']) in checks
                                 for r in rows if r['state']=='verified'),
               missing_pairs=sum(r['state']=='verified' for r in rows)-len(pairs))
    for k in score.MODELS:
        old,new = k+'_signed',k+'_first'
        res[k] = dict(signed=sum(x[old] for x in pairs),first=sum(x[new] for x in pairs),
                      gained=sum(x[new]>x[old] for x in pairs),lost=sum(x[new]<x[old] for x in pairs))
        require(res[k]['first']-res[k]['signed']==res[k]['gained']-res[k]['lost'],
                'alternate anchor accounting')
    return res


def ranges(seq):
    vals=sorted(seq)
    if len(vals)==0:
        return dict(n=0)
    return dict(n=len(vals),min=vals[0],median=float(np.median(vals)),
                p95=float(np.quantile(vals,.95)),max=vals[-1])


def diagnose(data,checks):
    info={}
    groups=[]
    variants=[]
    for h in ledger.HORIZONS:
        rows=[r for r in data if r['horizon']==h]
        item={'sensitivity':sensitivity(rows,checks)}
        for k in score.MODELS:
            groups.extend(runs(rows,k))
            item[k]=run_stats(rows,k)
        info[str(h)] = item
        variants.extend(v for r in rows if (v:=variant(r,checks)) is not None)
    first = [v for v in variants if v['horizon']==ledger.HORIZONS[0]]
    signed = [r for r in data if r['horizon']==ledger.HORIZONS[0] and 'issued' in r]
    info['timing'] = dict(receipt_ms=ranges(r['lag_ms'] for r in signed),
                           quote_age_ms=ranges(r['quote_age_ms'] for r in signed),
                           first_delay_ms=ranges(x['first_delay_ms'] for x in first),
                           absolute_open_change=ranges(abs(x['difference']) for x in first),
                           end_delay_ms=ranges(r['end_delay_ms'] for r in data if 'end_delay_ms' in r))
    return info,groups,variants


def table(path,data):
    with path.open('x',newline='') as f:
        keys=list(dict.fromkeys(k for row in data for k in row))
        w=csv.DictWriter(f,fieldnames=keys,lineterminator='\n')
        w.writeheader()
        w.writerows(data)


def main():
    p=argparse.ArgumentParser()
    p.add_argument('folder',type=Path)
    p.add_argument('checks',type=Path)
    p.add_argument('out',type=Path)
    args=p.parse_args()
    checks,miss=crosscheck.verify(args.folder,args.checks)
    report,groups,variants=diagnose(score.collect(args.folder),checks)
    report['missing_rechecks']=miss
    args.out.mkdir(parents=True,exist_ok=False)
    (args.out/'diagnostics.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
    table(args.out/'runs.csv',groups)
    table(args.out/'alternative.csv',variants)
    print(len(groups),'runs;',len(variants),'alternative starts by horizon;',len(miss),'missing rechecks')


if __name__=='__main__':
    main()

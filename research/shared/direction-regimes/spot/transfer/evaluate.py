"""Predeclared cross-clock test. Only the audit layer sees proximity to the original clock."""
from pathlib import Path
from statistics import NormalDist
import sys
import json

import numpy as np
import pandas as pd

from spot.transfer.checkpoints import DELAYS, build, read
from spot.source import HERE, STEP, require
from spot.judgment import wave_responses, marks, totals, MONTHS, SIDES
from spot.prints.effects import side_terms

PACK = {'method':'gzip', 'mtime':0, 'compresslevel':8}


def wilson(good, n):
    if n == 0:
        return np.nan, np.nan
    z = NormalDist().inv_cdf(.975)
    mid = (good+.5*z*z)/(n+z*z)
    half = z*np.sqrt(good*(1-good/n)+.25*z*z)/(n+z*z)
    return max(0,mid-half), min(1,mid+half)


def arms(f):
    mask = np.ones(len(f),bool)
    one = np.ones(len(f),int)
    g = np.sign(f.G.to_numpy())
    plan = {k:(np.sign(f[k].to_numpy()),mask) for k in ['G','A','B']}
    for k in ('F','short_rest','A_conflict','long_conflict'):
        plan[k] = g, f[k].to_numpy()==1
    plan['all_G_short'] = g, g<0
    plan['always_up'] = one, mask
    plan['always_down'] = -one, mask
    for k in ['prior15','prior90']:
        plan[k] = f[k].to_numpy(), mask
        plan[k+'_fade'] = -f[k].to_numpy(), mask
    # The comparisons below use exactly the F timestamps.
    for k in ['A','B','always_down','prior15','prior15_fade','prior90','prior90_fade']:
        plan[k+'_on_F'] = plan[k][0], plan['F'][1]
    return plan


def score(f, q, waves):
    t = f.t.to_numpy()
    calendar = pd.to_datetime(t,unit='ms',utc=True).strftime('%Y-%m').values
    legacy = pd.read_csv(HERE/'quality/locked/decisions.csv')
    distance = np.abs(t[:,None]-legacy.t.to_numpy()).min(1)//STEP
    require((distance>=60).sum()==447, 'wrong disjoint diagnostic')
    rows, recall, monthly, ledger = [],[],[],[]
    samples = [('all',np.ones(len(t),bool)),('far',distance>=60)]
    refs = {d:q[q.lag==d].reset_index(drop=True) for d in DELAYS}
    require(all(b.t.equals(f.t) for b in refs.values()), 'quote order')
    all_arms = arms(f)
    for k,(s,selected) in all_arms.items():
        groups = {'any':{d:marks(s,refs[d]) for d in DELAYS},
                  'side':{d:side_terms(refs[d],s) for d in DELAYS}}
        for d in DELAYS:
            a = groups['any'][d]
            b = groups['side'][d]
            if k in ['G','A','B','prior15','prior90']:
                ledger.append(pd.DataFrame(dict(t=t,lag=d,model=k,direction=s,far=(distance>=60).astype(int),
                                             distance_min=distance, F=f.F,short_rest=f.short_rest,
                                             A_conflict=f.A_conflict,long_conflict=f.long_conflict,
                                             right=a['right']*1,early=a['early']*1,net_bp=a['net_bp'],
                                             matched=b['right']*1,matched_net_bp=b['net_bp'])))
        for sample,scope in samples:
            keep = selected & scope
            for d in DELAYS:
                key = dict(model=k,sample=sample,lag=d)
                if '_on_F' not in k:
                    for shift in (0,59):
                        response = wave_responses(t,s,keep,d,waves,shift)
                        target = waves.side.values
                        for market,z in SIDES:
                            signs = (target*response) if not z else (target*response)[target==z]
                            recall.append(dict(**key,shift=shift,market=market,waves=len(signs),
                                               aligned=(signs>0).sum(),opposite=(signs<0).sum(),miss=(signs==0).sum()))
                for ref,group in groups.items():
                    obs = group[d].copy()
                    obs['dual'] = group[180]['right'] & group[360]['right']
                    if ref=='any':
                        obs['early_dual'] = group[180]['early'] & group[360]['early']
                    mismatch = refs[d].window_mismatch.eq(1).values
                    for label,side in SIDES:
                        m = keep & (s==side) if side else keep
                        v = totals(obs, m)
                        lo,hi = wilson(v['right'],v['n'])
                        rows.append(dict(**key,reference=ref,side=label,**v,lo=lo,hi=hi,
                                         sent=int((m&(s!=0)).sum()), bad_window=(m&mismatch).sum(),
                                         clean_right=(m&~mismatch&obs['right']).sum()))
                    if k in ['F','short_rest','A_conflict','long_conflict','G','A','B','all_G_short']:
                        for month in MONTHS:
                            m = keep & (calendar==month)
                            monthly.append(dict(**key,reference=ref,month=month,n=m.sum(),sent=(m&(s!=0)).sum(),
                                                long=(m&(s>0)).sum(),short=(m&(s<0)).sum(),
                                                right=(m&obs['right']).sum(),dual=(m&obs['dual']).sum()))
    return dict(summary=pd.DataFrame(rows),monthly=pd.DataFrame(monthly),recall=pd.DataFrame(recall),
                ledger=pd.concat(ledger,ignore_index=True))


def intervals(monthly):
    idx = np.random.default_rng(26122693).integers(0,24,(20000,24))
    weights = np.zeros_like(idx)
    np.add.at(weights,(np.arange(len(idx))[:,None],idx),1)
    weights = np.vstack([np.ones(24,int),weights])
    rows = []
    for (sample,d,reference), block in monthly.groupby(['sample','lag','reference']):
        rates = {}
        for k in ['F','short_rest']:
            frame = block[block.model==k]
            require(frame.month.tolist()==list(MONTHS),'calendar order')
            n = weights @ frame.n.values
            successes = weights @ frame.right.values
            rate = np.divide(successes,n,out=np.full(len(n),np.nan),where=n>0)
            rates[k] = rate
        diff = rates['F']-rates['short_rest']
        valid = diff[1:][np.isfinite(diff[1:])]
        bands = np.quantile(valid,[.025,.975]) if len(valid) else (np.nan,np.nan)
        rows.append(dict(sample=sample,lag=d,reference=reference,rate=rates['F'][0],
                         rest=rates['short_rest'][0],delta=diff[0],lower=bands[0],upper=bands[1],
                         draws=len(valid),empty=20000-len(valid)))
    return pd.DataFrame(rows)


def decide(stats,monthly):
    x = stats[stats.reference=='any'].set_index(['sample','lag'])
    valid = x.loc['all']
    data = monthly[(monthly.reference=='any') & (monthly['sample']=='all') & (monthly.model=='F')
                   & (monthly.lag==180)]
    sent = int(data.sent.sum())
    checks = dict(both_at_least_70=bool((valid.rate>=.70).all()),primary_lower_positive=bool(valid.at[180,'lower']>0),
                  late_contrast_positive=bool(valid.at[360,'delta']>0),far_both_positive=bool((x.loc['far'].delta>0).all()))
    frequency = sent>=480
    return dict(criteria=checks,eligible_for_followup=all(checks.values()),count=sent,months_active=int((data.sent>0).sum()),
                per_month=sent/24,at_least_20_per_month_on_average=frequency,
                joint_goal=bool(all(checks.values()) and frequency))


def legacy():
    led = pd.read_csv(HERE/'quality/results/ledger.csv.gz')
    f = pd.read_csv(HERE/'quality/locked/decisions.csv')
    report = []
    for k, take in [('short_to_long',(f.G<0)&(f.B>0)), ('long_to_short',(f.G>0)&(f.B<0))]:
        old = f.loc[take,['t','G','B']].copy()
        for d in DELAYS:
            view = led[(led.model=='G') & (led.lag==d)].set_index('t')
            old['correct_'+str(d)] = view.loc[old.t,'right'].to_numpy()
        old['group'] = k
        old['month'] = pd.to_datetime(old.t,unit='ms',utc=True).dt.strftime('%Y-%m')
        report.append(old)
    return pd.concat(report,ignore_index=True)


def tabulate(locked, q):
    f, raw, waves = read(locked)
    result = score(f,q,waves)
    result['intervals'] = intervals(result['monthly'])
    result['original'] = legacy()
    verdict = decide(result['intervals'],result['monthly'])
    return result, verdict


def run(cache,monthly,locked,out):
    q,issues = build(cache,monthly,locked)
    result,verdict = tabulate(locked,q)
    result.update(quotes=q,mismatch=issues)
    out.mkdir()
    for name,x in result.items():
        packed = name in ['ledger','quotes','monthly']
        x.to_csv(out/(name+('.csv.gz' if packed else '.csv')),index=False,float_format='%.14g',
                 compression=PACK if packed else None)
    (out/'verdict.json').write_text(json.dumps(verdict,sort_keys=True,indent=2)+'\n')
    print(verdict)
    print(result['intervals'].to_string(index=False))


if __name__ == '__main__':
    run(*map(Path,sys.argv[1:]))

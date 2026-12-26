"""Fixed-list evaluation of an abstention rule. This code cannot alter the published lists."""
from pathlib import Path
import sys
import pandas as pd
import numpy as np
from market import ROOT, MIN, sha
from score import save, evaluate, load, LAGS, metrics, SIDES

HERE = ROOT/'delivery'
RULES = ['all','screen','single','unanimous','excluded','same_G','same_B0','same_Y']


def data(selection):
    pin = (ROOT/'SCREEN_LOCK.sha256').read_text().split()[0]
    assert sha(selection.read_bytes())==pin
    flags = pd.read_csv(selection)
    d = pd.read_csv(ROOT/'depth/locked/calls.csv.gz')
    paired = d[(d.G_act==1)&(d.available==1)].reset_index(drop=True)
    assert np.array_equal(flags.t,paired.t) and np.array_equal(np.sign(paired.D),flags.direction)
    base,views = load(ROOT/'locked',ROOT/'observed')
    idx = np.searchsorted(base.t.values,flags.t)
    assert np.array_equal(base.t.values[idx],flags.t.values)
    obs = {lag:{k:a[idx] for k,a in v.items()} for lag,v in views.items()}
    return pd.concat([paired,flags.drop(columns='t')],axis=1),obs


def compare(c,o,out):
    waves = pd.read_csv(ROOT/'observed/primary_waves.csv.gz')
    t = c.t.values
    mo = pd.to_datetime(t,unit='ms',utc=True).strftime('%Y-%m').values
    months = pd.period_range('2023-12','2026-11',freq='M').astype(str)
    rows,detail,recall,ledger = [],[],[],[]
    for name in RULES:
        key = name[5:] if name.startswith('same_') else 'D'
        s = np.sign(c[key].values)
        use = {'all':np.ones(len(c),bool), 'excluded':c.screen.values==0,
               'single':c.single.values==1, 'unanimous':c.unanimous.values==1}.get(name,c.screen.values==1)
        e = {d:evaluate(s,o[d]) for d in LAGS}
        joint = e[2]['good']&e[5]['good']
        both_early = e[2]['early']&e[5]['early']
        for side,label in SIDES.items():
            take = use if not side else (use&(s==side))
            for d in LAGS:
                rows.append(dict(rule=name,side=label,lag=d,early_both=int(both_early[take].sum()),
                                 **metrics(e[d],take,joint)))
        for day in months:
            m = use&(mo==day)
            detail.append(dict(month=day,rule=name,n=m.sum(),long=(m&(s==1)).sum(),
                          short=(m&(s==-1)).sum(),both=joint[m].sum(),early=e[2]['early'][m].sum(),
                          **{f'hit{d}':e[d]['good'][m].sum() for d in LAGS}))
        for d in LAGS:
            start = t[use]+d*MIN
            touch = waves.touch.values
            pos = np.searchsorted(touch,start+5*MIN)
            valid = (pos<len(touch))&(touch[np.minimum(pos,len(touch)-1)]<=start+30*MIN)
            pred = np.zeros(len(waves),int)
            assert len(np.unique(pos[valid]))==valid.sum()
            pred[pos[valid]] = s[use][valid]
            for side,lab in SIDES.items():
                mask = np.ones(len(waves),bool) if not side else waves.side.values==side
                sign = waves.side.values[mask]*pred[mask]
                recall.append(dict(rule=name,lag=d,side=lab,n=mask.sum(),aligned=(sign>0).sum(),
                              opposite=(sign<0).sum(),no_alert=(sign==0).sum()))
        if name=='all':
            ledger = pd.DataFrame(dict(t=t,side=s,kept=c.screen,hit1=e[1]['good']*1,
                       hit2=e[2]['good']*1,hit5=e[5]['good']*1,both=joint*1,early_both=both_early*1,
                       net_bp=e[2]['net'],stress_bp=e[2]['stress']))
    save(ledger,out,'individual')
    save(recall,out,'recall')
    save(rows,out,'summary')
    return save(detail,out,'monthly')


def uncertainty(m,out):
    draw = np.random.default_rng(26122604).integers(0,36,size=(10000,36))
    group = np.vstack([np.ones(36,int),np.array([np.bincount(row,minlength=36) for row in draw])])
    report = []
    for lag in LAGS:
        rates = {}
        for key in RULES:
            part = m[m.rule==key].sort_values('month')
            bottom = group@part.n.values
            assert len(part)==36 and (bottom>0).all()
            rates[key] = (group@part[f'hit{lag}'].values)/bottom
        for key in ['all','same_G','single','unanimous','same_B0','same_Y']:
            delta = rates['screen']-rates[key]
            low,high = np.quantile(delta[1:],[.0125,.9875])
            report.append(dict(lag=lag,versus=key,primary=int(lag==2 and key in ('all','same_G')),
                          estimate=delta[0],low=low,high=high))
    return save(report,out,'intervals')


if __name__=='__main__':
    assert __debug__
    selection,out = map(Path,sys.argv[1:])
    out.mkdir(exist_ok=False)
    c,o = data(selection)
    frame = compare(c,o,out)
    stats = uncertainty(frame,out)
    print(frame.groupby('rule')[['n','hit1','hit2','hit5','both']].sum())
    print(stats[stats.primary==1].to_string(index=False))

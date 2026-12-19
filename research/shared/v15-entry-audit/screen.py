"""Inspect the first 60 days and lock a single rule before evaluating the last 30."""
import json
from pathlib import Path
import numpy as np
import pandas as pd

from signals import HERE, D, START, inputs, context, build, ridge, predict
from execution import HORIZONS, price, execute, metrics


def csv(x, name):
    pd.DataFrame(x).to_csv(name,index=False,float_format='%.10f',mode='x')


def window(x, indicators, lo, hi):
    mask = (x.i>=START+lo*D) & (x.i+1+48<=START+hi*D)
    return x[mask].reset_index(drop=True), tuple(
        v[mask].reset_index(drop=True) if isinstance(v,pd.DataFrame) else v[mask]
        for v in indicators)


def train(events,data,tape,settle):
    _, features, risk = data
    y = {mode:price(events,tape,settle,risk,mode) for mode in HORIZONS}
    return {mode:ridge(features.to_numpy(),rows.net.to_numpy()) for mode,rows in y.items()}


def replay(events,data,tape,settle,models,delay=1):
    rules,features,risk = data
    for mode in HORIZONS:
        p = price(events,tape,settle,risk,mode,delay=delay)
        scores = predict(features.to_numpy(),models[mode])
        for name,flags in rules.assign(ridge=scores>0).items():
            selected = execute(p,flags)
            yield mode,name,p,flags,selected,scores


def key_order(table):
    ranked = table.loc[(table.n1>=8)&(table.n2>=8)&(table.n1+table.n2>=24)]
    if ranked.empty:
        return ('m30','all_signals'),False
    ranked = ranked.sort_values(['weaker','total','rule','mode'],ascending=[False,False,True,True])
    r = ranked.iloc[0]
    return (r['mode'],r.rule),bool(r.weaker>0)


def screen(dest):
    signals,bn,tape,funding,settle = inputs(60)
    indicators = build(signals,context(bn,funding))
    records = []
    training = {}
    for cutoff in (30,45,60):
        fit, args = window(signals,indicators,0,cutoff)
        models = train(fit,args,tape,settle)
        training[cutoff] = models
        if cutoff==60:
            break
        events, data = window(signals,indicators,cutoff,cutoff+15)
        assert (fit.i.max()+1+48)<=events.i.min()
        for mode,name,p,flags,taken,_ in replay(events,data,tape,settle,models):
            records.append(dict(mode=mode,rule=name,fold=cutoff,**metrics(p,taken,flags)))
    scores = pd.DataFrame(records)
    left,right = [scores.loc[scores.fold==k,['mode','rule','n','total']] for k in (30,45)]
    both = left.merge(right,on=['mode','rule'],suffixes=('1','2'),validate='1:1')
    both['weaker'] = both[['total1','total2']].min(axis=1)
    both['total'] = both.total1+both.total2
    both['enough'] = (both.n1>=8)&(both.n2>=8)&(both.n1+both.n2>=24)
    both['eligible'] = both.enough & (both.weaker>0)
    (mode,name),passed = key_order(both)
    print(len(both),'candidates,',both.enough.sum(),'adequate counts,',both.eligible.sum(),'positive in both')
    print(both[both.enough].nlargest(5,'weaker').round(2).to_string(index=False))
    decision = dict(rule=name,mode=mode,passed=passed,inputs=list(indicators[1].columns),
                    source_count=len(signals),train_count=len(fit),through='2026-11-16T00:00:00Z',
                    models=training)
    dest.mkdir(parents=True,exist_ok=False)
    csv(scores,dest/'folds.csv')
    csv(both,dest/'ranking.csv')
    (dest/'lock.json').write_text(json.dumps(decision,sort_keys=True,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    import sys
    screen(Path(sys.argv[1]))

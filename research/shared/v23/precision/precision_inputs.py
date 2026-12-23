"""Join locked, out-of-training predictions to the original V23 alert calendar."""
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

HERE=Path(__file__).resolve().parent
PAYOFF=HERE.parent/'payoff'
LABELS=HERE.parent/'labels-test'
LEAD=HERE.parent/'lead'
KEY=['venue','year','j','t']
PROBS=['expiry','wave','window']
FIELDS=PROBS+['payoff','dual','hour']


def read(path):
    return pd.read_csv(path,float_precision='round_trip')


def diff_logit(a,b):
    a,b=(np.asarray(x).clip(1e-9,1-1e-9) for x in (a,b))
    return np.log(a/(1-a))-np.log(b/(1-b))


def from_history():
    labels=read(LABELS/'results/issues.csv.gz')
    payoff=read(PAYOFF/'results/issues.csv.gz').query('old')
    labels=labels[KEY+['dual','hour']+[f'{model}_{side}' for model in PROBS for side in ('up','down')]]
    cols=[s for s in payoff if s.startswith(('gross','fund','fee','stress','y15','y89','wave_id'))]
    joined=labels.merge(payoff[KEY+['dual','pred','complete']+cols],on=KEY+['dual'],validate='1:1')
    assert len(joined)==len(payoff)==6087
    joined['sample']=np.where(joined.year<2026,'main','diagnostic2026')
    return joined


def from_archive():
    # Existing inputs and inference implementation from the frozen seven-day study.
    sys.path.insert(0,str(PAYOFF))
    from freeze_extension import EXT,SIX,markets
    from clocks_wave import clocks,inputs
    from core import probability
    payoff=read(PAYOFF/'followup/extension_issues.csv.gz').query('old')
    schedule=pd.concat([read(SIX/'results/issues.csv.gz'),read(EXT/'results/new_alerts.csv.gz')])
    schedule=schedule[KEY+['dual','hour']]
    q=payoff.merge(schedule,on=KEY+['dual'],validate='1:1')
    assert len(q)==42
    entries=[]
    for k, part in q.groupby('venue',sort=False):
        b,_=markets(k)
        a=clocks(b,inputs(b))
        for name in PROBS:
            path=LEAD/'predictions/models'/f'{k}-2026-335.json' if name=='wave' else (
                 LABELS/'predictions/models'/f'{k}-2026-335-{name}.json')
            weights=json.loads(path.read_text())
            assert weights['features']==list(a)
            x=a.values[part.j]
            part=part.copy()
            for side,sgn in [('up','1'),('down','-1')]:
                part[name+'_'+side]=probability(weights['heads'][sgn],x)[:,1]
        entries.append(part)
    out=pd.concat(entries,ignore_index=True)
    out['sample']='archive7'
    return out


def all_inputs():
    f=pd.concat([from_history(),from_archive()],ignore_index=True)
    assert not f.duplicated(KEY).any() and f.complete.all()
    for name in PROBS:
        f[name]=diff_logit(f[name+'_up'],f[name+'_down'])
    f['payoff']=f.pred/20.
    assert np.isfinite(f[FIELDS].values).all()
    f['truth']=np.sign(f.gross89).astype(int)
    columns=KEY+['sample',*FIELDS,'truth','wave_id','y15','y89']+[
        f'{col}{delay}' for delay in (15,89) for col in ('gross','fund','fee','stress')]
    return f[columns].sort_values(['venue','t']).reset_index(drop=True)

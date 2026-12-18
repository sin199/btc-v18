"""Separate first-leg direction from the later 50 bp crossing. Descriptive only."""
from pathlib import Path
import sys
import subprocess
import numpy as np
import pandas as pd
H = Path(__file__).resolve().parent
out = Path(sys.argv[1])
if not __debug__ or out.exists():
    raise RuntimeError('Assertions and fresh output required')
for f in ['../pd03-clock/INPUTS','RESULTS','QUOTA']:
    p = H/(f+'.sha256')
    subprocess.run(['sha256sum','--quiet','-c',p.name],cwd=p.parent,check=True)
base = pd.read_csv(H/'results/review.csv')
keys = ['venue','start','i']
q = pd.read_csv(H/'quota/ledger.csv')
base = base.merge(q[keys+['limited']],on=keys,validate='1:1')
assert len(base)==1021
old = pd.read_csv(H/'../w11-expansion/inputs/earlier.csv.gz',float_precision='round_trip')
frames = []
for (v,t),g in base[base.target!=0].groupby(['venue','start']):
    if t=='2024-12-16':
        c = old[old.venue==v].c.to_numpy()
    else:
        path = H/'../..'/('binance.bin' if v=='bn' else 'okx.bin')
        c = np.fromfile(path,'<f8').reshape(105120,-1)[:,4]
    i = g.i.to_numpy()
    r = c[i[:,None]+np.arange(1,13)]/c[i,None]-1
    hit = abs(r)>=.0025-1e-12
    k = np.where(hit.any(1),hit.argmax(1)+1,0)
    s = np.sign(c[i+k]-c[i]).astype(int)
    # Separate chronological scan of raw prices.
    for j,n,side in zip(i,k,s):
        first = next((a for a in range(1,13) if abs(c[j+a]-c[j])>=(.0025-1e-12)*c[j]),0)
        assert first==n and np.sign(c[j+first]-c[j])==side
    reason = np.select([g.opposite_first,k==0,k*300-15<600,s!=g.target],
                       ['opposite_5m','no_touch','too_soon','opposite_close'],'strict')
    frames.append(g.assign(first_bar=k,first_sign=s,group=reason))
data = pd.concat(frames)
assert len(data)==503 and sum(data.group=='opposite_5m')==75
rules = ['original','reverse','split','stripped','launch','forward','limited']
rows = []
for (v,t,group,side),g in data.groupby(['venue','start','group','target']):
    rows.append(dict(venue=v,start=t,group=group,side=side,n=len(g),
                     **{key:sum(g[key]==side) for key in rules}))
strict = data[data.group=='strict']
hits = strict[rules].eq(strict.target,axis=0).astype(float)
clocks = hits.groupby(strict.decision_ms).mean()
clocks['venues'] = strict.groupby('decision_ms').size()
assert clocks.venues.max()<=2 and clocks.venues.sum()==len(strict)
out.mkdir(parents=True)
data[keys+['beijing','target','first_bar','first_sign','group']+rules].to_csv(out/'paths.csv',index=False)
pd.DataFrame(rows).to_csv(out/'counts.csv',index=False)
clocks.to_csv(out/'clocks.csv')

"""D1 forecasts fixed-horizon signs only. No trading rule or historical score."""
import os
for key in ('OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS'):
    os.environ[key]='1'
import sys
import json
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'supervised'))
import numpy as np
from core import (archive, features, probability, STEP, END, HISTORY, START, SYMBOL,
                  digest, save)

VERSION='V23-D1'
HORIZONS=(30,45,60)
FAMILIES=('logit','boost')
CUTOFF=START+END*STEP


def targets(close,minutes):
    if minutes not in HORIZONS:
        raise ValueError('unsupported horizon')
    h=minutes//5
    idx=np.arange(HISTORY,len(close)-h)
    delta=close[idx+h]-close[idx]
    keep=delta!=0
    return idx[keep],(delta[keep]>0).astype(int)


def train(folder):
    from train import fit_head
    folder.mkdir(parents=True,exist_ok=False)
    for k,symbol in SYMBOL.items():
        b=archive(k,END)
        x=features(b)
        heads=[]
        for h in HORIZONS:
            idx,y=targets(b.close.to_numpy(),h)
            assert idx[-1]+h//5<END and idx[0]>=HISTORY
            z=x.values[idx]
            pair=[fit_head(name,z,y,z[::37]) for name in FAMILIES]
            heads.append(pair)
            print(k,h,len(idx),'training rows, two numeric exports checked',flush=True)
        save(folder/f'{k}.json',dict(version=VERSION,venue=k,symbol=symbol,horizons=HORIZONS,
             features=x.columns.tolist(),trained_through=CUTOFF,heads=heads,families=FAMILIES))
    save(folder/'lock.json',{f.name:digest(f) for f in folder.glob('*.json')})


def load(k,folder=HERE/'weights'):
    path=folder/(k+'.json')
    lock=json.loads((folder/'lock.json').read_text())
    if digest(path)!=lock[path.name]:
        raise ValueError('frozen weights changed')
    m=json.loads(path.read_text())
    if (m['version'],m['venue'],m['symbol'],m['trained_through'],m['horizons'],m['families'])!=(
        VERSION,k,SYMBOL[k],CUTOFF,list(HORIZONS),list(FAMILIES)):
        raise ValueError('wrong forecast configuration')
    return m


def predict(m,b):
    if len(b)!=HISTORY+1:
        raise ValueError('need 289 closed bars')
    x=features(b)
    if list(x)!=m['features']:
        raise ValueError('wrong schema')
    p=np.array([[probability(head,x.values[-1:])[0,1] for head in pair]
                for pair in m['heads']])
    if p.shape!=(3,2) or not np.isfinite(p).all():
        raise ValueError('invalid model output')
    votes=p>.5
    return dict(directions=np.where(p.mean(axis=1)>.5,1,-1).tolist(),
                agreement=(votes[:,0]==votes[:,1]).tolist(),scores=p.tolist())


if __name__=='__main__':
    train(Path(sys.argv[1]))

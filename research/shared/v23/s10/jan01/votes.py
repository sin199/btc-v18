"""Blind to endpoints, feed exactly 289 closed bars to frozen heads, one T at a time."""
import json
from pathlib import Path
from shutil import copyfile
import subprocess
import sys
import tempfile
import pandas as pd
import numpy as np

HERE=Path(__file__).resolve().parent
S10=HERE.parent
V=S10.parent
sys.path[:0]=[str(S10),str(S10/'c11')]
import model
import freeze

START=model.utc('2027-01-01 08:40:00')
T=START+np.arange(51)*model.STEP
assert T[-1]==model.utc('2027-01-01 12:50:00')
assert T[-1]+65*60000<model.utc('2027-01-01 16:00:00')
MARKETS=('bn','okx')
JS="""
import {analyse} from './view.mjs';
import {direction} from './direction.mjs';
import {predictD6} from './d6.mjs';
import {predictLocal} from './local.mjs';
import {readFileSync} from 'node:fs';
const {v,models,windows}=JSON.parse(readFileSync(0,'utf8'));
console.log(JSON.stringify(windows.map(bars=>{
    const t=bars.at(-1).t,x=analyse(v,bars,t,models);
    const d1=direction(v,bars,t,models[0]).directions;
    const d6=predictD6(v,bars,t,models[1]).scores.map(Math.sign);
    const l1=predictLocal(v,bars,t,models[2]).scores.map(Math.sign);
    return {t,calls:x.calls,move:x.move,d1,d6,l1};
})));
"""


def read(v):
    b=pd.read_csv(HERE/'inputs'/f'{v}-5m.csv.gz',float_precision='round_trip').set_index('t')
    assert b.index.is_unique and (np.diff(b.index)==model.STEP).all()
    return b.loc[:T[-1]]


def window(b,t):
    z=b.loc[:t].tail(289)
    if len(z)!=289 or z.index[-1]!=t or not (np.diff(z.index)==model.STEP).all() or not (z.volume>0).all():
        raise ValueError('bad window')
    return z


def old(v,b):
    payload={'v':v,'models':[json.loads((V/k/(v+'.json')).read_text())
                             for k in ('forward/weights','d6/weights','d6/local_weights')],
             'windows':[window(b,t).drop(columns='buy').reset_index().to_dict('records') for t in T]}
    with tempfile.TemporaryDirectory() as d:
        for name in ('direction','model','local','d6','market','guard'):
            copyfile(V/'supervised/live'/f'{name}.mjs',Path(d)/f'{name}.mjs')
        for src in (S10/'now.mjs',S10/'board/view.mjs',V/'t9/trend.mjs'):
            copyfile(src,Path(d)/src.name)
        return json.loads(subprocess.check_output(['node','--input-type=module','-e',JS],
            cwd=d,input=json.dumps(payload,allow_nan=False),text=True))


def btc(b):
    return b[['close','volume','buy']].rename(columns={'close':'price','volume':'vol'})


def run(dest):
    s10=json.loads((S10/'locked/weights.json').read_text())
    c11=json.loads((S10/'c11/locked/coefficients.json').read_text())
    f,s=read('bn'),read('spot')
    shared={t:model.decide(btc(window(f,t)),btc(window(s,t)),s10) for t in T}
    rows=[]
    for v in MARKETS:
        b=read(v)
        for t,record in zip(T,old(v,b),strict=True):
            assert record['t']==t
            strong,axis,x=freeze.design(window(b,t))
            eligible=strong.iat[-1]
            assert eligible==record['move']['strong']
            follow=int(axis.iat[-1])
            for j,h in enumerate(model.H):
                call=record['calls'][j]
                assert call['h']==h
                w=call['w']
                q=shared[t][h]
                z=float(freeze.score(c11[f'{v}-{h}'],x.tail(1))[0])
                assert np.isfinite(z)
                c=int(follow*np.sign(z)) if eligible and w and z else w
                rows.append(dict(venue=v,t=t,h=h,state=record['move']['kind'],strong=int(eligible),
                    follow=follow,fade=-follow,d1=record['d1'][j],d6=record['d6'][j],l1=record['l1'][j],
                    g2=call['g2'],w=w,C=c,S=int(q['S']),J=int(q['J']),z=z,p_space=q['p_space']))
    a=pd.DataFrame(rows)
    assert len(a)==306 and not a.duplicated(['venue','t','h']).any()
    assert (a.w.abs()==a.C.abs()).all() and (a.w.eq(a.C)|a.strong.eq(1)).all()
    a.to_csv(dest,index=False,float_format='%.10f')


if __name__=='__main__':
    run(Path(sys.argv[1]))

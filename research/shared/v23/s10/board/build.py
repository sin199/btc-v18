"""Assemble a read-only V23 companion. No candidate weights are shipped."""
import json
import shutil
from pathlib import Path
import sys
import numpy as np
import pandas as pd
HERE=Path(__file__).resolve().parent
S10=HERE.parent
ROOT=S10.parent
sys.path.insert(0,str(ROOT/'supervised'))
from core import archive,END,STEP
OLD=ROOT/'supervised/diagnosis-1231'


def stats(venue):
    frame=archive(venue,END).set_index('t')
    c=frame.close
    q,h=[(c/c.shift(k)-1)*10000 for k in (3,12)]
    threshold=((frame.high-frame.low)/c).rolling(12).mean()*1e4
    threshold=(np.floor(threshold*10+.5)/10).clip(15,45)
    state=pd.Series(np.select([
        (abs(h)+1e-8>=2*threshold)&(q*h>0)&(h>0),
        (abs(h)+1e-8>=2*threshold)&(q*h>0)&(h<0),
        (np.maximum(abs(h),abs(q))+1e-8<threshold),
        (q*h<0)&(h>0),q*h<0,(h.where(h.ne(0),q)>0)],
        ['strong-up','strong-down','range','pullback','rebound','up'],default='down'),index=c.index)
    def summ(g):
        return [len(g),int(g.w.eq(g.actual).sum()),round(g.w_14.mean(),5)]
    result={}
    for m in [30,45,60]:
        z=pd.read_csv(S10/f'results/90d-{venue}-{m}.csv.gz')
        g=z[(z.delay==5)&z.w.ne(0)&z.actual.notna()].copy()
        g['state']=state.loc[g.t].to_numpy()
        assert g.state.str.startswith('strong').eq(g.strong).all()
        result[f'{venue}/{m}']=summ(g)
        for (kind,w),a in g.groupby(['state','w']):
            result[f'{venue}/{m}/{kind}/{w}']=summ(a)
    return result


def samples():
    tape=json.loads((OLD/'okx.json').read_text())
    data=json.loads((OLD/'receipts.json').read_text())
    assert len(data)==2
    examples=[]
    for r in data:
        t=r['origin']['t']//STEP*STEP
        bars=[dict(t=int(b[0])+STEP,open=float(b[1]),high=float(b[2]),low=float(b[3]),
                   close=float(b[4]),volume=float(b[6])) for b in tape if int(b[0])<t][-289:]
        assert bars[-1]['t']==t and len(bars)==289
        examples.append(dict(sides=[1,1,1],issued=r['issued'],origin=float(r['origin']['px']),bars=bars,
                             terms=[[s['minutes'],float(s['end']['px'])] for s in r['settled']]))
    return examples


def build(dest):
    dest.mkdir(exist_ok=True)
    shutil.copyfile(ROOT/'onset/box/b14/dashboard/research.html',dest/'research.html')
    for file in ['style.css','app.mjs','index.html','view.mjs']:
        shutil.copyfile(HERE/file,dest/file)
    for name in ['direction','d6','local','model','guard','market']:
        shutil.copyfile(ROOT/'supervised/live'/(name+'.mjs'),dest/(name+'.mjs'))
    shutil.copyfile(ROOT/'t9/trend.mjs',dest/'trend.mjs')
    shutil.copyfile(S10/'now.mjs',dest/'now.mjs')
    evidence={}
    for venue in ['bn','okx']:
        evidence.update(stats(venue))
        for prefix,src in [('d1','forward/weights'),('d6','d6/weights'),('local','d6/local_weights')]:
            shutil.copyfile(ROOT/src/(venue+'.json'),dest/f'{prefix}-{venue}.json')
    (dest/'evidence.mjs').write_text('export const evidence='+json.dumps(evidence,allow_nan=False)+
        ';\nexport const examples='+json.dumps(samples(),allow_nan=False)+';\n')


if __name__=='__main__':
    build(Path(sys.argv[1]))

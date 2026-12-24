"""Build or check the optional three-model page. Never claim retrospective forecasts."""
import json
from pathlib import Path
import subprocess
import sys
import parity

HERE = parity.HERE
sys.path.insert(0,str(HERE.parent/'confirmation'))
import capture as c
import result
from confirmation import verify as proof
from publication_windows import add_flags
from certify import load_receipts


def params():
    a,b,p = c.follow.models()
    return dict(d1=a,d2=b,d3=p)


def payload(folder):
    raw = result.collect(folder,replay=True)
    have = proof.provenance(folder,load_receipts(folder/'receipts.json'))
    add_flags(raw,have)
    final = c.observe.now()>c.SLOTS[-1]+c.observe.WINDOW+max(c.H)*60000+c.observe.GRACE
    results = result.report(raw,final)
    issues = [r for r in raw if 'issued' in r]
    return dict(three=True,start=c.START,last=c.SLOTS[-1],complete=final,
                rows=issues,results=results,lock=c.frozen(),
                asof=max([0]+[r.get('checked',r['issued']) for r in issues]))


def check(frames):
    models = params()
    script = parity.runtime()+"""
const {bars,models}=JSON.parse(require('fs').readFileSync(0,'utf8'));
process.stdout.write(JSON.stringify(bars.map(b=>predictBoth(models,b))));
"""
    data = json.dumps(dict(models=models,bars=[b.to_dict('records') for b,_ in frames]),
                      allow_nan=False)
    output = json.loads(subprocess.check_output(['node','-e',script],input=data,text=True))
    maximum = c.np.zeros(3)
    for (_,r),computed in zip(frames,output,strict=True):
        for i,k in enumerate(c.MODELS):
            c.require(computed[k]['directions']==r[k]['directions'],'JS direction mismatch')
            ref = r[k]['scores' if k!='d3' else 'logits']
            maximum[i] = max(maximum[i],c.np.max(c.np.abs(c.np.array(computed[k]['scores'])-ref)))
    c.require(len(output) and (maximum<=c.np.array([1e-9,1e-7,1e-6])).all(),'JS mismatch')
    print('D1/D2/D3 concordance',len(output),'windows; max score/logit differences',maximum)


if __name__=='__main__':
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--source',type=Path,help='D2 parent folder if checking D3 paper calls')
    ap.add_argument('--folder',type=Path,help='D3 folder with --source, otherwise common ledger')
    a = ap.parse_args()
    m = c.follow.models()
    frames = []
    if a.source:
        for r in c.follow.originals(a.source,a.folder,m):
            parent,_ = c.follow.parent(a.source,r['bar'],r['issued'])
            frames.append((c.pd.DataFrame(parent['bars'],columns=parent['columns']),r))
    elif a.folder:
        for r in c.originals(a.folder,m):
            frames.append((c.pd.DataFrame(r['bars'],columns=r['columns']),r))
    else:
        b = c.d2.training_frame()
        for t in c.np.linspace(0,len(b)-289,48,dtype=int):
            frame = b.iloc[t:t+289].reset_index(drop=True)
            frames.append((frame,c.predict(frame,m)))
    check(frames)

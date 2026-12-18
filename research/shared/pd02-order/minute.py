"""Feasibility only. No forward prices, PnL or estimated order of intraminute fills."""
from contextlib import chdir
from pathlib import Path
import sys
import subprocess
import argparse
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0,str(ROOT))
from integrity import load, okxdata, D, np, pd


def first(values,bars,i,s):
    d = i//D*D
    prev = bars[d-D:d]
    across = values>prev[:,2].max() if s==1 else values<prev[:,3].min()
    return next((j for j,flag in enumerate(across,1) if flag),None)


def main(out):
    if not __debug__ or out.exists():
        raise RuntimeError('Use assertions and a new file')
    for name in ['SHA256SUMS','MINUTE.sha256']:
        subprocess.run(['sha256sum','--quiet','-c',name],check=True,cwd=HERE)
    subprocess.run(['sha256sum','--quiet','-c','INPUTS.sha256'],check=True,cwd=HERE.parent/'pd01-response')
    with chdir(ROOT):
        bn,ok = load('bn'),load('okx')
        _,_,oc,_,_,valid,_ = okxdata(ok)
        with np.load('minute.npz') as z:
            bc,v = z['c'],z['v']
    valid &= np.isfinite(bc).all(1)&(v>0).all(1)&(bc[:,-1]==bn[:,4])
    valid &= np.isclose(v.sum(1),bn[:,5])&(bc.min(1)>=bn[:,3])&(bc.max(1)<=bn[:,2])
    np.testing.assert_array_equal(bn[:,0],ok[:,0])
    calls = pd.read_csv(HERE/'results/calls.csv')
    same = calls[calls.clear&(calls.sequence=='same')]
    rows = []
    for (t,s),part in same.groupby(['decision_ms','breach']):
        i = (t-int(bn[0,0]))//300000-2
        a = b = None
        if i<0 or not valid[i]:
            state = 'unavailable'
        else:
            assert bn[i,0]+600000==t
            a,b = first(bc[i],bn,i,s),first(oc[i],ok,i,s)
            state = ('neither' if a is None and b is None else 'one' if None in (a,b)
                     else 'tie' if a==b else 'distinct')
        rows.append(dict(decision_ms=t,breach=s,records=len(part),bn_min=a,okx_min=b,state=state))
    df = pd.DataFrame(rows)
    assert df.records.sum()==len(same)==661
    df.to_csv(out,index=False)
    print(df.groupby('state').records.agg(['size','sum']))


if __name__=='__main__':
    p = argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    main(p.parse_args().out)

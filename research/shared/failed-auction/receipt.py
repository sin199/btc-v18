"""Obtain adjacent aggregate prints and mark-to-market evidence after the X / I lock."""
from pathlib import Path
import sys
import subprocess
import numpy as np
import pandas as pd

from market import ROOT, START, MIN, read
from events import ZIP
from prints import Tape


def locate(a, due, high, low):
    idx=int(np.searchsorted(a[:,1],due))
    out=dict(due=due,prev_id=-1,prev_ms=-1,prev_cents=-1,trade_id=-1,ms=-1,cents=-1)
    if idx:
        out.update(zip(['prev_id','prev_ms','prev_cents'],a[idx-1,:3].tolist()))
    if idx<len(a):
        out.update(zip(['trade_id','ms','cents'],a[idx,:3].tolist()))
    if idx==0 or idx==len(a):
        cause='unbracketed'
    elif out['prev_id']+1!=out['trade_id'] or not out['prev_ms']<due<=out['ms']:
        cause='gap'
    elif out['ms']>due+5000 or out['ms']//MIN!=due//MIN:
        cause='late'
    elif not low<=out['cents']<=high:
        cause='outside'
    else:
        cause='ok'
    return dict(out,reason=cause)


def collect(grid, book, perp, mark, rates):
    targets=sorted({int(t)+d*1000+h*MIN for t in grid.t for d in (15,89) for h in (0,30)})
    evid=[]
    for x in targets:
        i=(x-START)//MIN
        samples=book.minute((x//MIN)*MIN)
        hi,lo=np.rint(perp[i,2:4]*100).astype('int64')
        if perp[i,5]<=0:
            hi=lo=-1
        evid.append(locate(samples,x,hi,lo))
    proof=pd.DataFrame(evid).set_index('due')
    results=[]
    for d in (15,89):
        due=grid.t.values+1000*d
        first=proof.loc[due].reset_index()
        last=proof.loc[due+30*MIN].reset_index()
        x=first.cents.where(first.reason.eq('ok'))/100
        y=last.cents.where(last.reason.eq('ok'))/100
        sign=np.sign(y-x).fillna(0).astype(int)
        paid=np.zeros(len(grid),int)
        cash=np.zeros(len(grid))
        for j,(t,u) in enumerate(zip(first.ms,last.ms)):
            if first.reason.iat[j]!='ok' or last.reason.iat[j]!='ok':
                cash[j]=np.nan
                continue
            nxt=(t-START)//(480*MIN)+1
            settle=START+nxt*480*MIN
            if t<settle<=u:
                paid[j]=1
                cash[j]=mark[nxt*480-1,1]*rates[nxt,1]
        results.append(pd.DataFrame(dict(t=grid.t.values,delay=d,entry=x,exit=y,sign=sign,
                                         reason_in=first.reason,reason_out=last.reason,
                                         wait_in=first.ms-first.due,wait_out=last.ms-last.due,
                                         paid=paid,fund=1.e4*cash/x,gross=1.e4*(y-x)/x)))
    return proof.reset_index(),pd.concat(results,ignore_index=True)


def run(raw,folder,out):
    for f in ('TIMES','OUTSIDE','PATHS'):
        subprocess.run(['sha256sum','--quiet','-c',f+'.sha256'],cwd=ROOT,check=True)
    data=collect(pd.read_csv(ROOT/'anchor/target.csv'),Tape(folder),
                 *(read(raw,k) for k in ['perp','mark','fee']))
    out.mkdir(exist_ok=False)
    data[0].to_csv(out/'neighbors.csv.gz',index=False,compression=ZIP)
    data[1].to_csv(out/'arrival.csv.gz',index=False,compression=ZIP)
    print(data[0].reason.value_counts())
    print(data[1].groupby('delay')[['wait_in','wait_out']].max())


if __name__=='__main__':
    assert __debug__
    run(*map(Path,sys.argv[1:]))

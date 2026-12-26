"""EL01B frozen retrospective matches. No outcome arrays or derived labels."""
from collections import defaultdict
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from archive import ROOT,series
from screen import bars,history,HOUR,MIN,START,BREAK,TEST,STOP


def build(cache):
    g=pd.read_csv(ROOT/'locked/grid.csv.gz').set_index('t')
    b,e=[series(cache,k) for k in ('bt5','et5')]
    frame=bars(b)
    scale=np.sqrt(history(frame.r**2,frame.valid&bars(e).valid).mean())*10000
    p=np.rint(b[::3,1]*10000).astype('int64')
    c=np.rint(b[2::3,4]*10000).astype('int64')
    ranks=pd.DataFrame({'t':frame.t,'band':abs(c-p)*2000//p,
                        'risk':np.searchsorted([15,25,40],scale,side='right')}).set_index('t')
    g=g.join(ranks).reset_index()
    rows=[]
    for period,lo,hi in [('early',START,BREAK-75*MIN),('main',TEST,STOP)]:
        x=g[g.t.between(lo,hi)&g.ready.eq(1)&g.quiet.eq(1)]
        history_by_slot=defaultdict(list)
        used=set()
        for r in x.itertuples():
            key=(r.btc,r.band,r.t//(4*HOUR)%6,r.risk)
            if not r.candidate and r.btc:
                history_by_slot[key].append(r.t)
            if not r.raw_alert:
                continue
            control=0
            for z in reversed(history_by_slot[key]):
                if z<r.t-60*24*HOUR:
                    break
                if z<=r.t-HOUR and z not in used:
                    control=z
                    used.update(range(z-45*MIN,z+HOUR,15*MIN))
                    break
            rows.append((period,r.t,-r.btc,r.side,r.band,r.risk,control))
    result=pd.DataFrame(rows,columns=['period','t','side','eth','band','risk','control'])
    assert result.t.is_unique and result.loc[result.control>0,'control'].sort_values().diff().dropna().min()>=HOUR
    return result


if __name__=='__main__':
    p=build(Path(sys.argv[1]))
    out=Path(sys.argv[2])
    out.mkdir(exist_ok=False)
    p.to_csv(out/'pairs.csv',index=False)
    print(p.groupby(['period','side']).control.agg(['size',lambda s:(s>0).sum()]))

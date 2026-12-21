"""Offline comparison of four counterfactual alert frequencies. No delivery code."""
import argparse
from collections import Counter
from pathlib import Path
import json
from model import (ROOT, STEP, D, CAL, END, H, YEARS, SYMBOL, inputs, clocks, market,
                   select, rate, np, pd, guard)
from transfer import tape, check

POLICIES = ('original','gap_only','cap_only','all')
HERE = ROOT/'frequency'


def admit(indices, gap, max_count):
    used = Counter()
    previous = -100
    for i in indices:
        day = i//D
        active = i-previous >= gap and used[day] < max_count
        if active:
            used[day] += 1
            previous = i
        yield active


def data(y,k):
    return (tape if y==2024 else market)(y,k,END)


def predict(out):
    guard()
    for name in ('FROZEN','PRIOR','PRIOR_LOCK'):
        check(name+'.sha256')
    tables=[]
    for y in (2024,*YEARS):
        folder = ROOT/'prior' if y==2024 else ROOT
        old = pd.read_csv(folder/'forecasts/calls.csv')
        for k in SYMBOL:
            rec=json.loads((folder/f'locked/{k}{y}.json').read_text())
            b=data(y,k)
            x=inputs(b)
            a=clocks(b,x)
            ix=np.arange(CAL,END-H)
            valid=x.iloc[ix].notna().all(axis=1).values
            raw=np.zeros((len(ix),2))
            raw[valid]=rate(rec['A1'],a.loc[ix[valid]])
            norm=raw/rec['A1']['cuts']
            eligible=(norm.max(axis=1)>=1)&(norm[:,0]!=norm[:,1])
            i=ix[eligible]
            v=rate(rec['V23'],x.loc[i])
            rel=v/rec['V23']['cuts']
            s=np.sign(rel[:,0]-rel[:,1]).astype(int)
            g=pd.DataFrame(dict(year=y,venue=k,i=i,t=b.t.values[i],side=s,
                                a_up=raw[eligible,0],a_down=raw[eligible,1],v_up=v[:,0],v_down=v[:,1]))
            for name,(gap,cap) in zip(POLICIES,[(6,3),(6,D),(1,3),(1,D)]):
                g[name]=list(admit(i,gap,cap))
            original=old[(old.year==y)&(old.venue==k)&old.A1_sent.ne(0)]
            np.testing.assert_array_equal(g[g.original][['i','side']],original[['i','V23']])
            assert np.array_equal(ix[select(raw,rec['A1']['cuts'],b.t.values[ix])[0]!=0],i[g.original])
            tables.append(g)
    df=pd.concat(tables,ignore_index=True)
    out.mkdir(parents=True,exist_ok=False)
    df.to_csv(out/'calls.csv',index=False)
    print(df.groupby(['year','venue'])[list(POLICIES)].sum())


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    predict(p.parse_args().out)

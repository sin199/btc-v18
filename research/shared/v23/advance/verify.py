"""Independent scalar checks and fixed-horizon marks for admission decisions."""
import argparse
from pathlib import Path
from model import ROOT, np, pd, guard, market, END, CAL, D, STEP
from transfer import tape, check
import runpy
scalar = runpy.run_path(str(ROOT.parent/"foundation"/"verify.py"))
first_events, audit_path = scalar["first_events"], scalar["audit_path"]
from engine import read_market, SLOT


def verify(out):
    guard()
    for manifest in ['FROZEN.sha256','RESULTS.sha256','PRICES.sha256','PRIOR.sha256','PRIOR_LOCK.sha256']:
        check(manifest)
    counts, marks = [], []
    for folder in [ROOT,ROOT/'prior']:
        read = lambda name: pd.read_csv(folder/name,float_precision='round_trip')
        ledger = read('results/ledger.csv')
        pred = read('forecasts/calls.csv')
        pool = read('results/pools.csv')
        minutes = {key:q.to_numpy() for key,q in read('complete/bars.csv').groupby(['venue','parent'])}
        for (year,k),g in ledger.groupby(['year','venue']):
            b = (tape if year==2024 else market)(year,k,END)
            x = b.to_numpy()
            if year==2026:
                m,rates = read_market(k)
                mark = m.set_index('t').mark
            opportunities = {1:0,-1:0}
            valid = {}
            for i in range(CAL,END-12):
                if x[i-288:i+13,5].min()<=0:
                    continue
                c = x[i,4]
                s,h,d = first_events(x,i,c)
                valid[i] = s,h,d
                if h>=4 and s and s==d:
                    opportunities[s]+=1
            assert opportunities == pool[(pool.year==year)&(pool.venue==k)].set_index('side').possible.to_dict()
            issued = pred[(pred.year==year)&(pred.venue==k)].set_index('i')
            assert len(g)==5*(issued.V23_sent.ne(0).sum()+issued.A1_sent.ne(0).sum())
            for cal in ['V23','A1']:
                seq = issued.index[issued[cal+'_sent']!=0].to_numpy()
                assert np.diff(seq).min()>=6 and np.bincount(seq//D).max()<=3
                assert np.array_equal(seq,sorted(g[g.calendar==cal].i.unique()))
            for r in g.itertuples():
                i,t,s = r.i,r.t,r.side
                assert s==issued.at[i,r.rule] and x[i,0]==t
                actual,h,d = valid[i]
                assert h==r.first25 and r.coarse==bool(h>=4 and s and s==d==actual)
                start = (h-1)*STEP
                if h==3 or (h>3 and d==2):
                    q=minutes[k,t+start]
                    assert len(q)==5
                    np.testing.assert_allclose([q[0,3],max(q[:,4]),min(q[:,5]),q[-1,6]],
                                               x[i+h,1:5],atol=1e-8,rtol=0)
                    for z in q:
                        up = (z[4]-x[i,4])>=x[i,4]*.0025-1e-8
                        down = (x[i,4]-z[5])>=x[i,4]*.0025-1e-8
                        if up or down:
                            start = int(z[2])-t
                            d = 2 if up and down else 1 if up else -1
                            break
                for sec in (15,89,90):
                    good = bool(sec<90 and s and actual==d==s and start>=600000+sec*1000)
                    assert getattr(r,'hit'+str(sec))==good
                    assert getattr(r,'joint'+str(sec))==(good and r.target)
                if not s:
                    continue
                status,_,path = audit_path(x,i,s,t)
                assert status==r.status and bool(path)==r.fill
                assert r.target==bool(path and 'target' in path[3])
                if path:
                    entry,end,exit_px,reason=path
                    move=exit_px/entry-1
                    net=s*move*10000.001-7*(2+move)
                    assert abs(net-r.net)<1e-7 and abs(s*move*10000.005-15*(2+move)-r.stress)<1e-7
                    if year==2026:
                        for stamp in range(((t+STEP)//SLOT+1)*SLOT,end+1,SLOT):
                            row=rates.loc[stamp]
                            net-=s*row.rate*(row.mark if np.isfinite(row.mark) else mark.loc[stamp])*1e4/entry
                        assert abs(net-r.funded)<1e-7
                if r.rule=='V23':
                    move=x[i+12,4]/x[i+2,1]-1
                    net=s*move*10000.001-7*(2+move)
                    marks.append(dict(year=year,venue=k,calendar=r.calendar,side=s,status=status,
                        hit=r.hit15,right=s*move>0,positive=net>0,negative=net<0,
                        net=net,stress=s*move*10000.005-15*(2+move)))
            counts.append(dict(year=year,venue=k,checked=len(g),windows=len(valid)))
    out.mkdir(parents=True,exist_ok=False)
    pd.DataFrame(counts).to_csv(out/'checks.csv',index=False)
    data = pd.DataFrame(marks)
    keys=['year','venue','calendar','status','side']
    tab=data.groupby(keys).agg(n=('net','size'),early=('hit','sum'),right=('right','sum'),
        positive=('positive','sum'),negative=('negative','sum'),net=('net','mean'),stress=('stress','mean'))
    tab.to_csv(out/'gates.csv')
    print(sum(r['checked'] for r in counts))
    print(data.query('year==2026 and calendar=="V23"').groupby('status').net.agg(['size','mean']))
    print(data.query('year==2026 and calendar=="V23" and status!="filled"').agg(
          {'net':'mean','positive':'sum','negative':'sum','right':'sum','hit':'sum'}))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('out',type=Path)
    verify(parser.parse_args().out)

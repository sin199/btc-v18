"""Second pass using scalar OHLC events, transaction paths and policy counters."""
import argparse
from pathlib import Path
from cadence import data, D, STEP, POLICIES, np, pd, HERE, ROOT
import runpy
scalar = runpy.run_path(str(ROOT.parent/"foundation"/"verify.py"))
first_events, audit_path = scalar["first_events"], scalar["audit_path"]
from detail import read


def run(folder,out):
    calls,_=read()
    ledger=pd.read_csv(folder/'ledger.csv',float_precision='round_trip')
    summary=pd.read_csv(folder/'summary.csv')
    prices=pd.read_csv(HERE/'prices/bars.csv',float_precision='round_trip')
    minutes={k:v for k,v in prices.groupby(['venue','parent'])}
    np.testing.assert_array_equal(ledger[calls.columns],calls)
    checks=[]
    for (y,k),g in ledger.groupby(['year','venue']):
        x=data(y,k).values
        assert g.valid.all()
        for rule in POLICIES:
            sent=[]
            for r in g.itertuples(index=False):
                capped=rule in ('original','cap_only') and len(sent)>=3 and sent[-3]//D==r.i//D
                early=rule in ('original','gap_only') and bool(sent) and r.i-sent[-1]<6
                expected=not (capped or early)
                assert expected==getattr(r,rule)
                if expected:
                    sent.append(r.i)
        marks={-1:[],1:[]}
        for r in g.itertuples(index=False):
            i,t,s=r.i,r.t,r.side
            c=x[i,4]
            actual,h,d=first_events(x,i,c)
            assert r.coarse==bool(s and s==actual==d and h>=4)
            start=(h-1)*STEP
            if h==3 or (h>3 and d==2):
                bars=minutes[k,t+start]
                assert len(bars)==5
                for z in bars.itertuples():
                    up=z.high-c>=.0025*c-1e-8
                    down=c-z.low>=.0025*c-1e-8
                    if up or down:
                        start=z.t-t
                        d=2 if up and down else 1 if up else -1
                        break
            valid=bool(actual and actual==d and start>=615000)
            assert valid==(r.state15=='eligible')
            assert r.hit15==bool(valid and actual==s)
            assert r.hit89==bool(valid and actual==s and start>=689000)
            assert not r.hit90
            if valid:
                terminal=next(j for j in range(i+1,i+13) if abs(x[j,4]-c)>=c*.0035-1e-8)
                assert terminal==r.endpoint
                marks[actual].append(terminal)
            if s:
                status,_,path=audit_path(x,i,s,t)
                assert r.status==status and r.fill==bool(path)
                if path:
                    a,_,p,kind=path
                    change=p/a-1
                    assert abs(r.net-(s*change*10000.001-7*(2+change)))<1e-7
                    assert abs(r.stress-(s*change*10000.005-15*(2+change)))<1e-7
        groups={}
        for side,values in marks.items():
            remaining=set(values)
            while remaining:
                first=min(remaining)
                for n in range(first,first+7):
                    if n in remaining:
                        remaining.remove(n)
                        groups[side,n]=first*side
        assert all(r.cluster==groups[r.side35,r.endpoint] for r in g[g.endpoint>0].itertuples())
        ref=ROOT/('prior' if y==2024 else '.')/'results/ledger.csv'
        prev=pd.read_csv(ref)
        a=prev.query('year==@y and venue==@k and calendar=="A1" and rule=="V23"')
        b=g[g.original]
        for col in ['i','side','hit15','hit89','status','coarse','right60']:
            np.testing.assert_array_equal(a[col],b[col])
        for r in summary[(summary.year==y)&(summary.venue==k)].itertuples():
            q=g if not r.side else g[g.side==r.side]
            subset=q[q[r.policy]]
            current=set(subset[subset.hit15].cluster)
            old=set(q[q.original&q.hit15].cluster)
            assert (r.n,r.hit,r.clusters,r.added_clusters,r.lost_clusters)==(
                len(subset),sum(subset.hit15),len(current),len(current-old),len(old-current))
        checks.append(dict(year=y,venue=k,verified=len(g),original_matches=len(b)))
    pd.DataFrame(checks).to_csv(out,index=False,mode='x')
    print(sum(r['verified'] for r in checks),'candidates checked')


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('folder',type=Path)
    p.add_argument('out',type=Path)
    args=p.parse_args()
    run(args.folder,args.out)

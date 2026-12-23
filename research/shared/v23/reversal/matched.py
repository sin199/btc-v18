"""Exploratory equal-count attribution and non-overlapping long-call diagnostics."""
from freeze import HERE,read,check,sys,Path,np,pd,D,STEP


def matched(a,venue,side):
    # Every trial from the main four historical segments is fully priced.
    assert a.complete.all()
    stats = a if not side else a[a.side==side]
    strata = []
    for (y,d,s),q in stats.groupby(['year','day','side']):
        c,h = q[q.combined=='sent'],q[q.hour=='sent']
        take = min(len(c),len(h))
        if not take:
            continue
        def grade(frame):
            return frame[['correct89','joint89','net89','faded89']].mean().values
        strata.append([y,d,s,take,*(take*grade(c)),*(take*grade(h))])
    blocks = np.zeros((48,9))
    for y,d,s,n,*v in strata:
        blocks[(y-2022)*12+(d-275)//30] += np.array([n,*v])
    total = blocks.sum(0)
    count = total[0]
    assert count>0
    draws = np.random.default_rng(2322).integers(48,size=(10000,48))
    trial = blocks[draws].sum(1)
    trial = trial[trial[:,0]>0]
    changes = (trial[:,1:5]-trial[:,5:9])/trial[:,:1]
    left,right = np.percentile(changes,[2.5,97.5],axis=0)
    for i,metric in enumerate(['accuracy','joint','net','faded']):
        main,base = total[i+1]/count,total[i+5]/count
        yield dict(venue=venue,side=side,metric=metric,budget=int(count),strata=len(strata),
                   combined=main,hour=base,delta=main-base,low=left[i],high=right[i])


def run(out):
    check('ACTIONS','RESULTS')
    ledger = read(HERE/'results/ledger.csv.gz')
    q = ledger[ledger.year>=2022].copy()
    q['quarter'] = (q.j//D-275)//90
    comparison,periods = [],[]
    for venue,f in q.groupby('venue'):
        for side in [0,1,-1]:
            comparison.extend(matched(f[f.year<2026],venue,side))
        for (y,quarter),part in f.groupby(['year','quarter']):
            for s in [1,-1]:
                chosen = part[(part.combined=='sent')&(part.side==s)]
                start = int((part.t-(part.j+1)*STEP).iloc[0])+(275+quarter*90)*D*STEP
                periods.append(dict(venue=venue,year=y,quarter=quarter,side=s,start=start,
                     sent=len(chosen),right=int(sum(chosen.correct89)),correct=chosen.correct89.mean(),
                     held=int(sum(chosen.held89)),joint=int(sum(chosen.joint89)),
                     positive=int(sum(chosen.net89>0)),net=chosen.net89.mean()))
    f = q[(q.year==2026)&(q.combined=='sent')&(q.side==1)].copy()
    f['utc'] = pd.to_datetime(f.t,unit='ms',utc=True)
    f['same_time'] = f.duplicated('t',keep=False)
    cols = ['venue','utc','same_time','gross15','gross89','mid3089','mid4589','joint89','net89','stress89']
    out.mkdir(exist_ok=False)
    f[cols].sort_values(['utc','venue']).to_csv(out/'last_long.csv',index=False)
    pd.DataFrame(comparison).to_csv(out/'matched.csv',index=False)
    pd.DataFrame(periods).to_csv(out/'segments.csv',index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))

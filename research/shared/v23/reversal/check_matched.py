"""Independently inverse-weight individual reminders at common monthly side counts."""
from freeze import HERE,sys,Path,read,np,pd
from audit_timing import eq


def run(out):
    ledger = read(HERE/'results/ledger.csv.gz')
    table = read(HERE/'extra/matched.csv')
    quarter = read(HERE/'extra/segments.csv')
    latest = read(HERE/'extra/last_long.csv')
    expected = ledger[(ledger.combined=='sent')&(ledger.side==1)&(ledger.year==2026)]
    assert len(latest)==len(expected)
    for r in latest.itertuples():
        t = pd.Timestamp(r.utc).value//10**6
        sub = expected[expected.t==t]
        other = sub[sub.venue==r.venue].iloc[0]
        eq([r.gross15,r.gross89,r.mid3089,r.mid4589,r.joint89,r.net89,r.stress89],
           [other.gross15,other.gross89,other.mid3089,other.mid4589,other.joint89,other.net89,other.stress89])
        assert (len(sub)==2)==r.same_time
    for r in quarter.itertuples():
        f = ledger[(ledger.venue==r.venue)&(ledger.year==r.year)&(ledger.combined=='sent')
                   &(ledger.side==r.side)&(ledger.t>r.start)&(ledger.t<=r.start+90*86400000)]
        eq([len(f),sum(f.correct89),f.correct89.mean(),sum(f.held89),sum(f.joint89),
            sum(f.net89>0),f.net89.mean()],[r.sent,r.right,r.correct,r.held,r.joint,r.positive,r.net])
    rows = []
    for (k,s),g in table.groupby(['venue','side']):
        f = ledger[(ledger.venue==k)&ledger.year.between(2022,2025)].copy()
        if s:
            f = f[f.side==s].copy()
        f['block'] = (f.year-2022)*12+((f.j//288)-275)//30
        cols = ['correct89','joint89','net89','faded89']
        count = f[['combined','hour']].eq('sent').groupby([f.block,f.side]).transform('sum')
        bounds = count.min(axis=1)
        weights = np.zeros((48,9))
        for i,name in enumerate(['combined','hour']):
            keep = f[name].eq('sent')&bounds.gt(0)
            weight = (bounds[keep]/count.loc[keep,name]).to_numpy()
            ids = f.block[keep].to_numpy()
            if not i:
                np.add.at(weights[:,0],ids,weight)
            np.add.at(weights[:,1+4*i:5+4*i],ids,weight[:,None]*f.loc[keep,cols].to_numpy(dtype=float))
        n = weights[:,0].sum()
        trials = np.zeros((10000,48))
        for row in np.random.default_rng(2322).integers(48,size=(10000,48)).T:
            trials[np.arange(10000),row] += 1
        sums = trials@weights
        diffs = (sums[:,1:5]-sums[:,5:])/sums[:,:1]
        for i,key in enumerate(['accuracy','joint','net','faded']):
            r = g[g.metric==key].iloc[0]
            left,right = np.quantile(diffs[:,i],[.025,.975])
            a,b = weights[:,i+1].sum()/n,weights[:,i+5].sum()/n
            eq([n,a,b,a-b,left,right],[r.budget,r.combined,r.hour,r.delta,r.low,r.high])
        rows.append(dict(venue=k,side=s,matched=int(round(n)),metrics=len(g)))
    pd.DataFrame(rows).to_csv(out,index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))

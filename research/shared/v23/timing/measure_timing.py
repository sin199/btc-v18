"""Only the outcome stage imports the trade ledger and uses the funding calendar."""
from source import HERE, D,H,SLOT,STEP,Path,verify,np,pd,tape,sys
from judge import path
from model import outcomes
from grade import events,report
from learn import read

RULES=['all','previous','slow','active','chain','a1','hour','long','short']


def evaluate(group,b,ticks,valid):
    g=events(group,ticks)
    g['complete']=valid[g.j]
    # No advance knowledge of outages in the calendar. Incomplete is never a hit.
    bad=~g.complete
    g.loc[bad,['initial15','initial89','later15','later89','eligible15','eligible89']]=0
    for s in (1,-1):
        group_start=-100
        for i,at in (g.j+g.first35)[g.eligible15==s].sort_values().items():
            if at>group_start+6:
                group_start=at
            g.loc[i,'cluster']=s*group_start
    g.loc[bad,'cluster']=0
    g['reason']=np.select([bad,g.first25.between(0,10),g.first25.lt(0)|g.close_side.eq(0),
                           g.initial15.eq(0),g.eligible15.eq(0),g.eligible15.eq(g['all'])],
                          ['incomplete','early','quiet','conflict','repriced','correct'],'wrong')
    k=g.venue.iat[0]
    rates=read(HERE/'data/funding.csv')
    f=rates[(rates.venue==k)&rates.stamp.between(b.t.iat[0],b.t.iat[-1])]
    off=(f.stamp-f.time_ms).abs()>1000
    for row in f[off].itertuples():
        # No path may include the anomalous slot or the actual late settlement.
        assert not (g.t.between(row.stamp-H*STEP,row.time_ms)).any()
    on=f[~off].set_index('stamp')
    funding=(b.set_index('t').close.loc[on.index]*on.rate).to_dict()
    y=outcomes(b)
    ledger=[]
    for r in g.itertuples():
        j=r.j
        for s in (1,-1):
            leg=path(s if r.complete else 0,j,r.t,b,y,funding)
            if not r.complete:
                leg['status']='incomplete'
            move=s*(b.close.iat[j+H]-b.open.iat[j+2])>0
            ledger.append(dict(venue=k,year=r.year,j=j,t=r.t,side=s,right60=bool(r.complete and move),**leg))
    return g,pd.DataFrame(ledger)


def paired(g,name):
    week=(g.j//D-275)//7
    ok=g['all'].eq(g.eligible15)
    keep=g[name].ne(0)
    ratio=keep.groupby([week,g['all']]).transform('mean')
    daily=np.zeros((52,3))
    np.add.at(daily,week,np.column_stack([keep,keep&ok,ratio*ok]))
    n,h,e=daily.sum(0)
    sample=np.random.default_rng(2304).integers(0,52,(10000,52))
    size,hits,control=daily[sample].sum(1).T
    assert size.min()>0
    lo,hi=np.quantile((hits-control)/size,[.00625,.99375])
    return dict(rule=name,total=len(g),kept=int(n),hits=int(h),expected=e,rate=h/n,reference=e/n,
                diff=(h-e)/n,low=lo,high=hi)


def run(out):
    verify('INPUTS','DATA','CALLS')
    f=read(HERE/'forecasts/calls.csv')
    frames,ledgers,summary,pairs,reasons=[],[],[],[],[]
    for (k,y),part in f.groupby(['venue','year']):
        meta=dict(venue=k,year=y)
        g,legs=evaluate(part,*tape(k,y))
        frames.append(g)
        ledgers.append(legs)
        for name in RULES:
            # report uses 'select' as the fixed-time comparison mask.
            for row in report(g.assign(select=g.chain),legs,name):
                if row['scope']=='same' and name in ('previous','slow','active','chain'):
                    continue
                summary.append(dict(**meta,**row))
            if name in ('chain','previous','slow','active'):
                pairs.append(dict(**meta,**paired(g,name)))
                for a,group in g.groupby(g[name].ne(0)):
                    reasons.append(dict(**meta,rule=name,kept=a,n=len(group),
                         **{key:int(sum(group.reason==key)) for key in
                          ['incomplete','early','quiet','conflict','repriced','wrong','correct']}))
    out.mkdir(exist_ok=False,parents=True)
    for name,items in [('events',frames),('ledger',ledgers)]:
        pd.concat(items,ignore_index=True).to_csv(out/(name+'.csv.gz'),index=False,
                                                  compression={'method':'gzip','mtime':0})
    for name,rows in [('summary',summary),('matched',pairs),('reasons',reasons)]:
        pd.DataFrame(rows).to_csv(out/(name+'.csv'),index=False)
    print(pd.DataFrame(pairs).query("rule=='chain'").round(5).to_string(index=False))


if __name__=='__main__':
    run(Path(sys.argv[1]))

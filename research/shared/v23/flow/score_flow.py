"""Outcome ledger. Only evaluate calls matching the pre-scoring manifest."""
from gather import HERE,SETS,DATA,Path,sys,np,pd,D,H,STEP,SLOT,verify,tape
from model_flow import RULES
from model import outcomes
from judge import path
from grade import events,report
from settlement import settlement


def read(file):
    return pd.read_csv(file,float_precision='round_trip')


def funding(k,y,b):
    if y>=2024:
        return settlement(k,b)
    rates=read(DATA/'funding.csv').set_index('stamp').rate
    f=rates.loc[b.t.iat[0]:b.t.iat[-1]]
    return (b.set_index('t').close.loc[f.index]*f).to_dict()


def process(k,y,calls):
    b,ticks,valid,_,_=tape(k,y)
    np.testing.assert_array_equal(b.t.values[calls.j],calls.t)
    g=events(calls,ticks)
    g['complete']=valid[g.j]
    bad=~g.complete
    if bad.any():
        # Keep unavailable alerts in the denominator, but exclude from all successes.
        g.loc[bad,['eligible15','eligible89','initial15','initial89','later15','later89','cluster']]=0
        for s in (1,-1):
            start=-100
            for i,end in (g.j+g.first35)[g.eligible15==s].sort_values().items():
                if end-start>6:
                    start=end
                g.at[i,'cluster']=s*start
    rates=funding(k,y,b)
    result=outcomes(b)
    ledger=[]
    for r in g.itertuples():
        j=r.j
        for side in [1,-1]:
            leg=path(side if r.complete else 0,j,r.t,b,result,rates)
            if not r.complete:
                leg['status']='incomplete'
            right=r.complete and side*(b.close.iat[j+H]-b.open.iat[j+2])>0
            ledger.append(dict(venue=k,year=y,j=j,t=r.t,side=side,right60=right,**leg))
    return g,pd.DataFrame(ledger)


def paired(g,days):
    q=g[g.disagree]
    week=(q.j//D-275)//7
    mask=q.eligible15!=0
    n=(days+6)//7
    mat=np.zeros((n,3))
    a=q.main==q.eligible15
    b=q.match==q.eligible15
    np.add.at(mat,week,np.column_stack([np.ones(len(q)),a,b]))
    idx=np.random.default_rng(2305).integers(n,size=(10000,n))
    m,h,p=mat[idx].sum(axis=1).T
    assert m.min()>0
    lo,hi=np.quantile((h-p)/m,[.005,.995])
    return dict(calls=len(g),disputes=len(q),eligible=sum(mask),missing=sum(~q.main_ok),
        late_missing=sum(~q.lag10_ok),swaps=sum(q.main!=q.match),gained=sum(a&~b),lost=sum(~a&b),
        delta=a.mean()-b.mean(),low=lo,high=hi,unresolved=sum(~q.complete),
        **{name:int(sum(q[name]==q.eligible15)) for name in RULES})


def run(out):
    verify('INPUTS','DATA','PREDICTIONS')
    f=read(HERE/'forecasts/calls.csv')
    alerts,ledgers,groups,pairs=[],[],[],[]
    for k,y,days in SETS:
        part=f[(f.venue==k)&(f.year==y)]
        g,legs=process(k,y,part)
        alerts.append(g)
        ledgers.append(legs)
        pairs.append(dict(venue=k,year=y,**paired(g,days)))
        for name in RULES:
            for item in report(g.assign(select=g.disagree),legs,name):
                # Missed waves refer to the original calendar only.
                if item['scope']=='all':
                    groups.append(dict(venue=k,year=y,**item))
    out.mkdir(parents=True,exist_ok=False)
    for name,df in [('alerts',alerts),('ledger',ledgers)]:
        pd.concat(df,ignore_index=True).to_csv(out/(name+'.csv.gz'),index=False,compression=dict(method='gzip',mtime=0))
    pd.DataFrame(groups).to_csv(out/'summary.csv',index=False)
    p=pd.DataFrame(pairs)
    p.to_csv(out/'paired.csv',index=False)
    print(p.round(4).to_string(index=False))


if __name__=='__main__':
    run(Path(sys.argv[1]))

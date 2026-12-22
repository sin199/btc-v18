"""Join locked decisions to immutable public history. Equal counts are diagnostic only."""
from venues import HERE,PRIMARY,GROUPS,TIMING,FLOW,Path,sys,D,np,pd,verify
from forecast import RULES
from grade import report
from learn import read

KEY=['venue','year','t','j']
LABELS=['initial15','eligible15','initial89','eligible89','first25','first35','cluster','complete']


def pinned():
    verify('DATA','PREDICTIONS')
    from source import verify as check_timing
    from gather import verify as check_flow
    check_timing('RESULTS')
    check_flow('RESULTS')


def join():
    f=read(HERE/'forecasts/calls.csv')
    groups=[]
    paths=[]
    for folder,file in [(TIMING,'events'),(FLOW,'alerts')]:
        r=folder/'results'
        labels=read(r/(file+'.csv.gz'))
        ledger=read(r/'ledger.csv.gz')
        if folder==TIMING:
            labels=labels[labels.venue=='bn']
            ledger=ledger[ledger.venue=='bn']
        groups.append(labels[KEY+LABELS])
        paths.append(ledger)
    old=pd.concat(groups,ignore_index=True)
    q=f.merge(old,on=KEY,how='left',validate='1:1')
    legs=pd.concat(paths,ignore_index=True)
    assert q.complete.eq(True).all() and len(q)==len(f)==len(old)==3973
    assert len(legs)==2*len(f) and not legs.duplicated(KEY+['side']).any()
    return q,legs


def exact(g):
    # Removing a single unresolved last switch is only possible retrospectively.
    h=g.main.values.copy()
    if g.balance.iat[-1]:
        j=np.flatnonzero(h!=g.base.values)[-1]
        h[j]=g.base.iat[j]
    assert h.sum()==g.base.sum()
    return h


def paired(g,y,days):
    weeks=(g.j//D-275)//7
    count=(days+6)//7
    a=g.main.eq(1)
    b=g.base.eq(1)
    up=g.eligible15.eq(1)
    down=g.eligible15.eq(-1)
    table=np.zeros((count,3))
    np.add.at(table,weeks,np.column_stack([up,up&a,up&b]))
    idx=np.random.default_rng(2306).integers(0,count,(10000,count))
    n,h,old=table[idx].sum(axis=1).T
    valid=n>0
    tail=.0125 if y in PRIMARY else .025
    lo,hi=np.quantile((h-old)[valid]/n[valid],[tail,1-tail])
    def change(rule,ref,truth):
        return int(sum((g[rule]==1)&truth)-sum((g[ref]==1)&truth))
    return dict(n=len(g),up=sum(up),down=sum(down),base_long=sum(b),main_long=sum(a),raw_flips=sum(g.raw!=g.base),
       kept_flips=sum(a!=b),fallback=sum(~g.raw_ok),fallback10=sum(~g.slowraw_ok),zero_resamples=sum(~valid),
       base_up=sum(b&up),main_up=sum(a&up),up_gain=sum(a&~b&up),up_loss=sum(b&~a&up),
       down_gain=sum(~a&b&down),down_loss=sum(~b&a&down),up_delta=change('main','base',up)/sum(up),
       level=1-2*tail,low=lo,high=hi,exact_up_change=change('exact','base',up),
       exact_down_change=-change('exact','base',down),up_change89=change('main','base',g.eligible89.eq(1)),
       up_change_lag10=change('slow','slowbase',up))


def run(out):
    pinned()
    f,legs=join()
    scores,pairs,rows=[],[],[]
    for k,y,days in GROUPS:
        meta=dict(venue=k,year=y)
        part=lambda a:a[(a.venue==k)&(a.year==y)]
        g=part(f).copy().reset_index(drop=True)
        g['exact']=exact(g)
        g['closed_pair']=np.where(g.exact!=g.base,(g.exact.ne(g.base).cumsum()+1)//2,0)
        rows.append(g)
        pairs.append(dict(**meta,**paired(g,y,days)))
        for key in RULES+['exact']:
            for r in report(g.assign(select=1),part(legs),key):
                if r['scope']=='all':
                    scores.append(dict(**meta,**r))
    out.mkdir(exist_ok=False,parents=True)
    pd.DataFrame(scores).to_csv(out/'summary.csv',index=False)
    pd.DataFrame(pairs).to_csv(out/'paired.csv',index=False)
    pd.concat(rows,ignore_index=True).to_csv(out/'alerts.csv.gz',index=False,
                                             compression={'method':'gzip','mtime':0})
    print(pd.DataFrame(pairs)[['year','venue','main_up','base_up','up_delta','low','high','down_gain','down_loss']].round(4))


if __name__=='__main__':
    run(Path(sys.argv[1]))

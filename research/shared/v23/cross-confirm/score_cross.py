"""Grade frozen cross-market confirmation at the original alert times."""
from freeze_cross import HERE,Path,sys,KEY,GZIP,np,pd,pin,read,all_inputs

RULES=('all','local','peer_vote','peer_alert','consensus','strict','stale','stale_strict')


def accept(f,rule):
    return np.ones(len(f),bool) if rule=='all' else f[rule].to_numpy()


def interval(f,rule,side,low_week,high_week):
    q=f if not side else f[f.dual==side]
    truth=(q.dual*q.gross89).gt(0)
    w=q.assign(right=truth,accept=accept(q,rule))
    weeks=np.zeros((high_week-low_week+1,3))
    for (week,_),part in w.groupby(['week','dual']):
        take=part[part.accept]
        weeks[week-low_week]+=[len(take),take.right.sum(),len(take)*part.right.mean()]
    n,ok,expected=weeks.sum(axis=0)
    result=dict(side=side,rule=rule,alerts=len(q),sent=int(n),right=int(ok),matched_right=expected,
                weeks=int(sum(weeks[:,0]>0)))
    if not n:
        return result|dict(correct=np.nan,lo=np.nan,hi=np.nan,delta=np.nan,delta_lo=np.nan,delta_hi=np.nan,draws=0)
    rng=np.random.default_rng(2319)
    idx=rng.integers(len(weeks),size=(10000,len(weeks)))
    denom,a,b=weeks[idx].sum(axis=1).T
    good=denom>0
    low,high=np.percentile(np.c_[a[good],(a-b)[good]]/denom[good,None],[2.5,97.5],axis=0)
    return result|dict(correct=ok/n,lo=low[0],hi=high[0],delta=(ok-expected)/n,
                        delta_lo=low[1],delta_hi=high[1],draws=int(sum(good)))


def summary(f):
    for name in RULES:
        for delay in (15,89):
            for side in (0,1,-1):
                sub=f if not side else f[f.dual==side]
                q=sub[accept(sub,name)]
                signed=q.dual*q[f'gross{delay}']
                cap=signed-q.dual*q[f'fund{delay}']
                eligible=q[f'y{delay}'].eq(q.dual)
                yield dict(rule=name,delay=delay,side=side,available=len(sub),sent=len(q),
                           right=sum(signed>0),accuracy=(signed>0).mean(),waves=q.wave_id[eligible].nunique(),
                           net=(cap-q[f'fee{delay}']).mean(),stress=(cap-q[f'stress{delay}']).mean(),
                           flat=sum(signed==0))


def wave_rows(f,venue,sample):
    repo=HERE.parent
    if sample=='archive7':
        x=read(repo/'receipt-extension/results/members.csv.gz').query('ready')
        y=read(repo/'delay-attribution/results/new_members.csv.gz')
        members=pd.concat([x,y],ignore_index=True)
    else:
        members=read(repo/'wave/results/members.csv.gz').rename(columns={'wave':'wave_id'})
        members=members[members.ready & (members.year.lt(2026) if sample=='main' else members.year.eq(2026))]
    m=members[(members.venue==venue)&members.t.ge(f.block.min())]
    for delay in (15,89):
        y=f[f'y{delay}']
        for side in (0,1,-1):
            available=m[m[f'valid{delay}']&(m.side.eq(side) if side else True)]
            denom=set(available.wave_id)
            correct=y.eq(f.dual)&(f.dual.eq(side) if side else True)
            base=set(f.wave_id[correct])
            assert base<=denom
            for name in RULES:
                caught=set(f.wave_id[correct & accept(f,name)])
                yield dict(rule=name,delay=delay,side=side,eligible=len(denom),caught=len(caught),
                           missed=len(denom-caught),baseline=len(base),lost=len(base-caught))


def score(out):
    pin('ACTIONS')
    windows=read(HERE/'predictions/actions.csv.gz')
    f=windows.merge(all_inputs(),on=KEY+['sample','dual','expiry'],validate='1:1')
    assert len(windows)==len(f)
    a,b,c=[],[],[]
    for (k,sample),q in f.groupby(['venue','sample'],sort=False):
        meta=dict(venue=k,sample=sample)
        lo,hi=int(q.week.min()),int(q.week.max())
        a.extend(dict(**meta,**r) for r in summary(q))
        b.extend(dict(**meta,**interval(q,rule,s,lo,hi)) for rule in RULES for s in (0,1,-1))
        c.extend(dict(**meta,**r) for r in wave_rows(q,k,sample))
        print(k,sample,len(q),'confirmed',int(sum(q.consensus)),'passed',int(sum(q.strict)),flush=True)
    out.mkdir(parents=True,exist_ok=False)
    f.to_csv(out/'ledger.csv.gz',index=False,compression=GZIP)
    for name,rows in [('summary',a),('paired',b),('coverage',c)]:
        pd.DataFrame(rows).to_csv(out/f'{name}.csv',index=False)


if __name__=='__main__':
    score(Path(sys.argv[1]))

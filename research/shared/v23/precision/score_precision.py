"""Score the frozen send choices including abstentions and equal-count references."""
from lock_precision import HERE,Path,sys,KEY,DAY,GZIP,pin,read,np,pd,all_inputs

MODES=('old','model','high','verified','old_on_verified')


def join():
    truth=all_inputs()
    a=read(HERE/'predictions/actions.csv.gz')
    keep=a.merge(truth,on=KEY+['sample'],validate='1:1')
    assert len(keep)==len(a) and keep.truth.isin([-1,0,1]).all()
    assert (keep.verified<=keep.high).all()
    return keep


def positions(f,mode,d):
    if mode in ('high','verified'):
        t=f[f[mode]].copy()
    elif mode=='old_on_verified':
        t=f[f.verified].copy()
    else:
        t=f.copy()
    t['side']=t.dual if mode in ('old','old_on_verified') else t.vote
    raw=t.side*t[f'gross{d}']
    signed=raw-t.side*t[f'fund{d}']
    return t.assign(right=raw.gt(0),wins_early=t[f'y{d}'].eq(t.side)&t.side.ne(0),
                    net=signed-t[f'fee{d}'],stress_net=signed-t[f'stress{d}'])


def stats(f):
    for mode in MODES:
        for d in (15,89):
            t=positions(f,mode,d)
            for s in (0,1,-1):
                q=t if not s else t[t.side==s]
                yield dict(mode=mode,delay=d,side=s,base_alerts=len(f),sent=len(q),
                           share=len(q)/len(f),right=sum(q.right),accuracy=q.right.mean(),
                           weeks=q.week.nunique(),net=q.net.mean(),stress=q.stress_net.mean(),
                           waves=q.wave_id[q.wins_early].nunique(),
                           eligible=sum(q[f'y{d}'].ne(0)),flat=sum(q[f'gross{d}'].eq(0)))


def paired(f,mode,side):
    q=f[f.vote==side] if side else f
    if not len(q):
        return None
    tab=q.copy()
    right=(tab.vote*tab.gross89).gt(0)
    before=(tab.dual*tab.gross89).gt(0)
    tab['win']=right
    tab['original']=before
    table=np.zeros((int(f.week.max()-f.week.min())+1,4))
    low=int(f.week.min())
    for (week,_),g in tab.groupby(['week','vote']):
        selected=g[g[mode]]
        nums=[len(selected),int(sum(selected.win)),int(sum(selected.original)),len(selected)*g.win.mean()]
        table[int(week)-low]+=nums
    n,a,b,expect=table.sum(axis=0)
    base=dict(mode=mode,side=side,n=int(n),right=int(a),original_right=int(b),expected_right=expect,
              active_weeks=int(sum(table[:,0]>0)))
    if not n:
        return base | dict(contained=np.nan,acc=np.nan,lo=np.nan,hi=np.nan,
                           same_times_delta=np.nan,st_lo=np.nan,st_hi=np.nan,
                           equal_count_delta=np.nan,ec_lo=np.nan,ec_hi=np.nan)
    rng=np.random.default_rng(2318)
    draw=rng.integers(len(table),size=(10000,len(table)))
    total,win,old,mean=table[draw].sum(axis=1).T
    valid=total>0
    center=np.column_stack([win[valid],win[valid]-old[valid],win[valid]-mean[valid]])/total[valid,None]
    lo,hi=np.percentile(center,[2.5,97.5],axis=0)
    return base | dict(contained=int(sum(valid)),acc=a/n,lo=lo[0],hi=hi[0],
             same_times_delta=(a-b)/n,st_lo=lo[1],st_hi=hi[1],
             equal_count_delta=(a-expect)/n,ec_lo=lo[2],ec_hi=hi[2])


def opportunity(k,sample,f):
    top=HERE.parent
    if sample=='archive7':
        x=read(top/'receipt-extension/results/members.csv.gz').query('ready')
        t=read(top/'delay-attribution/results/new_members.csv.gz')
        members=pd.concat([x,t],ignore_index=True)
    else:
        members=read(top/'wave/results/members.csv.gz').rename(columns={'wave':'wave_id'})
        members=members[members.ready]
        members=members[members.year.lt(2026) if sample=='main' else members.year.eq(2026)]
    w=members[(members.venue==k)&members.t.ge(f.block.min())]
    for d in (15,89):
        eligible=w[w[f'valid{d}']]
        old=positions(f,'old',d)
        old=set(old.wave_id[old.wins_early])
        for s in (0,1,-1):
            valid=eligible if not s else eligible[eligible.side==s]
            denom=set(valid.wave_id)
            base=denom&old
            for mode in MODES:
                obs=positions(f,mode,d)
                found=set(obs.wave_id[obs.wins_early & (obs.side.eq(s) if s else True)])
                assert found<=denom
                yield dict(delay=d,side=s,mode=mode,eligible=len(denom),caught=len(found),
                           missed=len(denom-found),baseline=len(base),lost=len(base-found),
                           gained=len(found-base))


def run(out):
    pin('ACTIONS')
    q=join()
    details,checks,cover,year_rows=[],[],[],[]
    for (k,sample),f in q.groupby(['venue','sample'],sort=False):
        meta=dict(venue=k,sample=sample)
        details.extend(dict(**meta,**r) for r in stats(f))
        cover.extend(dict(**meta,**r) for r in opportunity(k,sample,f))
        for mode in ('high','verified'):
            for s in (0,1,-1):
                r=paired(f,mode,s)
                if r is not None:
                    checks.append(dict(**meta,**r))
        for y,part in f.groupby('year'):
            for r in stats(part):
                year_rows.append(dict(**meta,year=y,**r))
        print(k,sample,len(f),int(sum(f.verified)),flush=True)
    out.mkdir(parents=True,exist_ok=False)
    q.to_csv(out/'ledger.csv.gz',index=False,compression=GZIP)
    for title,rows in [('summary',details),('paired',checks),('coverage',cover),('by_year',year_rows)]:
        pd.DataFrame(rows).to_csv(out/f'{title}.csv',index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))

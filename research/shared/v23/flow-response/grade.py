"""Evaluate decisions exactly as committed, and quantify matching losses separately."""
from forecast_response import (HERE,PARENT,REV,Path,sys,pd,np,read,rev,verify,CASES,D,STEP,RULES,GZIP)
from score_reversal import book,sections,WEEK

PERIODS = ['main','early','2026']


def summary(f,m):
    for d in ('89','15'):
        w = m[m.ready&m['valid'+d]]
        for side in (0,1,-1):
            pool = set(w.wave if not side else w.wave[w.side==side])
            base = set(f.wave[f['early'+d]&f.raw.eq('sent')])&pool
            for name in RULES:
                a = f[(f[name]=='sent')&((f.side==side) if side else True)]
                net = a['net'+d]
                right = a['correct'+d]
                hit = set(a.wave[a['early'+d]])
                assert hit<=pool
                yield dict(rule=name,delay=int(d),side=side,sent=len(a),known=int(a.complete.sum()),
                         right=int(right.sum()),accuracy=right.mean(),paid=int(sum(net>0)),
                         right_unpaid=int(sum(right&(net<=0))),held=int(a['held'+d].sum()),
                         joint=int(a['joint'+d].sum()),caught=len(hit),available=len(pool),
                         missed=len(pool-hit),lost_raw=len(base-hit),new_raw=len(hit-base),
                         gross=a['gross'+d].mean(),fund=a['funding'+d].mean(),
                         net=net.mean(),stress=a['stress'+d].mean())


def interval(v):
    return np.percentile(v,[2.5,97.5]) if len(v) else (np.nan,np.nan)


def compare(f,begin,end):
    n = (end-begin+WEEK-1)//WEEK
    idx = np.random.default_rng(2323).integers(n,size=(10000,n))
    weights = np.vstack([np.bincount(i,minlength=n) for i in idx])
    for side in [0,1,-1]:
        q = f if not side else f[f.side==side]
        a = np.zeros((n,9))
        for rule,start in [('response',0),('raw',2),('price',4)]:
            sub = q[q[rule]=='sent']
            ix = (sub.t.to_numpy()-1-begin)//WEEK
            np.add.at(a[:,start],ix,1)
            np.add.at(a[:,start+1],ix,sub.correct89)
            if rule=='response':
                np.add.at(a[:,6:],ix,np.c_[sub.complete,sub.net89.fillna(0),sub.joint89])
        reps = weights@a
        size,ok,raw,r,price,p,known,net,joint = a.sum(0)
        x,y = reps[:,:2].T
        lo,hi = interval(y[x>0]/x[x>0])
        acc = ok/size if size else np.nan
        ans = dict(side=side,sent=int(size),weeks=int(sum(a[:,0]>0)),accuracy=acc,low=lo,high=hi,
                   net=net/known if known else np.nan,joint=int(joint))
        for name,i in [('raw',2),('price',4)]:
            count,hits = a[:,i:i+2].sum(0)
            k,l = reps[:,i:i+2].T
            valid = (x>0)&(k>0)
            low,high = interval(y[valid]/x[valid]-l[valid]/k[valid])
            value = hits/count if count else np.nan
            ans.update({name:value,name+'_delta':acc-value,name+'_low':low,name+'_high':high,
                        name+'_draws':int(valid.sum())})
        ans['passed'] = bool(size>=40 and acc>=.7 and lo>.60 and ans['raw_low']>0 and
                             ans['price_low']>0 and ans['net']>0 and joint>0)
        yield ans


def match(f,pool):
    # Expected correct counts under uniform thinning, never used to select calls.
    cols = ['year','day','side']
    for scheme in ['quota','market','mechanism']:
        keys = cols+([] if scheme=='quota' else ['size45','wide15'])
        if scheme=='mechanism':
            groups = {'stall':pool[pool.stall],'other':pool[~pool.stall]}
        else:
            names = RULES if scheme=='quota' else ['response','raw']
            groups = {name:f[f[name]=='sent'] for name in names}
        agg = {name:g.groupby(keys).correct89.agg(['size','sum']) for name,g in groups.items()}
        counts = pd.concat([a['size'].rename(s) for s,a in agg.items()],axis=1).fillna(0)
        budget = counts.min(axis=1).astype(int)
        for side in (0,1,-1):
            n = budget if not side else budget[budget.index.get_level_values('side')==side]
            for name,a in agg.items():
                selected = a if not side else a[a.index.get_level_values('side')==side]
                right = ((a['sum']/a['size']).reindex(n.index,fill_value=0)*n).sum()
                total = int(selected['size'].sum())
                kept = int(n.sum())
                yield dict(scheme=scheme,side=side,rule=name,count=total,budget=kept,dropped=total-kept,
                           strata=int(sum(n>0)),expected=right,accuracy=right/kept if kept else np.nan)


def execute(out):
    verify('ACTIONS')
    old = read(PARENT/'wave/results/members.csv.gz')
    early = read(REV/'results/early_windows.csv.gz')
    mem = pd.concat([old,early],ignore_index=True)
    cal = read(REV/'results/calendar.csv')
    calls = read(HERE/'predictions/calls.csv.gz')
    pool = read(HERE/'predictions/pool.csv.gz')
    pieces,whole = [],[]
    for k,y in CASES:
        b,m,v,_ = rev.data(k,y)
        q = calls.query('venue==@k and year==@y').copy()
        p = pool.query('venue==@k and year==@y').copy()
        w = mem.query('venue==@k and year==@y')
        # Map our five selection flags to the union mask used by the frozen bookkeeping function.
        mask = q[RULES].eq('sent').any(axis=1)
        q = q.assign(expiry='none',joint='none',combined=np.where(mask,'sent','none'))
        f = book(k,y,b,m,v,q,w).drop(columns=['expiry','joint','combined'])
        assert len(f)==int(mask.sum())
        j = p.j.to_numpy()
        np.testing.assert_array_equal(p.t,b.t.values[j])
        clock = (j+1)*5
        p['complete'] = v[j]
        p['correct89'] = v[j]&(p.side*(m[clock+59,3].astype('int64')-m[clock+2,0])>0)
        np.testing.assert_array_equal(f.correct89,p.set_index('t').correct89.reindex(f.t))
        pieces.append(f)
        whole.append(p)
        print(k,y,len(f),'priced',int(f.complete.sum()),flush=True)
    f = pd.concat(pieces,ignore_index=True)
    pool = pd.concat(whole,ignore_index=True)
    result,pairs,controls = [],[],[]
    for meta,part,w,begin,end in sections(f,cal,mem):
        result.extend(dict(**meta,**r) for r in summary(part,w))
        if meta['period'] in PERIODS:
            segment = pool[(pool.venue==meta['venue'])&(pool.t>begin)&(pool.t<=end)]
            pairs.extend(dict(**meta,**r) for r in compare(part,begin,end))
            controls.extend(dict(**meta,**r) for r in match(part,segment))
    out.mkdir(parents=True,exist_ok=False)
    f.to_csv(out/'ledger.csv.gz',index=False,compression=GZIP)
    pool[['venue','t','complete','correct89']].to_csv(out/'pool_grade.csv.gz',index=False,compression=GZIP)
    for name,items in [('summary',result),('paired',pairs),('matched',controls)]:
        pd.DataFrame(items).to_csv(out/(name+'.csv'),index=False)


if __name__=='__main__':
    execute(Path(sys.argv[1]))

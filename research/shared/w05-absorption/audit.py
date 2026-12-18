"""Independent W05 arithmetic checks plus future perturbation and exact ledger attribution."""
import argparse
from pathlib import Path
from collections import Counter
from importlib.util import spec_from_file_location,module_from_spec

from market import np,pd,D,N,W03,check,market,read_csv,phases
from absorption import design,LEVELS
from predict import fold,METHODS,CLOCKS
from numpy.testing import assert_allclose as close,assert_array_equal as equal

spec = spec_from_file_location('prior_audit',W03/'audit.py')
previous = module_from_spec(spec)
spec.loader.exec_module(previous)
ind = previous.ind


def raw_labels(b,events):
    targets = np.zeros((len(b),2),int)
    for s,first,window,*_,ok in events.values():
        targets[window,0] = 1
        targets[ok[ok+2<=first],1] = 1
    return targets


def verify_pressure(b,tape,valid,g):
    cm,v,buy = tape
    rows = b[:,4]
    r = 1e4*(np.log(cm)-np.log(np.column_stack([np.roll(rows,1),cm[:,:4]])))
    r[0,0] = np.nan
    net = buy-(v-buy)
    x = np.sign(net)*np.abs(net)**.5
    # Recover the full trailing-day sums from prefix differences of minute observations.
    i = g.i.values
    def sums(z):
        accum = np.r_[0,np.cumsum(np.nansum(z,axis=1))]
        return accum[i-11]-accum[i-11-D]
    slope = np.maximum(0,sums(x*r)/sums(x*x))
    sigma = np.sqrt(sums(r*r)/sums(np.isfinite(r)))
    close(g.slope,slope,atol=1e-8)
    close(g.minute_sigma,sigma,atol=1e-8)
    window = i[:,None]-np.arange(2,-1,-1)
    delta = net[window].reshape(-1,15)
    pulse = np.sign(delta)
    impact = slope[:,None]*np.sqrt(abs(delta))
    gap = np.maximum(0,impact-pulse*r[window].reshape(-1,15))
    signed = pulse*gap/np.maximum(.1,sigma[:,None])
    close(g.stall,signed.mean(1),atol=1e-8)
    close(g.strength,abs(signed).mean(1),atol=1e-8)
    close(g.cvd,delta.sum(1)/v[window].sum((1,2)),atol=1e-10)
    daily = np.diff(np.log(rows))*1e4
    def variance(length):
        prefix = np.r_[0,np.cumsum(daily**2)]
        return (prefix[i]-prefix[i-length])/length
    close(g.scale,np.maximum(1,(5.5*(variance(12)+variance(D)))**.5),atol=1e-8)
    assert valid[i].all()


def ridge_check(X,g,b,meta,valid,folds,cal,y):
    for f in folds.itertuples():
        d = f.seg
        pos = np.flatnonzero(valid)
        tr = pos[(pos>=(d-60)*D)&(pos+12<(d-30)*D)]
        test = g[g.seg==d]
        c = cal[cal.seg==d]
        equal(c.i,pos[(pos>=(d-30)*D)&(pos+12<d*D)])
        assert len(tr)==f.train and len(c)==f.cal and len(test)==f.test
        assert tr[-1]+12==f.last_label<f.first_cal==c.i.min()
        assert c.i.max()+12==f.cal_last_label<d*D<=test.i.min()==f.first_test
        equal([f.train_event,f.train_early],y[tr].sum(0))
        cash = (b[tr+12,4]-b[tr+2,1])*1e4/b[tr+2,1]
        ratio = cash/meta.scale.values[tr]
        Y = np.clip(np.column_stack([ratio,-ratio]),0,5)
        for level in LEVELS:
            A = X[level][tr]
            shift,std = A.mean(0),A.std(0)
            std[std<1e-12] = 1
            norm = lambda z:np.clip((z-shift)/std,-5,5)
            train = norm(A)
            intercept = train.mean(0)
            centered = train-intercept
            coef = np.linalg.solve(centered.T@centered+np.eye(A.shape[1])*.1*len(A),
                                   centered.T@(Y-Y.mean(0)))
            values = (norm(X[level][test.i])-intercept)@coef+Y.mean(0)
            pred = np.maximum(values,0)*test.scale.values[:,None]
            close(test[[level+'Up',level+'Down']],pred,atol=1e-7)
            pred_ratio = 1+(pred[:,0]-pred[:,1])/1e4
            for s,col in ((1,'Long'),(-1,'Short')):
                net = s*1e4*(pred_ratio-1)-7*(1+pred_ratio)-s*.001*(1-pred_ratio)
                close(test[level+col],net,atol=1e-7)
            if level in CLOCKS:
                cut = np.percentile(c[level+'Early'],98)
                close(test[level+'Cut'],cut,rtol=1e-12)
                close(getattr(f,level+'Cut'),cut,rtol=1e-12)


def perturb(k,b,tape,X,meta,valid,g):
    d,mid = 335,350*D+10
    after = b.copy()
    mult = 1+.03*np.cos(np.arange(len(b)-mid-1))
    after[mid+1:,1:5] *= mult[:,None]
    cm,v,buy = [x.copy() for x in tape]
    cm[mid+1:] *= mult[:,None]
    buy[mid+1:] = v[mid+1:]-buy[mid+1:]
    v[mid+1:] *= 2
    buy[mid+1:] *= 2
    after[mid+1:,5] *= 2
    other,details,_ = design(after,(cm,v,buy))
    for name in LEVELS:
        equal(X[name][:mid+1],other[name][:mid+1])
    equal(details.valid,meta.valid)
    target = g[g.seg==d]
    result,_,_ = fold(after,other,details,valid,d,target.i.values)
    cols = [v for v in result.columns if v not in ('high','trending')]
    close(result.loc[result.i<=mid,cols].to_numpy(float),
          target.loc[target.i<=mid,cols].to_numpy(float),atol=1e-9,rtol=1e-10)
    assert abs(result.ImpactEarly.values-target.ImpactEarly.values).max()>.01
    print(k,'future prices and flow perturbed, earlier features and scores unchanged',flush=True)


def actions(g):
    side = g.Neutral.values
    def fixed(q):
        return np.where(side,np.where(q,q,side),0)
    for m,col in (('Reverse','hour'),('FadeFlow','cvd'),('FadeStall','stall')):
        equal(g[m],fixed(-np.sign(g[col].values)))
    active = {}
    for level in LEVELS:
        long,short = g[level+'Long'].values,g[level+'Short'].values
        s = np.sign(long-short)
        equal(g[level],fixed(s))
        if level=='Lag':
            continue
        positive = (long>0)|(short>0)
        equal(g[level+'Gate'],fixed(s)*positive)
        over = g[level+'Early'].values>=g[level+'Cut'].values
        for name in ['Time'+level]+(['TimeNet'] if level=='Impact' else []):
            raw = s*over*(positive if name=='TimeNet' else True)
            active[name] = set(g.i[raw!=0])
            out = []
            next_ok = 0
            for i,sign in zip(g.i,raw):
                value = sign if i>=next_ok else 0
                if value:
                    next_ok = i+7
                out.append(value)
            equal(g[name],out)
    equal(g.Wait,0)
    return active


def payoff(b,g,records,alerts):
    # Treat the fixed clock and the hypothetical full grid separately, including ties.
    for row in records.itertuples():
        q = g[g.seg==row.seg] if row.seg else g
        if row.sample=='fixed':
            q = q[q.Neutral!=0]
        expected = q[[row.model+'Long',row.model+'Short']].to_numpy()
        side = np.sign(expected[:,0]-expected[:,1])
        tie = side==0
        if row.sample=='fixed':
            side = q[row.model].values
            which = alerts[alerts.method==row.model]
            if row.seg:
                which = which[which.seg==row.seg]
            equal(q.i,which.i)
            close([row.actual_net,row.delayed],[which.net_bp.mean(),which.delayed.mean()],atol=1e-8)
        live = side!=0
        assert row.n==len(q) and row.ties==sum(tie) and row.active==sum(live)
        i = q.i.values[live]
        actual = ind.after_cost(b,i,side[live])
        close([row.actual_net,row.expected_net],[actual.sum()/len(q),expected[live].max(1).sum()/len(q)],atol=1e-8)
        if live.any():
            close(row.delayed,(side[live]*(b[i+12,4]-b[i+2,1])>0).mean())


def diagnostic(k,phase,m,raw,a,e,g,active):
    counts = Counter()
    emitted = dict(zip(a.i,a.s))
    valid = set(g.i)
    for row in e.itertuples():
        d,first,*_,ok = raw[row.e]
        slots = set(ok[ok+2<=first])
        usable = slots&valid
        issued = usable&emitted.keys()
        r = ('early' if row.early else 'no_window' if not slots else 'missing' if not usable else
             'absent' if not issued else 'opposite' if not any(emitted[j]==d for j in issued) else 'used')
        assert r==row.reason
        if m in active and r=='absent':
            r = 'cooldown' if usable&active[m] else 'below_or_wait'
        counts[r] += 1
    fp = ind.why_false(raw,a)
    assert sum(counts.values())==len(e) and sum(fp.values())==sum(~a.hit)
    tag = dict(venue=k,phase=phase,method=m)
    misses = dict(**tag,events=len(e),**{r:counts[r] for r in
        ('early','no_window','missing','absent','opposite','used','cooldown','below_or_wait')})
    false = dict(**tag,n=len(a),false=sum(fp.values()),**{r:fp[r] for r in
        ('no_event','late','room','delay','opposite','used')})
    return misses,false


def primary(z,k):
    alerts = z['alerts']
    def net(phase,name):
        rows = alerts[(alerts.venue==k)&(alerts.phase==phase)&(alerts.method==name)]
        return rows.set_index('i').net_bp
    delta = net('main','Impact')-net('main','Flow')
    pair = z['paired'][z['paired'].venue==k]
    equal(pair.i,delta.index)
    close(pair['diff'],delta)
    stat = z['tests'][z['tests'].venue==k].iloc[0]
    assert len(delta)==stat.n and stat.changed==pair.changed.sum() and stat.improved==sum(delta>0)
    rng = np.random.default_rng(190506)
    start = rng.integers(90,size=(10000,13))
    weights = np.zeros((10000,90),int)
    for t in range(90):
        np.add.at(weights,(np.arange(10000),(start[:,t//7]+t%7)%90),1)
    days = delta.index//D-275
    num = weights@np.bincount(days,weights=delta,minlength=90)
    den = weights@np.bincount(days,minlength=90)
    ci = np.percentile(num[den>0]/den[den>0],[1.25,98.75])
    early = (net('earlier','Impact')-net('earlier','Flow')).mean()
    close([delta.mean(),*ci,early],[stat.delta,stat.lo,stat.hi,stat.earlier])
    assert stat.valid==sum(den>0) and stat.gain==(stat.valid>=9900 and stat.lo>0 and early>0)
    assert stat.positive==(net('main','Impact').mean()>max(0,net('main','Price').mean(),net('main','Neutral').mean()))
    assert stat.historical_pass==bool(stat.gain and stat.positive)


def main(folder,out):
    if out.exists():
        raise FileExistsError(out)
    check()
    z = {f.name.split('.')[0]:read_csv(f) for f in folder.glob('*.csv*')}
    prev = read_csv(W03/'results/decisions.csv.gz')
    fp,misses = [],[]
    assert len(z['stress'])==len(METHODS)*7*36 and len(z['summary'])==len(METHODS)*7*3
    for k in ('bn','okx'):
        b,tape,issues,_ = market(k)
        X,meta,_ = design(b,tape)
        all_events = dict(ind.events(b))
        y,due = raw_labels(b,all_events),previous.due(k)
        valid = meta.valid.values.copy()
        original = prev[(prev.venue==k)&(prev.i<len(b))]
        valid[original.i] &= original.ready.values
        for phase,(start,end,days) in phases(k).items():
            def take(name):
                data = z[name]
                return data[(data.phase==phase)&(data.venue==k)]
            whole = take('decisions')
            equal(whole.i,np.arange(start,end-12))
            equal(whole.ready,valid[whole.i])
            assert whole.loc[~whole.ready,METHODS].isna().all().all()
            g = whole[whole.ready].copy()
            if phase!='extra':
                equal(g.Neutral,original.set_index('i').loc[g.i,'Neutral'])
            verify_pressure(b,tape,valid,g)
            ridge_check(X,g,b,meta,valid,take('folds'),take('calibration'),y)
            active = actions(g)
            payoff(b,g,take("payoff"),take("alerts"))
            raw = {j:data for j,data in all_events.items() if start+12<=j<end}
            for m in METHODS:
                def by(name):
                    rows = take(name)
                    return rows[rows.method==m]
                a,e = by('alerts'),by('events')
                ind.reconcile(g,a,e,raw,m)
                ind.accounts(b,due,a,by('stress'))
                ind.totals(a,e,by('summary'),None)
                reasons,false = diagnostic(k,phase,m,raw,a,e,g,active)
                misses.append(reasons)
                fp.append(false)
            print(k,phase,len(g),'ready,',len(raw),'events',flush=True)
            if phase=='main':
                primary(z,k)
                perturb(k,b,tape,X,meta,valid,g)
    out.mkdir(parents=True)
    pd.DataFrame(misses).to_csv(out/'misses.csv',index=False)
    pd.DataFrame(fp).to_csv(out/'false.csv',index=False)
    print('PASS',*(f'{len(z[name])} {name}' for name in ('decisions','calibration','alerts','events','stress')))


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    parser.add_argument('--output',type=Path,required=True)
    opts = parser.parse_args()
    main(opts.folder,opts.output)

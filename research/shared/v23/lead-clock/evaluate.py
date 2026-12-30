"""LC01 replay. Read only the locked candidates and pre-existing market archives."""
from pathlib import Path
import sys
from fit import CUTS, M, BASE, dump, require, minutes, quotes, np, pd
from market import source, DAY
from settle import tag, payment_times

MODELS = 'ALVS'


def boundary(path, tape, delay):
    k = path['first']
    if k!=5:
        return 'confirmed' if k>5 else ('early' if k>=0 else 'none')
    j = (path['t']-CUTS[0])//M+path['lag']+5
    if delay[j]>=path['entry_ms']:
        return 'confirmed'
    if abs(int(tape[j,0])-path['entry'])*500>=path['entry']:
        return 'early'
    return 'uncertain'


def one(t, side, lag, tape, market, payments):
    r = tag(t,lag,side,tape,market,payments)
    timing = boundary(r,tape,market[1])
    ok = r['touch']==side==r['actual'] and r['fresh']
    r.update(side=side, timing=timing, strict=int(ok and timing=='confirmed'),
             possible=int(ok and timing in ('confirmed','uncertain')))
    return r


def coverage(z, waves, lag, sign):
    w = waves if sign==0 else waves[waves.side==sign]
    start = z.t.to_numpy()+lag*M
    touch = w.touch.to_numpy()
    j = start.searchsorted(touch-29*M)
    eligible = j<start.searchsorted(touch-5*M, side='right')
    k = j[eligible]
    good = z.side.to_numpy()[k]==w.side.to_numpy()[eligible]
    late = start[k]>w.anchor.to_numpy()[eligible]
    return dict(waves=len(w),caught=good.sum(),late=(good&late).sum(),
                wrong=(~good).sum(),silent=(~eligible).sum())


def stats(z):
    n = len(z)
    return dict(n=n,hits=z.hit.sum(),both=z.both.sum(),first_hits=z.first_hit.sum(),
                unique_touch=(z.touch!=0).sum(),strict=z.strict.sum(),possible=z.possible.sum(),
                joint=z.joint.sum(),joint_upper=z.upper.sum(),
                timeout=(z['first']==-1).sum(),unknown=(z['first']==-2).sum(),
                double=((z['first']>=0)&(z.touch==0)).sum(),fresh=z.fresh.sum(),
                early=z.timing.eq('early').sum(),uncertain=z.timing.eq('uncertain').sum(),
                priced=z.net14.count(),events=z.events.sum(),gross=z.gross.mean(),
                funding=z.funding.mean(),net14=z.net14.mean(),net30=z.net30.mean())


def paired(z):
    days = (CUTS[-1]-CUTS[4])//DAY
    t = (z.t.to_numpy()-CUTS[4])//DAY
    rng = np.random.default_rng(2303)
    first = rng.integers(days, size=(10000,(days+6)//7))
    def bootstrap(weights):
        n = np.bincount(t,weights=weights,minlength=days)
        v = np.r_[0,np.cumsum(np.r_[n,n[:6]])]
        i = first[:,-1]
        return ((v[first[:,:-1]+7]-v[first[:,:-1]]).sum(axis=1)
                +v[i+(days-1)%7+1]-v[i])
    rows = []
    for field in ['joint','hit2','hit5']:
        sample, point = {},{}
        for m in MODELS:
            den = bootstrap(z[m])
            require((den>0).all(), 'empty resample')
            sample[m] = bootstrap(z[m]*z[field])/den
            point[m] = z.loc[z[m]==1,field].mean()
        for m in MODELS:
            name = 'L' if m=='L' else 'L-'+m
            delta = sample['L'] if m=='L' else sample['L']-sample[m]
            lo,hi = np.quantile(delta,[.025,.975])
            rows.append(dict(field=field,model=name,lo=lo,hi=hi,
                        estimate=point['L'] if m=='L' else point['L']-point[m]))
    return rows


def decision_table(q, paths):
    z = q.copy()
    z['A'] = 1
    z['month'] = pd.to_datetime(z.t,unit='ms',utc=True).dt.strftime('%Y-%m')
    for lag in (2,5):
        one_lag = paths[paths.lag==lag].reset_index(drop=True)
        require(one_lag.t.equals(z.t), 'calendar mismatch')
        z['hit'+str(lag)] = (one_lag.actual==z.side).astype(int)
        for k in ['strict','possible']:
            z[k+str(lag)] = one_lag[k]
    z['joint'] = z.strict2*z.strict5
    z['upper'] = z.possible2*z.possible5
    z['both'] = z.hit2*z.hit5
    return z


def same_times(z,paths):
    rows = []
    for name,side in [('original',z.side),('d1',z.d1),('fade',z.fade),
                      ('long',1),('short',-1)]:
        pred = np.broadcast_to(np.asarray(side), (len(z),))
        selected = (z.L==1).to_numpy()
        good = {}
        for lag in [2,5]:
            r = paths.loc[paths.lag==lag].reset_index(drop=True)
            hit = (pred!=0)&(pred==r.actual)
            first = (pred!=0)&(pred==r.touch)
            good[lag] = first & hit & (r.fresh==1) & r.timing.eq('confirmed')
            scale = r.side*pred
            net = (r.gross-r.funding)*scale-14
            rows.append(dict(model=name,lag=lag,n=selected.sum(),
                             hits=hit[selected].sum(),first_hits=first[selected].sum(),
                             strict=good[lag][selected].sum(),silent=(pred[selected]==0).sum(),
                             net14=net[selected & (pred!=0)].mean()))
        for row in rows[-2:]:
            row['joint'] = (good[2]&good[5])[selected].sum()
    return rows

def breakdown(z,paths,waves):
    summary,month,recent,attrition = [],[],[],[]
    for lag in (2,5):
        a = z.merge(paths[paths.lag==lag],on=['t','side'],validate='one_to_one')
        a['hit'] = a.side==a.actual
        a['first_hit'] = a.side==a.touch
        # Exclusive failure reasons in chronological order.
        category = np.select([
            a.fresh==0, a['first']==-2, a['first']==-1, a.touch==0,
            ~a.first_hit, a.timing=='early', ~a.hit, a.timing=='uncertain'],
            ['before_or_gap','bad','no_touch','tie','opposite','too_soon','end_miss','boundary'],
            default='success')
        require(np.array_equal(category=='success',a.strict), 'exclusive attribution')
        a['reason'] = category
        for model in MODELS:
            u = a[a[model]==1]
            for sign in (0,1,-1):
                w = u if not sign else u[u.side==sign]
                base = dict(model=model,lag=lag,side=sign)
                summary.append(dict(**base, **stats(w), **coverage(u,waves,lag,sign)))
                recent.append(dict(**base, **stats(w[w.block>=10])))
            attrition.append(dict(model=model,lag=lag,**u.reason.value_counts().to_dict()))
            for key, g in a.groupby('month'):
                w = g[g[model]==1]
                # Randomly keep the same count by original side and UTC month.
                random = sum(h.joint.mean()*h[model].sum() for _,h in g.groupby('side'))
                month.append(dict(model=model,lag=lag,month=key,longs=(w.side==1).sum(),
                                  shorts=(w.side==-1).sum(),random_joint=random,**stats(w)))
    return dict(summary=summary,recent=recent,month=month,
                attrition=pd.DataFrame(attrition).fillna(0))


def ceilings(z):
    # Descriptive, unattainable selection with future knowledge. No oracle calls saved.
    return [dict(field=k,available=int(z[k].sum()),budget=480,
                 max_share=min(1.,z[k].sum()/480),
                 if_20_each_month=sum(min(20,n) for n in z.groupby('month')[k].sum())/480)
            for k in ['strict2','strict5','joint','upper','both']]


def run(folder,arc,out):
    p = minutes(folder,'perp')
    q = pd.read_csv(out/'calls.csv',float_precision='round_trip')
    require(q.t.is_monotonic_increasing and (q.t.diff().iloc[1:]>=60*M).all(),'spacing')
    w = pd.read_csv(source(arc,'premium/market/waves.csv.gz'))
    w = w[(w.touch>=CUTS[4])&(w.touch<CUTS[-1])]
    require(w.touch.is_unique and len(w)==10314,'event grid')
    market = quotes(arc,p)
    payments = payment_times(arc)
    paths = pd.DataFrame([one(r.t,r.side,lag,p[BASE:],market,payments)
                          for r in q.itertuples() for lag in (2,5)])
    z = decision_table(q,paths)
    items = breakdown(z,paths,w)
    items.update(paths=paths,paired=paired(z),fixed=same_times(z,paths),ceilings=ceilings(z))
    for name, data in items.items():
        dump(pd.DataFrame(data),out,name)


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))

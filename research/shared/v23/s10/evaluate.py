"""Score the frozen directions only. No filtering by realised volatility."""
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import sys

from model import HERE, IN, V23, MIN, STEP, H, archive, END, bar, save_csv, np, pd
from sklearn.metrics import roc_auc_score
sys.path.insert(0,str(V23/'d8'))
from pricing import prices, SLOT
from engine import amount

DAY = 86400000
COLS = ['era','venue','h','delay']
FULL = {'prior':['2024-09','2024-10','2024-11'],'90d':['2026-10','2026-11']}


def check_lock():
    for line in (HERE/'LOCK.sha256').read_text().splitlines():
        digest,rel = line.split()
        if sha256((HERE/rel).read_bytes()).hexdigest()!=digest:
            raise ValueError('lock mismatch '+rel)


@lru_cache(None)
def quote(v):
    return bar(v+'-1m'),pd.read_csv(IN/(v+'-funding.csv'),index_col='t')


def historical(v,t,h,d):
    minute,rate = quote(v)
    start = t+d*MIN
    stop = start+h*MIN
    a,b = minute.loc[start],minute.loc[stop]
    due = (start//SLOT+1)*SLOT
    assert (due[stop>=due]<=rate.index.max()).all()
    funding = (rate.rate*rate.mark).reindex(due).to_numpy()
    paid = np.where(stop>=due,funding*10000/a.close.to_numpy(),0.)
    reason = np.select([a.volume.eq(0),b.volume.eq(0)],['empty_entry','empty_exit'],default='')
    return pd.DataFrame(dict(entry=a.close.to_numpy(),exit_px=b.close.to_numpy(),
                             fund_bp=paid,reason=reason))


@lru_cache(None)
def tape(era,v):
    return bar(v+'-5m') if era=='prior' else archive(v,END).set_index('t')


def attach(z,era,v,h,d,old):
    t = z.t.to_numpy()
    if era=='90d':
        z = z.merge(old.query('venue==@v and h==@h'),on=['t','h'],validate='1:1')
    else:
        z = z.assign(venue=v)
    np.testing.assert_array_equal(t,z.t)
    x = tape(era,v)
    c = x.close.where(x.volume.gt(0))
    m = np.sign(c.diff(12)).reindex(t).fillna(0).to_numpy().astype(int)
    limit = (((x.high-x.low)/x.close).rolling(12).mean()*1e4).round(1).clip(15,45)
    r = (c/c.shift(12)-1)*1e4
    trend = ((r.abs()+1e-8>=limit*2)&(r*c.diff(3)>0)).loc[t].to_numpy()
    z = z.assign(follow=m,fade=-m,strong=trend.astype(int),delay=d)
    p = prices(v,t,h,d) if era=='90d' else historical(v,t,h,d)
    z = pd.concat([z.reset_index(drop=True),p],axis=1).drop(columns='period',errors='ignore')
    assert np.isfinite(z.loc[z.reason.eq(''),['entry','exit_px','fund_bp']]).all().all()
    z['actual'] = np.sign(z.exit_px-z.entry).where(z.reason.eq(''))
    z['month'] = pd.to_datetime(z.t-STEP,unit='ms',utc=True).dt.strftime('%Y-%m')
    for key in ['S','J','w'] if era=='90d' else ['S','J']:
        for k in (14,30):
            z[f'{key}_{k}'] = np.where(z[key].ne(0)&z.actual.notna(),net(z,z[key].to_numpy(),k),np.nan)
    return z


def net(z,side,k):
    a,b = z.entry.to_numpy(),z.exit_px.to_numpy()
    fee,slip = (5,2) if k==14 else (10,5)
    return amount(a,b,side,fee,slip)-side*z.fund_bp.to_numpy()


def disjoint(t,issued,h):
    out = np.zeros(len(t),bool)
    free = 0
    for i in np.flatnonzero(issued):
        if t[i]>=free:
            out[i] = True
            free = t[i]+h*MIN
    return out


def average(a):
    return np.mean(a) if len(a) else np.nan


def pc(a):
    return 100*average(a)


@lru_cache(None)
def picks(n):
    starts = np.random.default_rng(2310).integers(0,n,(5000,(n+6)//7,1))
    return ((starts+np.arange(7))%n).reshape(len(starts),-1)[:,:n]


def bounds(t,take,y):
    d = (t-STEP)//DAY
    d = d-d.min()
    den = np.bincount(d,weights=take)
    totals = den[picks(len(den))].sum(axis=1)
    hits = np.bincount(d,weights=np.where(take,y,0.))[picks(len(den))].sum(axis=1)
    return np.quantile(100*hits[totals>0]/totals[totals>0],[.025,.975])


def table(z,group):
    t,y = z.t.to_numpy(),z.actual.to_numpy()
    h = group['h']
    side = {k:z[k].to_numpy() for k in ['S','P','follow','fade','J']}
    if group['era']=='90d':
        side.update({k:z[k].to_numpy() for k in ['w','g2','d1','d6','l1']})
    rows,monthly,comparison = [],[],[]
    for k,s in side.items():
        use = s!=0
        take = use & np.isfinite(y)
        hit = y*s>0
        clean = disjoint(t,use,h) & take
        pnl,stress = net(z,s,14),net(z,s,30)
        lo,hi = bounds(t,take,hit)
        active = np.isin(z.month,FULL[group['era']])
        rows.append(dict(**group,model=k,slots=len(t),issued=use.sum(),priced=take.sum(),
            missing=(use&~take).sum(),cover=pc(use),complete_month_mean=use[active].sum()/len(FULL[group['era']]),
            hits=hit.sum(),accuracy=pc(hit[take]),low=lo,high=hi,net14=average(pnl[take]),
            net30=average(stress[take]),spaced_n=clean.sum(),spaced_hit=pc(hit[clean]),
            spaced_net14=average(pnl[clean]),flat=(take&(y==0)).sum(),
            longs=(take&(s==1)).sum(),long_hit=pc(hit[take&(s==1)]),short_hit=pc(hit[take&(s==-1)]),
            recall_up=pc(hit[take&(y>0)]),recall_down=pc(hit[take&(y<0)]),
            all_up=pc(hit[y>0]),all_down=pc(hit[y<0])))
        for month in z.month.unique():
            select = z.month.to_numpy()==month
            q = select&take
            monthly.append(dict(**group,model=k,month=month,full=month in FULL[group['era']],
                slots=select.sum(),issued=use[select].sum(),priced=q.sum(),accuracy=pc(hit[q]),
                net14=average(pnl[q]),net30=average(stress[q])))
        for name in ('S','J'):
            if name==k or k=='J':
                continue
            candidate = side[name]
            both = use & (candidate!=0)
            pair = both & np.isfinite(y)
            newhit = candidate*y>0
            delta = newhit.astype(int)-hit.astype(int)
            a,b = bounds(t,pair,delta)
            spaced = disjoint(t,both,h) & pair
            comparison.append(dict(**group,new=name,base=k,both=both.sum(),paired=pair.sum(),
                dropped=(use&~both).sum(),extra=((candidate!=0)&~use).sum(),
                fixed=(pair&(delta==1)).sum(),broken=(pair&(delta==-1)).sum(),
                delta=delta[pair].sum(),gain=pc(delta[pair]),low=a,high=b,old=pc(hit[pair]),
                accuracy=pc(newhit[pair]),net14=average(net(z,candidate,14)[pair]),
                base14=average(pnl[pair]),net30=average(net(z,candidate,30)[pair]),
                base30=average(stress[pair]),spaced_n=spaced.sum(),spaced_delta=delta[spaced].sum(),
                spaced_hit=pc(newhit[spaced]),spaced_base=pc(hit[spaced]),
                spaced_net14=average(net(z,candidate,14)[spaced])))
    return rows,monthly,comparison


def calibration(z,group,cuts):
    movement = ((z.exit_px/z.entry-1).abs()*10000>14).to_numpy()
    valid = z.actual.notna().to_numpy() & z.S.ne(0).to_numpy()
    hit = (z.actual*z.S>0).to_numpy()
    p,q = z.p_hit.to_numpy(),z.p_space.to_numpy()
    masks = {'all':valid,'J':z.J.ne(0),'50-55':p<.55,'55-60':(p>=.55)&(p<.6),
             '60+':p>=.6,'space_high':q>=cuts[str(group['h'])]['space']['cut'],
             'space_low':q<cuts[str(group['h'])]['space']['cut']}
    rows=[]
    for name,mask in masks.items():
        take = valid & np.asarray(mask)
        rows.append(dict(**group,bin=name,n=take.sum(),predicted=pc(p[take]),observed=pc(hit[take]),
                         brier=average((p[take]-hit[take])**2),expected_space=pc(q[take]),
                         moved=pc(movement[take]),net14=average(z.S_14.to_numpy()[take]),
                         space_auc=roc_auc_score(movement[take],q[take]) if name=='all' else np.nan))
    return rows


def diagnostic(z,group):
    out=[]
    for key,mask in [('all',z.w.ne(0)),('strong',z.strong.eq(1))]:
        take = z.w.ne(0)&z.actual.notna()&mask&z.follow.ne(0)
        for which,sel in [('all',take),('continue',take&z.actual.eq(z.follow)),
                          ('reverse',take&z.actual.eq(z.fade))]:
            x = z[sel]
            out.append(dict(**group,regime=key,realized=which,n=len(x),
                w_follows=x.w.eq(x.follow).sum(),s_follows=x.S.eq(x.follow).sum(),
                w_hits=x.w.eq(x.actual).sum(),s_hits=x.S.eq(x.actual).sum(),
                w_net=x.w_14.mean(),s_net=x.S_14.mean()))
    return out


def run(out):
    import json
    check_lock()
    cuts = json.loads((HERE/"locked/weights.json").read_text())
    out.mkdir(exist_ok=False)
    z = pd.read_csv(HERE/'locked/calls.csv.gz')
    old = pd.read_csv(HERE/'locked/old.csv.gz')
    assert not z.duplicated(['era','h','t']).any()
    results = {key:[] for key in ['summary','monthly','paired','calibration','trend']}
    for era in ('prior','90d'):
        for v in ('bn','okx'):
            for h in H:
                parts=[]
                for d in (2,5):
                    group = dict(zip(COLS,[era,v,h,d]))
                    ledger = attach(z[(z.era==era)&(z.h==h)],era,v,h,d,old)
                    assert len(ledger)==(30515 if era=='prior' else 25896)
                    parts.append(ledger)
                    for k,rows in zip(['summary','monthly','paired'],table(ledger,group)):
                        results[k].extend(rows)
                    results['calibration'].extend(calibration(ledger,group,cuts))
                    if era=='90d':
                        results['trend'].extend(diagnostic(ledger,group))
                save_csv(pd.concat(parts),out/f'{era}-{v}-{h}.csv.gz')
    for k,rows in results.items():
        pd.DataFrame(rows).to_csv(out/f'{k}.csv',index=False,float_format='%.6f')


if __name__=='__main__':
    run(Path(sys.argv[1]))

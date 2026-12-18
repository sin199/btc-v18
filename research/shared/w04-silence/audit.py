"""Rebuild W04 event windows, policy streams, opportunity costs and missed-window causes."""
import argparse
from collections import Counter
from importlib.util import spec_from_file_location,module_from_spec
from pathlib import Path

from signals import (np,pd,W03,PERIODS,METHODS,D,bars,matrix,fold,reference,neutral,inputs_check)
from numpy.testing import assert_array_equal as equal,assert_allclose as close

spec = spec_from_file_location('w03_check',W03/'audit.py')
check = module_from_spec(spec)
spec.loader.exec_module(check)
ind = check.ind


def geometry(c):
    ret = np.zeros(len(c))
    ret[12:] = (c[12:]-c[:-12])/c[:-12]
    # Anchor a is i-10 ... i. Accumulate all seen exclusions from a through i.
    for s in (1,-1):
        n = np.zeros(len(c),int)
        for lag in range(11):
            a = np.arange(len(c)-lag)
            possible = np.ones(len(a),bool)
            for u in range(lag+1):
                possible &= (ret[a+u]*s<.01-1e-12)&(s*(c[a+u]-c[a])<c[a]*(.0025-1e-12))
            n[a+lag] += possible
        yield n


def target_arrays(raw,b):
    y = np.zeros((len(b),3),int)
    for e,(s,first,window,*_,eligible) in raw.items():
        y[window,0] = 1
        y[eligible[eligible+2<=first],1+int(s<0)] = 1
    return y


def silent(group):
    prev = group.i.where(group.Neutral!=0).ffill().fillna(-100)
    return group.i-prev>6


def streams(g,cal,folds,phase,k,b,bank,y,geo):
    def details(z):
        equal(z.silent,silent(z))
        for name,n in zip('LS',geo):
            equal(z['possible'+name],n[z.i])
            close(z['Split'+name],z.Event*z['Cond'+name]*(n[z.i]>0))
        equal(z.Reserve_side,z.choice)
        equal(z.Any_side,z.choice)
        close(z.Any_score,z.Event)
        close(z.Reserve_score,z.score)
        for m in ('Direct','Split'):
            equal(z[m+'_side'],np.sign(z[m+'L']-z[m+'S']))
            close(z[m+'_score'],np.maximum(z[m+'L'],z[m+'S']))
    # Extra has a full warm day excluded from scores. Regenerate only its probabilities.
    t = g
    if phase=='extra':
        data = neutral(k,reference(k,bank),phase)
        warm,_ = fold(b,matrix(b),365,data)
        warm = warm[~warm.cal&(warm.i<366*D)]
        t = pd.concat([warm,g],ignore_index=True)
        t.loc[:len(warm)-1,'silent'] = silent(warm).values
    details(t)
    for f in folds.itertuples():
        d = f.seg
        tr = np.arange((d-90)*D,(d-30)*D-12)
        c = cal[cal.seg==d]
        test = t if phase=='extra' else t[t.seg==d]
        equal([f.train,f.conditional,f.positiveL,f.positiveS],[len(tr),*y[tr].sum(0)])
        assert tr[-1]+12==f.last_label<f.first_cal==c.i.min()
        assert c.i.max()+12==f.cal_last_label<d*D<=f.first_test==test.i.min()
        details(c)
        assert sum(silent(c))==f.cal_silent
        for m in METHODS:
            threshold = np.percentile(c.loc[silent(c),m+'_score'],99.5)
            close(getattr(f,m+'_cut'),threshold,rtol=1e-12)
            close(test.loc[test.i>=PERIODS[phase][0]*D,m+'_cut'],threshold,rtol=1e-12)
            if phase=='extra':
                t[m+'_cut'] = threshold
    for m in METHODS:
        last = -100
        sent = {}
        for j,original,free,score,cut,side in t[['i','Neutral','silent',m+'_score',m+'_cut',m+'_side']].itertuples(index=False,name=None):
            s = original or (side if free and score>=cut else 0)
            if s and last+6<j:
                sent[j] = s
                last = j
        equal(g[m],[sent.get(j,0) for j in g.i])
        equal(g[m+'_add'],np.where(g.Neutral==0,g[m],0))


def future(k,b,g,phase,bank):
    d = 95 if phase=='earlier' else 335
    mid = (d+15)*D
    alt = b.copy()
    tail = alt[mid+1:]
    tail[:,1:5] *= (1+.02*np.cos(np.arange(len(tail))))[:,None]
    tail[:,5] *= 2
    x = matrix(b)
    z = matrix(alt)
    for before,after in zip(x,z):
        equal(before.iloc[:mid+1].to_numpy(float),after.iloc[:mid+1].to_numpy(float))
    ref = neutral(k,reference(k,bank),phase)
    pred,_ = fold(alt,z,d,ref)
    target = g[g.seg==d]
    pred = pred[~pred.cal]
    equal(target.i,pred.i)
    cols = ['Vol','VolTree','Event','CondL','CondS','SplitL','SplitS','DirectL','DirectS']
    close(target[target.i<=mid][cols],pred[pred.i<=mid][cols],rtol=1e-10,atol=1e-12)
    assert np.max(abs(target.Event.values-pred.Event.values))>.01


def primary(row,base,new,daily):
    columns = []
    for a,e in (base,new):
        for i in (a.i,e.e,e.loc[e.early,'e']):
            columns.append((i//D).value_counts().reindex(range(275,365),fill_value=0))
    x = np.array(columns).T
    equal(x,daily.iloc[:,:6])
    def delta(values):
        a,b,c,d,e,f = values.T
        return 2*f/(d+e)-2*c/(a+b)
    starts = np.random.default_rng(190404).integers(90,size=(10000,13))
    w = np.zeros((len(starts),90),int)
    for offset in range(90):
        np.add.at(w,(np.arange(len(starts)),(starts[:,offset//7]+offset%7)%90),1)
    diff = delta(w@x)
    assert np.isfinite(diff).sum()==row.valid==10000
    close([row.delta,row.lo,row.hi],[delta(x.sum(0)),*np.percentile(diff,[1.25,98.75])])
    assert row.significant==(row.lo>0)
    assert row.passed==bool(row.significant and row.more_early and row.coverage and row.false_rate)


def causes(k,phase,m,raw,g,ledgers,change,overlap):
    a,e = ledgers[m]
    orig,baseline = ledgers['Neutral']
    extra,added = ledgers[m+'_add']
    sig = dict(zip(g.i,g[m]))
    eligible = set(g.i[g.silent.astype(bool)])
    above = set(g.i[(g[m+'_score']>=g[m+'_cut'])&(g[m+'_side']!=0)])&eligible
    side = dict(zip(g.i,g[m+'_side']))
    rescue = []
    possible = []
    for item,before,after in zip(raw.items(),baseline.itertuples(),e.itertuples(),strict=True):
        j,(s,first,*_,ok) = item
        slot = set(ok[ok<=first-2])
        free = slot&eligible
        over = free&above
        correct = {v for v in over if side[v]==s}
        fired = {v for v in correct if sig[v]==s}
        possible.append(bool(free))
        if before.early:
            continue
        reason = ('recovered' if after.early else 'no_window' if not slot else 'missing' if not before.usable
                  else 'not_silent' if not free else 'below_or_tie' if not over else 'wrong_side' if not correct
                  else 'cooldown' if not fired else 'used')
        rescue.append(dict(venue=k,phase=phase,method=m,e=j,side=s,original_hit=before.hit,
                           windows=len(slot),silent=len(free),above=len(over),correct=len(correct),
                           issued=len(fired),reason=reason))
    equal(overlap.e,e.e)
    equal(overlap.silent_possible,possible)
    for pre,rows in [('base',baseline),('merged',e),('added',added)]:
        close(overlap[pre+'_i'],rows.i)
        equal(overlap[pre+'_hit'],rows.hit)
        equal(overlap[pre+'_early'],rows.early)
    assert len(rescue)==len(e)-baseline.early.sum()
    cnt = Counter(r['reason'] for r in rescue)
    assert cnt['recovered']==change.recovered+change.upgraded
    assert change.eligible_misses==sum(r['silent']>0 for r in rescue)
    assert change.suppressed==len(set(orig.i)-set(a.i))
    assert change.additions==len(extra) and change.supplemental_false==sum(~extra.hit)
    assert change.lost_early==sum(baseline.early.values&~e.early.values)
    assert change.net_early==e.early.sum()-baseline.early.sum()
    assert change.delta_false==sum(~a.hit)-sum(~orig.hit)
    return rescue


def break_check(b,due,g,rows,costs):
    _,o,h,l,c,_ = b.T
    j = g.i[g.i.isin(g.i-1)].values
    x = j[:,None]-np.arange(1,49)
    hi,lo = h[x].max(1),l[x].min(1)
    side = np.where(c[j]>hi,1,np.where(c[j]<lo,-1,0))
    side[(h[j]>hi)&(l[j]<lo)] = 0
    positions = []
    for p in np.flatnonzero(side):
        if not positions or j[p]>j[positions[-1]]+12:
            positions.append(p)
    boundary = np.where(side>0,hi,lo)[positions]
    j,s = j[positions],side[positions]
    held = (c[j+1]-boundary)*s>0
    for policy,part in rows.groupby('policy'):
        equal(part.j,j)
        equal(part.i,j+1)
        equal(s,part.side)
        equal(held,part.held)
        close(part.edge,boundary)
        pick = np.sign(part.cont.values-part.rev.values)*s
        action = dict(Follow=s,Reaction=s*np.where(held,1,-1),Choose=pick,
                      Wait=pick*(np.maximum(part.cont.values,part.rev.values)>.5))[policy]
        equal(part.action,action)
        equal(part.right,action*(c[j+12]-c[j+1])>0)
        equal(part.delayed,action*(c[j+12]-o[j+3])>0)
        def value(delay,fee,slip):
            ratio = c[j+12]/o[j+2+delay//5]
            gross = action*(ratio-1)*1e4
            charges = (fee+slip)*(ratio+1)+fee*slip*action*(1-ratio)/1e4
            return np.where(action,gross-charges,0.)
        net = value(5,5,2)
        close(net,part.net_bp,atol=1e-8)
        fund = np.array([sum(due.get(t,0.) for t in range(z+4,z+14)) for z in j])
        close(part.funded_bp,np.where(action,net-fund*1e4*action/o[j+3],0.),atol=1e-8)
        for r in costs[costs.policy==policy].itertuples():
            test = value(r.delay,r.fee,r.slip)
            close(r.per_case_bp,test.mean(),atol=1e-8)
            close(r.net_bp,test[action!=0].mean() if r.n else np.nan,atol=1e-8)
            assert r.n==sum(action!=0)


def main(folder,out):
    if out.exists():
        raise FileExistsError(out)
    inputs_check()
    def read(f):
        return pd.read_csv(f,float_precision='round_trip',low_memory=False)
    prev,bank,candidates = [read(W03/'results'/(n+'.csv.gz')) for n in ('decisions','paths','candidates')]
    z = {f.name.split('.')[0]:read(f) for f in folder.glob('*.csv*')}
    assert len(z['summary'])==162 and len(z['stress'])==1944 and len(z['break_costs'])==192
    misses,fp = [],[]
    for k in ('bn','okx'):
        b = bars(k)
        raw = dict(ind.events(b))
        y,geo,due = target_arrays(raw,b),list(geometry(b[:,4])),check.due(k)
        for phase,(start,end,days) in PERIODS.items():
            def take(x):
                if isinstance(x,str):
                    x = z[x]
                return x[(x.venue==k)&(x.phase==phase)]
            whole = take('predictions')
            equal(whole.i,np.arange(start*D,end*D-12))
            equal(whole[['i','ready','Neutral']].to_numpy(float),take(prev)[['i','ready','Neutral']].to_numpy(float))
            actions = ['Neutral',*METHODS,*[m+'_add' for m in METHODS]]
            assert whole.loc[~whole.ready,actions].isna().all().all()
            g = whole[whole.ready].copy()
            orig = take(candidates)
            orig = orig[~orig.cal&~orig.warm]
            orig_new = g[g.Neutral!=0]
            equal(orig_new.i,orig.i)
            close(orig_new.Event,orig.p_event,atol=1e-10)
            streams(g,take('calibration'),take('folds'),phase,k,b,bank,y,geo)
            actual = {e:t for e,t in raw.items() if start*D+12<=e<end*D}
            ledgers = {}
            for m in actions:
                def by(n):
                    x = take(n)
                    return x[x.method==m]
                a,e = by('alerts'),by('events')
                ledgers[m] = a,e
                ind.reconcile(g,a,e,actual,m)
                ind.accounts(b,due,a,by('stress'))
                ind.totals(a,e,by('summary'),None)
                reasons = ind.why_false(actual,a)
                assert sum(reasons.values())==sum(~a.hit)
                fp.append(dict(venue=k,phase=phase,method=m,n=len(a),false=sum(~a.hit),
                          **{v:reasons[v] for v in ['no_event','late','room','delay','opposite','used']}))
            for m in METHODS:
                misses.extend(causes(k,phase,m,actual,g,ledgers,by('changes').iloc[0],by('overlap')))
            if phase=='main':
                primary(z['tests'][z['tests'].venue==k].iloc[0],ledgers['Neutral'],ledgers['Split'],
                        z['daily'][z['daily'].venue==k])
            if phase!='extra':
                break_check(b,due,g,take('breaks'),take('break_costs'))
                future(k,b,g,phase,bank)
            print(k,phase,len(g),'ready,',len(actual),'events',flush=True)
    out.mkdir(parents=True)
    pd.DataFrame(misses).to_csv(out/'misses.csv',index=False)
    pd.DataFrame(fp).to_csv(out/'false.csv',index=False)
    print('PASS',*(f'{len(z[name])} {name}' for name in ('predictions','alerts','events','stress','breaks','break_costs')))


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    main(args.folder,args.output)

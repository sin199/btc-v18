"""Rebuild event windows, test time isolation and attribute misses. Does not refit thresholds."""
import argparse
from collections import Counter
import json
from pathlib import Path
from model import (A02, D, F, HERE, N, ROOT, START, T, features, fit_fold, inputs, labels)
import numpy as np
import pandas as pd
from numpy.testing import assert_allclose as close, assert_array_equal as equal

RANKED = ['Neutral','PriceWindow','Window','Mix']
SIDES = {'all':0,'long':1,'short':-1}


def events(b):
    # Independent arithmetic using raw differences in price rather than price ratios.
    c = b[:,4]
    bp = np.r_[np.zeros(12),1e4*(c[12:]-c[:-12])/c[:-12]]
    for t in np.flatnonzero(abs(bp)>=100-1e-8):
        d = int(np.sign(bp[t]))
        if np.max(d*bp[t-12:t])>=100-1e-8:
            continue
        price = c[t-12]
        first = t-12+np.flatnonzero(d*(c[t-12:t+1]-price)>=(.0025-1e-12)*price)[0]
        j = np.arange(t-12,t-1)
        before = j[j<first]
        room = before[d*(c[t]-c[before])>=(.0075-1e-12)*c[before]]
        entry = b[room+2,1]
        ok = room[d*(c[t]-entry)>=(.005-1e-12)*entry]
        yield t,(d,first,j,before,room,ok)


def check_fit(k,b,mask,grid,folds):
    data = features(b)
    valid = mask & np.isfinite(data[0].to_numpy()).all(1)
    ii = np.arange(len(b))
    ref = pd.read_csv(ROOT/'ref/scores.csv',float_precision='round_trip')
    ref = ref.loc[ref.k==k]
    raw = dict(events(b))
    for f in folds.itertuples():
        d = f.seg
        test = grid[grid.seg==d]
        split = (d-30)*D
        assert f.train_last_label<split<=f.cal_first<=f.cal_last_label<d*D<=f.test_first
        tr = ii[(ii>=(d-90)*D)&(ii+12<split)&valid]
        cal = ii[(ii>=split)&(ii+12<d*D)&valid]
        assert len(tr)==f.train and len(cal)==f.cal and len(test)==f.available
        pos,weights,count = labels(b,tr,split)
        lookup = set(tr)
        rebuilt = Counter()
        n = 0
        for t,(_,first,*_,ok) in raw.items():
            slots = [i for i in ok if i in lookup and i<=first-2]
            if slots:
                assert t<split
                n += 1
                for i in slots:
                    rebuilt[i] += 1/len(slots)
        equal(pos,[i in rebuilt for i in tr])
        assert count==n==f.events and pos.sum()==f.positive
        close(weights,[rebuilt.get(i,n/(len(tr)-len(rebuilt))) for i in tr])
        # Perturb only the second part of each test period. V18's archived inputs remain fixed.
        mid = int(test.i.iloc[len(test)//2])
        other = b[:N if d<365 else N+D].copy()
        tail = other[mid+1:]
        tail[:,1:5] *= np.exp(.02*np.cos(np.arange(len(tail))))[:,None]
        tail[:,6] = tail[:,5]-tail[:,6]
        alter = features(other)
        close(data[0].iloc[:mid+1],alter[0].iloc[:mid+1],rtol=0,atol=0)
        fit,_ = fit_fold(k,other,alter,valid[:len(other)],d,ref)
        equal(test.i,fit.i)
        cols = list(fit.columns)
        close(test.loc[test.i<=mid,cols].to_numpy(float),
              fit.loc[fit.i<=mid,cols].to_numpy(float),rtol=1e-9,atol=1e-11)
        assert np.max(abs(test.loc[test.i>mid,'Window_score'].values-
                          fit.loc[fit.i>mid,'Window_score'].values)) > .001
    # Recreate the path library independently of the export script and check its timestamp bounds.
    train = ii[(ii>=START)&(ii+12<335*D)&mask]
    ids = np.sort(np.random.default_rng(181865).choice(train,1024,replace=False))
    assert ids[-1]+12<335*D
    c = b[:,4]
    ret2 = np.diff(np.log(c))**2
    sigma = np.sqrt([.5*(ret2[j-12:j].mean()+ret2[j-D:j].mean()) for j in ids])
    bank = np.log(np.column_stack([c[ids[:,None]+np.arange(1,13)],b[ids+2,1]])/c[ids,None])/sigma[:,None]
    close(bank,json.loads((ROOT.parent/'web'/f'{k}.json').read_text())['bank'],atol=1e-9)
    print(k,'verified time bounds, weights, future perturbations and frozen path bank',flush=True)


def issuance(g):
    for method in RANKED:
        last = -100
        sent = []
        for i,choice,score,cut in g[['i','choice',method+'_score',method+'_cut']].to_numpy():
            issue = choice and i-last>6 and score>=cut
            sent.append(choice if issue else 0)
            if issue:
                last = i
        equal(sent,g[method])
    direction = np.sign(g.cont-g.rev)
    dual = g.anchor*direction*(g.Window!=0)
    equal(dual,g.Dual)
    equal(dual*(direction*g.edge>14),g.Value)
    close(g.Mix_score,g.Window_score*g.Neutral_score)


def funding(k):
    path = ROOT/'codex-b'
    db = pd.read_csv(path/f'data/{k}-funding.csv')
    for f in [path/'versions/last-funding.csv',HERE/'inputs/settlements.csv']:
        add = pd.read_csv(f)
        db = pd.concat([db,add.loc[add.venue==k]],ignore_index=True)
    mark = np.fromfile(ROOT/'okx.bin','<f8').reshape(N,-1)[:,-1]
    due = {}
    for r in db.itertuples():
        j = round((r.ts_ms-T)/F)
        if j>START:
            assert j not in due and j%96==0
            due[j] = r.rate*(r.mark if np.isfinite(r.mark) else mark[j-1])
    equal(sorted(due),np.arange(START+96,N+D+1,96))
    return due


def after_cost(b,i,s,delay=5,fee=5,slip=2):
    r = b[i+12,4]/b[i+1+delay//5,1]
    return s*(r-1)*1e4-slip*(1+r)-fee*(1+r+s*(1-r)*slip/1e4)


def accounts(b,due,a,stress):
    i,s = a.i.values,a.s.values
    equal(a.t,b[i,0]+F)
    close(a.entry,b[i+2,1])
    close(a.finish,b[i+12,4])
    equal(a.right,s*(b[i+12,4]-b[i,4])>0)
    equal(a.delayed,s*(b[i+12,4]-b[i+2,1])>0)
    close(a.gross_bp,after_cost(b,i,s,5,0,0),atol=1e-8)
    net = after_cost(b,i,s)
    close(a.net_bp,net,atol=1e-8)
    charge = np.array([sum(due.get(t,0.) for t in range(j+3,j+14)) for j in i])
    close(a.funded_bp,net-1e4*s*charge/b[i+2,1],atol=1e-8)
    for row in stress.itertuples():
        selected = a.s==SIDES[row.side] if row.side!='all' else np.ones(len(a),bool)
        test = after_cost(b,i[selected],s[selected],row.delay,row.fee,row.slip)
        assert len(test)==row.n
        close(row.net_bp,test.mean() if len(test) else np.nan,atol=1e-8)


def reconcile(g,a,e,raw,m):
    valid = set(g.i)
    signed = g.loc[g[m]!=0,['i',m]].to_numpy()
    equal(signed,a[['i','s']].to_numpy())
    sent = dict(signed)
    used = {}
    equal(list(raw),e.e)
    reasons = []
    for row in e.itertuples():
        d,first,_,_,_,ok = raw[row.e]
        early = [j for j in ok if j+2<=first]
        avail = [j for j in early if j in valid]
        assert (row.d,row.first,row.possible,row.usable)==(d,first,len(early),len(avail))
        match = next((j for j in ok if j not in used and sent.get(j)==d),None)
        assert row.hit==(match is not None) and row.early==(match in early)
        if row.hit:
            assert row.i==match and row.minutes_before==5*(first-match)
            used[match] = row.e
        else:
            assert np.isnan(row.i)
        if m in RANKED:
            why = ('early' if row.early else 'no_window' if not early else 'missing' if not avail else
                   'used' if any(sent.get(j)==d for j in avail) else
                   'opposite' if set(avail)&sent.keys() else 'absent')
            assert why==row.reason
            if why=='absent':
                active = g.loc[avail]
                above = active[active[m+'_score']>=active[m+'_cut']]
                why = ('below' if above.empty else 'tie' if (above.choice==0).all() else 'cooldown')
            reasons.append(why)
    equal(a.hit,[j in used for j in a.i])
    equal(a.early,[j in used and raw[used[j]][1]-j>=2 for j in a.i])
    close(a.event,[used.get(j,np.nan) for j in a.i])
    return reasons


def why_false(raw,a):
    # Furthest reached eligibility condition across all events matched against this reminder.
    reasons = Counter()
    for j,s in a.loc[~a.hit,['i','s']].values:
        reached = 0
        for d,_,*stages in raw.values():
            if not stages[0][0]<=j<=stages[0][-1]:
                continue
            reached = max(reached,sum(j in step for step in stages)+int(j in stages[-1] and s==d))
        reasons[['no_event','late','room','delay','opposite','used'][reached]] += 1
    return reasons

def ranking(grid,raw):
    """Post-hoc diagnosis, evaluating fixed scores with no threshold search."""
    from sklearn.metrics import average_precision_score
    available = set(grid.i)
    eligible = {j for _,first,*_,ok in raw.values() for j in ok if j+2<=first and j in available}
    for segment,rows in grid.groupby('seg'):
        good = rows.i.isin(eligible).to_numpy()
        for method in RANKED:
            score = rows[method+'_score'].values
            cut = rows[method+'_cut'].values
            over = score>=cut
            yield dict(seg=int(segment),method=method,n=len(rows),possible=good.sum(),
                       base_rate=good.mean(),ap=average_precision_score(good,score) if good.any() else np.nan,
                       cut=cut[0],maximum=score.max(),above=over.sum(),above_rate=over.mean(),
                       above_possible=(good&over).sum(),low_vol_possible=(good&~rows.high.astype(bool)).sum(),
                       high_vol_possible=(good&rows.high.astype(bool)).sum())


def totals(a,e,summary,previous):
    for r in summary.itertuples():
        side = SIDES[r.side]
        x = a[a.s==side] if side else a
        y = e[e.d==side] if side else e
        n,h,early,ne = len(x),int(y.hit.sum()),int(y.early.sum()),len(y)
        assert (n,h,early,ne,n-h)==(r.n,r.hits,r.early,r.events,r.unmatched)
        assert h==x.hit.sum() and early==x.early.sum()
        close([r.accuracy,r.delayed_accuracy,r.gross_bp,r.net_bp,r.funded_bp,r.false_rate,
               r.early_rate,r.recall,r.miss_rate],
              [x.right.mean(),x.delayed.mean(),x.gross_bp.mean(),x.net_bp.mean(),x.funded_bp.mean(),
               (~x.hit).mean(),y.early.mean(),y.hit.mean(),(~y.hit).mean()],atol=1e-8)
        if r.phase=='archive' and r.method in ('Price','Neutral','R15','A02'):
            ref = previous.loc[(r.venue,r.method,side)]
            close([n,h,early,ne,r.accuracy,r.delayed_accuracy,r.net_bp],
                  [ref.alerts,ref.hits,ref.early,ref.events,ref.accuracy,ref.delayed_accuracy,ref.mean_net_bp])


def paired(e,row):
    pairs = e[e.method.isin(['Neutral','Window'])].pivot(index='e',columns='method',values='early')
    diff = pairs.Window.astype(int)-pairs.Neutral.astype(int)
    daily = diff.groupby(diff.index//D).agg(['sum','size']).reindex(range(275,365),fill_value=0)
    starts = np.random.default_rng(190101).integers(90,size=(10000,13))
    w = np.zeros((len(starts),90),int)
    for offset in range(90):
        np.add.at(w,(np.arange(len(starts)),(starts[:,offset//7]+offset%7)%90),1)
    sample = w@daily.values
    good = sample[:,1]>0
    lo,hi = np.percentile(sample[good,0]/sample[good,1],[1.25,98.75])
    assert row.valid==good.sum() and row.timing==(lo>0 and row.valid>=9900)
    close([lo,hi,diff.mean()],[row.lo,row.hi,row.delta])


def verify(dest,output):
    def read(name):
        return pd.read_csv(dest/(name+('.csv.gz' if name in ('decisions','alerts','events') else '.csv')),
                           float_precision='round_trip')
    decisions,alerts,all_events,summary,stress,tests,folds = map(
        read,['decisions','alerts','events','summary','stress','tests','folds'])
    previous = pd.read_csv(A02/'results/summary.csv').set_index(['market','method','side'])
    assert len(summary)==90 and len(stress)==1080
    results,heads,rank = [],[],[]
    for k in ['bn','okx']:
        b,mask = inputs(k)
        due = funding(k)
        g = decisions[decisions.venue==k]
        equal(g.loc[~g.ready & (g.i>=N),'i'],np.arange(N+177,N+226) if k=='okx' else [])
        assert g.loc[~g.ready,RANKED+['Dual','Value']].isna().all().all()
        check_fit(k,b,mask,g[g.ready],folds[folds.venue==k])
        timeline = dict(events(b))
        for phase,start,end in [('archive',START,N),('extra',N,N+D)]:
            raw = {t:v for t,v in timeline.items() if start+12<=t<end}
            def select(x):
                return x[(x.venue==k)&(x.phase==phase)]
            grid = select(g)
            equal(grid.i,np.arange(start,end-12))
            grid = grid[grid.ready].set_index('i',drop=False)
            issuance(grid)
            rank.extend(dict(venue=k,phase=phase,**row) for row in ranking(grid,raw))
            universe = select(all_events)
            if phase=='archive':
                paired(universe,tests[tests.venue==k].iloc[0])
            for m,stat in select(summary).groupby('method'):
                a = select(alerts).query('method==@m')
                e = universe[universe.method==m]
                reasons = reconcile(grid,a,e,raw,m)
                accounts(b,due,a,select(stress).query('method==@m'))
                totals(a,e,stat,previous)
                if m in RANKED:
                    for category,counter in [('event',Counter(reasons)),('unmatched',why_false(raw,a))]:
                        for r,n in sorted(counter.items()):
                            results.append(dict(venue=k,phase=phase,method=m,category=category,reason=r,n=n))
            # Descriptive diagnostics of the two pre-specified heads at actual Window times only.
            issued = grid[(grid.Window!=0)&(grid.anchor!=0)]
            for name,sign in [('cont',1),('rev',-1)]:
                i = issued.i.to_numpy()
                s = sign*issued.anchor.to_numpy()
                p = issued[name].to_numpy()
                val = after_cost(b,i,s)
                won = val>0
                choose = issued.Dual.to_numpy()==s
                heads.append(dict(venue=k,phase=phase,head=name,n=len(i),chosen=choose.sum(),
                     score=p.mean() if len(p) else np.nan,positive=won.mean() if len(p) else np.nan,
                     brier=np.mean((p-won)**2) if len(p) else np.nan,
                     net_bp=val.mean() if len(p) else np.nan,
                     chosen_net_bp=val[choose].mean() if choose.any() else np.nan))
    output.mkdir(parents=True,exist_ok=False)
    for name,rows in [('reasons',results),('heads',heads),('ranking',rank)]:
        pd.DataFrame(rows).to_csv(output/(name+'.csv'),index=False,float_format='%.12g')
    print('PASS:',len(decisions),'decision rows,',len(alerts),'alerts,',len(all_events),
          'method-event rows,',len(stress),'stress rows, 24 archival comparisons and two paired intervals')


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('results',type=Path)
    parser.add_argument('--output',required=True,type=Path)
    args = parser.parse_args()
    verify(args.results,args.output)

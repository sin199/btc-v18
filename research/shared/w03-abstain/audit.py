"""Audit chronology, fixed-alert gates, event flags, costs, path samples and paired scores."""
import argparse
import json
import importlib.util
from pathlib import Path
from baseline import HERE,W01,ROOT,PERIODS,N,T,F,D,np,pd,bars
from forecast import METHODS,FILTERS,forecast,features
from verify import brute
from numpy.testing import assert_array_equal as equal,assert_allclose as close

spec = importlib.util.spec_from_file_location('w01audit',W01/'verify.py')
ind = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ind)
ind.RANKED = []  # No W01 ranking columns. Use its independent price and matching checks.


def verify_paths(k,b,r):
    c = b[:,4]
    r2 = np.diff(np.log(c))**2
    def sig(j):
        return np.sqrt(.5*(r2[j-12:j].mean()+r2[j-D:j].mean()))
    for d,chunk in r.groupby('seg'):
        if d==365:
            bank = np.array(json.loads((ROOT.parent/'web'/f'{k}.json').read_text())['bank'])
            idx = np.arange(335*D,367*D-12)
        else:
            tr = np.arange((d-90)*D,(d-30)*D-12)
            ids = np.sort(np.random.default_rng(181500+d).choice(tr,1024,replace=False))
            z = np.column_stack([c[ids[:,None]+np.arange(1,13)],b[ids+2,1]])
            bank = np.log(z/c[ids,None])/np.array([sig(j) for j in ids])[:,None]
            idx = np.arange((d-30)*D,min((d+30)*D,275*D-12))
        equal(chunk.i,idx[(idx<d*D-12)|(idx>=d*D)])
        for sub in [chunk[chunk.i<d*D],chunk[chunk.i>=d*D]]:
            picks = np.unique([sub.index[0],sub.index[-1],sub.up.idxmax(),sub.down.idxmax()])
            for row in sub.loc[picks].itertuples():
                j = row.i
                count = brute(np.log(c[j-23:j+1]/c[j]),sig(j),bank)
                equal([row.up,row.down],count[:2])


def labels(b,s,universe):
    for r in s.itertuples():
        assert r.event==any(t in universe for t in range(r.i+2,r.i+13))
        entry = b[r.i+2,1]
        path = 1e4*(b[r.i+2:r.i+13,4]-entry)/entry
        assert r.room==(max(abs(path))>=50-1e-8)
        for side,suffix in [(1,'L'),(-1,'S')]:
            walk = side*path
            get = lambda name:getattr(r,name+suffix)
            up = next((j for j,v in enumerate(walk) if v>=50-1e-8),None)
            down = next((j for j,v in enumerate(walk) if v<=-25+1e-8),None)
            assert get('race')==(up is not None and (down is None or up<down))
            assert get('risk')==(down is not None)
            result = ind.after_cost(b,r.i,side)
            assert get('win')==(result>0)
            close([get('net'),get('favorable'),get('adverse')],
                  [result,max(0,max(walk)),max(0,-min(walk))],atol=1e-8)


def due(k):
    data = [pd.read_csv(ROOT/f'codex-b/data/{k}-funding.csv')]
    for f in [ROOT/'codex-b/versions/last-funding.csv',W01/'inputs/settlements.csv',
              HERE/'inputs/settlements.csv']:
        add = pd.read_csv(f)
        data.append(add[add.venue==k])
    result = {j:np.nan for j in range(95*D+96,367*D+1,96)}
    mark = np.fromfile(ROOT/'okx.bin',dtype='<f8').reshape(N,9)[:,-1]
    for r in pd.concat(data).itertuples():
        t = round((r.ts_ms-T)/F)
        if t>95*D:
            assert t in result and np.isnan(result[t])
            result[t] = r.rate*(r.mark if np.isfinite(r.mark) else mark[t-1])
    return result


def gate_check(k,phase,ref,candidates,g,folds):
    last = -100
    start,end,days = PERIODS[phase]
    for d in days:
        group = ref[ref.seg==d].sort_values('i')
        t = group.i.values
        high = group[['up','down']].max(axis=1).values/2048
        cut = np.percentile(high[t<d*D],98)
        f = folds[folds.seg==d].iloc[0]
        close(f.neutral_cut,cut)
        assert f.last_label<f.cal_start<=f.cal_last_label<d*D<=f.first_action
        z = candidates[candidates.seg==d]
        inner = -100
        slots = {}
        for row in group.itertuples():
            if max(row.up,row.down)/2048<cut or row.up==row.down:
                continue
            fit = row.i<d*D
            if row.i-(inner if fit else last)>6:
                slots[row.i] = 1 if row.up>row.down else -1
                if fit:
                    inner = row.i
                else:
                    last = row.i
        equal(list(slots),z.i)
        equal(list(slots.values()),z.Neutral)
        equal(z.cal,z.i<d*D)
        equal(z.warm,(z.i>=d*D)&(z.i<start*D))
        assert sum(z.cal)==f.cal_alerts
        side = z.Neutral.values
        def at_side(m):
            return np.where(side==1,z[m+'L'],z[m+'S'])
        race = at_side('p_race')
        for m,v in zip(FILTERS,[z.score,z.p_vol,z.p_event,z.p_room,race,
                                     z.p_event*race*(1-at_side('p_risk'))]):
            bar = np.percentile(np.array(v)[z.cal],20)
            close(f[m+'_cut'],bar)
            close(z[m+'_score'],v)
            equal(z[m],np.where(v<bar,0,side))
        choice = np.sign(z.p_winL-z.p_winS)
        equal(z.Side,choice)
        equal(z.EventSide,choice*(z.Event!=0))
        equal(z.Value,z.EventSide*(np.where(choice>0,z.mu_netL,z.mu_netS)>0))
    z = candidates[~candidates.cal&~candidates.warm].set_index('i')
    equal(g[METHODS],z[METHODS].reindex(g.i,fill_value=0))
    if phase=='main':
        frozen = pd.read_csv(W01/'results/decisions.csv.gz')
        w = frozen[(frozen.venue==k)&(frozen.phase=='archive')&frozen.ready]
        equal(g[['i','Neutral']],w[['i','Neutral']])


def primary(z,row):
    observed = z.event.astype(float)
    diff = (z.p_vol-observed)**2-(z.p_event-observed)**2
    day = diff.groupby(z.i//D).agg(['sum','size']).reindex(range(275,365),fill_value=0)
    starts = np.random.default_rng(190303).integers(90,size=(10000,13))
    w = np.zeros((10000,90),int)
    for j in range(90):
        np.add.at(w,(np.arange(10000),(starts[:,j//7]+j%7)%90),1)
    top,bottom = (w@day.to_numpy()).T
    lo,hi = np.percentile(top[bottom>0]/bottom[bottom>0],[1.25,98.75])
    close([row.delta,row.lo,row.hi],[diff.mean(),lo,hi])
    assert row.valid==(bottom>0).sum() and row.improvement==(row.valid>=9900 and lo>0)

def future(k,b,records):
    # Repeat fits after shocking later prices and turnover. Baseline times are held fixed.
    x = features(b)
    for d in (95,335,365):
        mid = (d+(15 if d<365 else 1))*D+100
        z = records[(records.venue==k)&(records.seg==d)&(records.i<=mid)]
        assert len(z)>0
        changed = b.copy()
        tail = changed[mid+1:]
        tail[:,1:5] *= (1+.02*np.cos(np.arange(len(tail))))[:,None]
        tail[:,5] *= 2
        altered = features(changed)
        close(x.iloc[:mid+1].to_numpy(float),altered.iloc[:mid+1].to_numpy(float),atol=0,rtol=0)
        assert (altered.iloc[mid+1:].volume3!=x.iloc[mid+1:].volume3).any()
        prediction,_ = forecast(changed,altered,d,z.i.values)
        close(z[prediction.columns],prediction,rtol=1e-9,atol=1e-10)
    print(k,'future perturbations and replayed fits passed',flush=True)


def verify(folder):
    def read(name):
        return pd.read_csv(folder/name,float_precision='round_trip',low_memory=False)
    paths = read('paths.csv.gz')
    trace,candidates,scored,alerts,events = [read(n+'.csv.gz') for n in
                                            ('decisions','candidates','scored','alerts','events')]
    folds,tests,stress,summary,changes = [read(n+'.csv') for n in
                                      ('folds','tests','stress','summary','changes')]
    ref = pd.read_csv(ROOT/'ref/scores.csv',float_precision='round_trip')
    assert len(summary)==180 and len(stress)==2160 and len(folds)==20
    for k in ['bn','okx']:
        b = bars(k)
        timeline = dict(ind.events(b))
        earlier = paths[paths.k==k]
        verify_paths(k,b,earlier)
        old = ref.loc[ref.k==k,['seg','i','c0','c1']].rename(columns={'c0':'up','c1':'down'})
        refs = pd.concat([earlier,old],ignore_index=True)
        fee = due(k)
        for phase,(start,end,days) in PERIODS.items():
            def take(x):
                return x[(x.venue==k)&(x.phase==phase)]
            grid = take(trace)
            equal(grid.i,np.arange(start*D,end*D-12))
            assert grid.loc[~grid.ready,METHODS].isna().all().all()
            g = grid[grid.ready].set_index('i',drop=False)
            g.index.name = None
            s = take(scored)
            gate_check(k,phase,refs,take(candidates),g,take(folds))
            equal(s.i,g[g.Neutral!=0].i)
            labels(b,s,timeline)
            if phase=='main':
                primary(s,tests[tests.venue==k].iloc[0])
            actual = {e:t for e,t in timeline.items() if start*D+12<=e<end*D}
            for m in METHODS:
                def by(x):
                    x = take(x)
                    return x[x.method==m]
                a,e = by(alerts),by(events)
                ind.reconcile(g,a,e,actual,m)
                ind.accounts(b,fee,a,by(stress))
                equal(a.funding_known,a.funded_bp.notna())
                ind.totals(a,e,by(summary),None)
                if m=='Neutral':
                    equal(s.original_hit,a.hit)
                    equal(s.original_early,a.early)
                if m in [*FILTERS,'Neutral']:
                    import math
                    choice = dict(zip(s.i,s.Neutral))
                    total = math.comb(len(s),len(a))
                    probs = np.zeros(2)
                    for d,first,*_,ok in actual.values():
                        members = [i for i in ok if choice.get(i)==d]
                        for h,n in enumerate([len(members),sum(i<=first-2 for i in members)]):
                            probs[h] += 1-math.comb(len(s)-n,len(a))/total
                    row = by(changes).iloc[0]
                    close(probs,[row.expected_random_hits,row.expected_random_early])
            print(k,phase,len(g),'ready decisions,',len(s),'base alerts,',len(actual),'events',flush=True)
        future(k,b,candidates)
    print('PASS',len(trace),'decisions',len(alerts),'alert rows',len(events),'event rows',len(stress),'costs')


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    verify(parser.parse_args().folder)

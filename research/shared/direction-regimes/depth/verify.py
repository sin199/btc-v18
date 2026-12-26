"""Independent check of training labels, Newton fits, signed ranks, fixed clocks and costs."""
import gzip
import hashlib
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from check_inputs import series, M
from audit_inputs import DAY, TEST, END
from audit_models import decide, refit
from audit_results import probe

ROOT = Path(__file__).resolve().parents[1]
KEYS = ['B0','D','Y']
CONTROLS = ['B0','Y','G','fade','book','reverse']


def training(raw, p, locked, calls):
    saved = json.loads(gzip.decompress((locked/'weights.json.gz').read_bytes()))
    ledger = pd.read_csv(locked/'training.csv').set_index('start')
    points = sorted(map(int,saved))
    assert points[0]==TEST and len(points)==12
    records = {(k,j):[] for k in KEYS for j in (0,1)}
    err = []
    score = np.sign(raw.d_near.values[raw.t.values>=TEST])
    np.testing.assert_array_equal(calls.book,score)
    for b,stop in zip(points,points[1:]+[END]):
        assert int((pd.Timestamp(b,unit='ms')+pd.DateOffset(months=3)).value//10**6)==stop
        t = raw.t.values
        k = raw.i.values
        use = (t>=b-301*DAY)&(t+35*M<b-121*DAY)
        loc = k[use,None]+[2,5,32,35]
        endpoints = p[loc,1]
        valid = np.all(p[loc,5]>0,axis=1)
        use[use] = valid
        y0 = np.sign(endpoints[valid,2:]-endpoints[valid,:2]).sum(1)
        y = np.column_stack([y0==2,y0==-2])
        info = ledger.loc[b]
        data = np.column_stack([t[use],y]).astype('<i8')
        assert hashlib.sha256(data.tobytes()).hexdigest()==info.labels
        assert use.sum()==info.n and y[:,0].sum()==info.up and y[:,1].sum()==info.down
        assert t[use].max()+35*M==info['last'] and info['last']<info.cutoff
        predict = (t>=b-120*DAY)&(t<stop)
        timestamp = t[predict]
        state = raw.state.values[predict]
        for key in KEYS:
            cfg = saved[str(b)][key]
            x = raw.iloc[:,3:34].to_numpy()
            if key!='B0':
                x = np.column_stack([x,raw.iloc[:,34:42 if key=='D' else 50].values[:,-8:]])
            low,high = np.percentile(x[use],[.5,99.5],axis=0)
            x = np.minimum(np.maximum(x,low),high)
            mid = x[use].mean(0)
            sd = np.sqrt(np.mean(np.square(x[use]-mid),axis=0))
            sd[low==high]=1.
            np.testing.assert_allclose([low,high,mid,sd],cfg['scale'],atol=1e-11,rtol=1e-11)
            features = np.column_stack([np.ones(len(raw)),(x-mid)/sd,raw.state==2,raw.state==1])
            rows = np.asarray(cfg['coefficients'])
            calculated = []
            for i in [0,1]:
                weights,residual = refit(features[use],y[:,i],rows[i])
                err.append(np.max(abs(weights-rows[i])))
                calculated.append(weights)
            for mode,beta in enumerate((rows,np.asarray(calculated))):
                prob = 1/(1+np.exp(-np.einsum('ij,kj->ik',features[predict],beta)))
                margins = np.rint((prob[:,0]-prob[:,1])*10**8).astype(int)
                report = []
                for j in np.flatnonzero(timestamp>=b):
                    history = (timestamp>=timestamp[j]-120*DAY)&(timestamp<timestamp[j])
                    same = history&(state==state[j])&(margins*np.sign(margins[j])>0)
                    report.append([timestamp[j],margins[j],same.sum(),
                                   np.sum(same&(abs(margins)>=abs(margins[j])))])
                records[key,mode].extend(report)
    verification = {}
    for key in KEYS:
        match = np.array(records[key,0])
        challenger = np.array(records[key,1])
        np.testing.assert_array_equal(match,calls[['t',key,key+'_n',key+'_ge']])
        np.testing.assert_array_equal(decide(match,key),calls[key+'_act'])
        verification[key] = dict(sign_changes=int((np.sign(match[:,1])!=np.sign(challenger[:,1])).sum()),
                            action_changes=int(np.sum(decide(match,key)!=decide(challenger,key))))
    return dict(models=len(err),max_weight_error=float(max(err)),newton=verification)


def results(p,cache,frame,out):
    o,h,l,c = np.rint(100*p[:,1:5]).astype('int64').T
    active = p[:,5]>0
    marks = series(cache,'mark')[:,1]
    fees = series(cache,'fee')[:,1]
    totals = pd.read_csv(out/'summary.csv')
    comparisons = pd.read_csv(out/'matched.csv')
    intervals = pd.read_csv(out/'intervals.csv')
    coverage = pd.read_csv(out/'recall.csv')
    wave = pd.read_csv(ROOT/'observed/primary_waves.csv.gz')
    directions = {name:np.sign(frame[name].values) for name in KEYS+['G','book']}
    directions['reverse'] = -directions['book']
    directions['fade'] = -np.sign(c[frame.i.values-1]-c[frame.i.values-16])
    g = frame.G_act.values==1
    both = frame.available.values==1
    clocks = dict(G_fixed=both&g,G_full=g,G_missing=g&~both,eligible=both,
                  **{k+'_own':frame[k+'_act'].values==1 for k in KEYS})
    t = frame.t.values
    k = frame.i.values
    months = pd.to_datetime(t,unit='ms').strftime('%Y-%m').values
    matrix = np.stack([m==months for m in pd.period_range('2023-12','2026-11',freq='M').astype(str)])
    rng = np.random.default_rng(26122603)
    idx = np.vstack([np.arange(36),rng.choice(36,(10000,36))])
    for d in (1,2,5):
        start = k+d
        end = k+d+30
        valid = active[start]&active[end]
        gross = (o[end]-o[start])*1e4/o[start]
        charge = end//480
        paid = np.where(charge>start//480,marks[charge*480-1]*fees[charge]*1e6/o[start],0.)
        factor = (o[end]+o[start])/o[start]
        hits = {key:valid&(gross*s>0) for key,s in directions.items()}
        wait,sign = probe(h,l,start,o[start],30)
        pre = probe(h,l,k,c[k-1],d)[0]
        clean = np.logical_and.reduce([active[k+j] for j in range(d+31)])
        condition = (wait>=5)&(pre==-1)&clean
        for row in totals[totals.lag==d].itertuples():
            s = directions[row.key]
            use = clocks[row.clock].copy()
            if row.side!='all':
                use &= s==(1 if row.side=='long' else -1)
            assert row.n==use.sum() and row.correct==hits[row.key][use].sum()
            assert row.early==(condition&use&(sign==s)&hits[row.key]).sum()
            rated = use&valid&(s!=0)&np.isfinite(paid)
            assert row.net_n==rated.sum()
            for cost,price in ((7,row.net_bp),(15,row.stress_bp)):
                val = ((gross-paid)*s-factor*cost)[rated]
                if len(val):
                    np.testing.assert_allclose(val.mean(),price,atol=1e-8)
                else:
                    assert np.isnan(price)
        for row in comparisons[comparisons.lag==d].itertuples():
            use = clocks[row.clock].copy()
            if row.side!='all':
                use &= directions['D']==(1 if row.side=='long' else -1)
            a,b = hits['D'],hits[row.control]
            assert row.n==use.sum() and row.D==(a&use).sum() and row.base==(b&use).sum()
            assert row.rescued==(use&a&~b).sum() and row.lost==(use&~a&b).sum()
        def ratio(key,clock):
            ok = clocks[clock]
            return (matrix&(ok&hits[key])).sum(1)[idx].sum(1)/(matrix&ok).sum(1)[idx].sum(1)
        rv = {name:ratio(name,'G_fixed') for name in directions}
        high = np.max([rv[name] for name in CONTROLS],axis=0)
        checks = dict(D_minus_B0=rv['D']-rv['B0'],over_best=rv['D']-high,D_rate=rv['D'],
                      D_minus_G=rv['D']-rv['G'],D_minus_Y=rv['D']-rv['Y'],
                      D_own_gap=ratio('D','D_own')-ratio('B0','B0_own'),D_own_rate=ratio('D','D_own'))
        for line in intervals[intervals.lag==d].itertuples():
            v = checks[line.name]
            np.testing.assert_allclose([v[0],*np.percentile(v[1:],[1.25,98.75])],
                                       [line.estimate,line.low,line.high],atol=1e-9)
        for row in coverage[coverage.lag==d].itertuples():
            w = wave if row.side=='all' else wave[wave.side==(1 if row.side=='long' else -1)]
            mask = clocks[row.clock]
            times = t[mask]+d*M
            match = np.searchsorted(times,w.touch.values-30*M)
            loc = np.minimum(match,len(times)-1)
            present = (match<len(times))&(times[loc]<=w.touch.values-5*M)
            answer = directions[row.key][mask][loc]*w.side.values
            assert row.aligned==np.sum(present&(answer>0)) and row.opposite==np.sum(present&(answer<0))
            assert row.n==len(w) and row.unalerted==(~present).sum()
    return dict(intervals=len(intervals),coverage_rows=len(coverage),pairs=len(comparisons),summary=len(totals))


if __name__=='__main__':
    assert __debug__
    cache,derived,locked,out,log = map(Path,sys.argv[1:])
    raw = pd.read_csv(derived/'depth.csv.gz',float_precision='round_trip')
    calls = pd.read_csv(locked/'calls.csv.gz')
    p = series(cache,'perp')
    subset = calls[calls.available==1]
    np.testing.assert_array_equal(raw.loc[raw.t>=TEST,['t','i','state']],subset[['t','i','state']])
    base = pd.read_csv(ROOT/'locked/calls.csv.gz')
    labels = ['t','G','G_act']
    np.testing.assert_array_equal(base.loc[(base.common==1)&(base.t>=TEST),labels],calls[labels])
    rec = training(raw,p,locked,subset)
    rec.update(results(p,cache,calls,out))
    print(rec)
    with log.open('x') as f:
        print(json.dumps(rec,sort_keys=True,indent=2),file=f)

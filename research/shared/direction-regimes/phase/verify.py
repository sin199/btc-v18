"""Check phase alignment, label formation, scores, execution clocks and interval statistics."""
from pathlib import Path
from hashlib import sha256
import gzip
import json
import sys
import numpy as np
import pandas as pd
from check_inputs import series, M
from audit_inputs import ORIGIN, BEGIN, END, TEST, DAY, hours, block
from audit_models import produce, decide, refit
from audit_results import probe, PERIODS

ROOT = Path(__file__).resolve().parents[1]


def check_shift(raw, cache, perp, locked):
    spot = series(cache,'spot')
    coin = series(cache,'coin')
    t = np.arange(BEGIN-661*DAY+15*M,END-36*M,30*M)
    k = (t-ORIGIN)//M
    h,l,c = np.rint(perp[:,2:5]*100).astype('int64').T
    quartile = hours(h[15:],l[15:],perp[15:,5]>0,k-15)
    ok = lambda s:block(s[:,5]>0,k-2,61).all(1)
    status = np.where(ok(spot),np.where(ok(coin),'ready','coin'),
                       np.where(ok(coin),'spot','both')).astype(object)
    status[block(h,k,10).max(1)*1000>1002*block(l,k,10).min(1)] = 'active'
    status[~np.isfinite(quartile)] = 'history'
    status[~block(perp[:,5]>0,k,241).all(1)] = 'perp'
    cal = pd.read_csv(locked/'shifted_grid.csv.gz')
    np.testing.assert_array_equal(cal.t,t)
    np.testing.assert_array_equal(cal.status,status)
    valid = status=='ready'
    np.testing.assert_array_equal(raw.t,t[valid])
    k = k[valid]
    np.testing.assert_array_equal(k,raw.i)
    x = {}
    a = block(c,k,241)
    for w in (1,5,15,60,240):
        x['r'+str(w)] = (a[:,-1]-a[:,-1-w])*10000/a[:,-1-w]
    path = np.diff(a[:,::15])
    er = path.sum(axis=1)/np.maximum(1,np.abs(path).sum(axis=1))
    x['efficiency'] = er
    state = (np.abs(er)>=0.40).astype(int)
    for w in (10,60,240):
        hi = block(h,k,w).max(1)
        lo = block(l,k,w).min(1)
        x[f'span{w}'] = 1e4*(hi-lo)/lo
        x[f'loc{w}'] = np.where(hi==lo,.5,(a[:,-1]-lo)/np.maximum(1,hi-lo))
        if w==60:
            state[hi/lo<=quartile[valid]]=2
    np.testing.assert_array_equal(state,raw.state)
    x['vs_quartile'] = x['span60']-(quartile[valid]-1)*1e4
    for tag,orig,e in [('u',perp,k),('s',spot,k-2),('b',coin,k-2)]:
        vol = block(orig[:,5],e,60)
        net = block(orig[:,7],e,60)*2-vol
        for w in (5,15,60):
            x[f'{tag}net{w}'] = net[:,-w:].sum(1)/vol[:,-w:].sum(1)
        x[tag+'vol'] = vol[:,-5:].mean(1)/vol.mean(1)
        if tag!='u':
            z = block(orig[:,4],e,61)
            p = block(perp[:,4],e,61)
            for w in (5,30):
                change = lambda arr:(arr[:,-1]-arr[:,-1-w])/arr[:,-1-w]
                x[f'{tag}lag{w}']=(change(z)-change(p))*1e4
            gap = z[:,1:]/p[:,1:]-1
            x[tag+'displacement'] = (gap[:,-1]-gap.mean(1))*1e4
    assert set(raw.columns[3:])==set(x)
    error = max(np.max(abs(raw[col].values-x[col])) for col in x)
    assert error < 1e-9
    return {'slots':len(t),'features':len(k),'max_difference':float(error)}


def replay(index, bars, ok, delays):
    o,h,l,c = bars
    result = {}
    for d in delays:
        begin, end = index+d,index+d+30
        valid = ok[begin]&ok[end]
        side = np.sign(o[end]-o[begin])*valid
        active = np.logical_and.reduce([ok[index+j] for j in range(d+31)])
        m, hit = probe(h,l,begin,o[begin],30)
        pre = probe(h,l,index,c[index-1],d)[0]
        correct = (m>=5)&(hit==side)&(pre<0)&active
        startup = side*correct
        result[d] = dict(side=side,first=startup,continuous=active,before=pre,
                         minute=m,hit=hit,entry=o[begin],end=o[end],valid=valid)
    return result


def refits(weights, old, original, notes, bars, ok):
    gaps = []
    heads = {}
    for time,cfg in weights.items():
        b = int(time)
        f = original[(original.t>=b-661*DAY)&(original.t<b-121*DAY-35*M)]
        k = f.i.values
        trial = replay(k,bars,ok,(2,5))
        have = trial[5]['continuous']
        y = np.column_stack([((trial[2]['first']==s)&(trial[5]['first']==s))[have] for s in (1,-1)])
        body = np.column_stack([f.t.values[have],y]).astype('<i8')
        record = notes.loc[b]
        assert sha256(body.tobytes()).hexdigest()==record.labels
        assert y[:,0].sum()==record.up and y[:,1].sum()==record.down and y.shape[0]==record.n
        assert record['last']<b-121*DAY and record['last']==int(f.t[have].iloc[-1])+35*M
        scale = np.array(cfg['common']['scale'])
        x = np.clip(f.iloc[:,3:].values,scale[0],scale[1])
        x = np.column_stack([np.ones(len(f)),(x-scale[2])/scale[3],f.state==2,f.state==1])[have]
        sol = []
        for j in range(2):
            w = np.asarray(old[time][0][j])
            independent, _ = refit(x,y[:,j],w)
            sol.append(independent)
            gaps.append(np.max(abs(independent-w)))
        heads[time]=[sol]
    assert max(gaps)<2e-4
    return heads,max(gaps)


def check_ranks(raw, calls, weights, old, fresh):
    times = sorted(map(int,weights))
    np.testing.assert_array_equal(calls[['t','i','state']],raw.loc[raw.t>=BEGIN,['t','i','state']])
    for name in ('R','G','H'):
        values, alt = [], []
        for q,end in zip(times,times[1:]+[END]):
            cfg = weights[str(q)]
            if name=='H':
                wrap = {'common':{'coef':{'G':old[str(q)]},'scale':cfg['common']['scale']}}
                values.append(produce(raw,q,end,wrap,None,'G',False))
                alt.append(produce(raw,q,end,wrap,{'common':{'G':fresh[str(q)]}},'G',True))
            else:
                values.append(produce(raw,q,end,cfg,None,name,False))
        arr = np.concatenate(values)
        np.testing.assert_array_equal(calls[['t',name,name+'_n',name+'_ge']],arr)
        np.testing.assert_array_equal(calls[name+'_act'],decide(arr,name))
        if alt:
            check = np.concatenate(alt)
            np.testing.assert_array_equal(np.sign(check[:,1]),np.sign(arr[:,1]))
            np.testing.assert_array_equal(decide(check,name),decide(arr,name))


def check_outputs(calls, phase, bars, ok, marks, fee, out):
    emitted = (calls[['R_act','G_act','H_act']]==1).any(axis=1)
    active = calls[emitted].reset_index(drop=True)
    k = active.i.values
    windows = pd.read_csv(out/'windows.csv.gz')
    scores = pd.read_csv(out/'delay.csv')
    review = pd.read_csv(out/'summary.csv')
    rec = pd.read_csv(out/'recall.csv')
    months = pd.read_csv(out/'monthly.csv')
    month = pd.to_datetime(active.t,unit='ms').dt.strftime('%Y-%m').values
    elapsed = [0,1,2,3,4,5,10]
    result = replay(k,bars,ok,elapsed)
    for d,values in result.items():
        lock = windows[(windows.lag==d)&(windows.phase==phase)]
        index = (k+d+30)//480
        event = index>(k+d)//480
        funds = np.where(event,fee[index,1]*marks[index*480-1,1]*1e6/values['entry'],0.)
        np.testing.assert_array_equal(active.t,lock.t)
        np.testing.assert_allclose(lock.fund_bp,funds,atol=1e-12)
        np.testing.assert_array_equal(lock.event,event)
        for archived,key in [('before','before'),('minute','minute'),('side','hit'),('entry','entry'),
                             ('end','end'),('valid','valid'),('full','continuous')]:
            np.testing.assert_array_equal(lock[archived],values[key])
        values['fund'] = funds
    for name in ['R','G','H']:
        take = active[name+'_act'].values==1
        sign = np.sign(active[name].values)
        h = {d:result[d]['side']*sign>0 for d in elapsed}
        early = {d:result[d]['first']*sign>0 for d in elapsed}
        joint = h[2]&h[5]
        early_both = early[2]&early[5]
        all_delays = np.logical_and.reduce([h[d] for d in range(1,6)])
        fixed = (bars[0][k+32]-bars[0][k+5])*sign>0
        fixed &= ok[k+32]&ok[k+5]
        for row in months[(months.phase==phase)&(months.key==name)].itertuples():
            selected = (month==row.month)&take
            assert row.n == selected.sum() and joint[selected].sum()==row.both
            assert early_both[selected].sum()==row.early_both and all_delays[selected].sum()==row.all_1_5
            assert row.fixed32==fixed[selected].sum()
            assert row.fade==((result[2]['side']*active.s15.values<0)&selected).sum()
            assert all(getattr(row,'correct'+str(d))==h[d][selected].sum() for d in elapsed)
        for period,(start,end) in PERIODS.items():
            part = take&(active.t.values>=start)&(active.t.values<end)
            wave = pd.read_csv(ROOT/'observed'/(period+'_waves.csv.gz'))
            for side,s in [('all',0),('long',1),('short',-1)]:
                cell = part if not s else part&(sign==s)
                pick = lambda table:table[(table.phase==phase)&(table.key==name)&
                                        (table.period==period)&(table.side==side)]
                snap = pick(review).iloc[0]
                assert snap.n==cell.sum() and snap.both==joint[cell].sum()
                assert early_both[cell].sum()==snap.early_both and snap.all_1_5==all_delays[cell].sum()
                assert snap.start_lost==(cell&h[2]&~fixed).sum() and snap.end_lost==(cell&fixed&~h[5]).sum()
                for row in pick(scores).itertuples():
                    d = row.lag
                    v = result[d]
                    gross = (v['end']-v['entry'])*sign*10000/v['entry']
                    net = gross-v['fund']*sign
                    multiple = (v['entry']+v['end'])/v['entry']
                    valid = cell&v['valid']
                    assert row.correct==h[d][cell].sum() and row.early==early[d][cell].sum()
                    for cost,column in ((7,row.net_bp),(15,row.stress_bp)):
                        np.testing.assert_allclose(np.nanmean((net-multiple*cost)[valid]),column,atol=1e-8)
                for row in pick(rec).itertuples():
                    w = wave if not s else wave[wave.side==s]
                    received = active.t.values[part]+row.lag*M
                    i = np.searchsorted(received,w.touch.values-30*M)
                    ii = np.minimum(len(received)-1,i)
                    seen = (i<len(received))&(received[ii]<=w.touch.values-5*M)
                    fit = w.side.values*sign[part][ii]
                    assert row.aligned==np.sum(seen&(fit>0)) and row.opposite==np.sum(seen&(fit<0))
                    assert row.n==row.aligned+row.opposite+row.ineligible+row.off+row.weak+row.cooldown
    return len(k)*len(elapsed)


def resampling(out):
    months = pd.read_csv(out/'monthly.csv')
    results = pd.read_csv(out/'intervals.csv')
    for period,m in [('early',12),('primary',36)]:
        group = months[(months.month<'2023-12')==(period=='early')]
        rng = np.random.default_rng(26122602)
        weight = np.array([np.ones(m,dtype=int)]+[np.bincount(rng.choice(m,m),minlength=m)
                                               for _ in range(10000)])
        def get(key,phase,col):
            sub = group[(group.key==key)&(group.phase==phase)].sort_values('month')
            return (weight@sub[col].values)/(weight@sub.n.values)
        for r in results[results.period==period].itertuples():
            key = r.comparison[0]
            if r.comparison=='H_minus_G':
                delta = get('H',r.phase,r.metric)-get('G',r.phase,r.metric)
            elif r.comparison.endswith('clock_change'):
                delta = get(key,15,r.metric)-get(key,0,r.metric)
            elif r.comparison.endswith('minus_fade'):
                delta = get(key,r.phase,r.metric)-get(key,r.phase,'fade')
            else:
                assert r.comparison.endswith('_rate')
                delta = get(key,r.phase,r.metric)
            np.testing.assert_allclose([r.value,r.low,r.high],[delta[0],*np.percentile(delta[1:],[1.25,98.75])],
                                       atol=1e-9,rtol=1e-9)
    return len(results)


def run(cache, derived, locked, out, log):
    assert __debug__
    p = series(cache,'perp')
    raw = [pd.read_csv(derived/(name+'.csv.gz'),float_precision='round_trip') for name in ('features','phase')]
    record = check_shift(raw[1],cache,p,locked)
    weights = json.loads(gzip.decompress((ROOT/'fits/weights.json.gz').read_bytes()))
    heads = json.loads((locked/'heads.json').read_text())
    notes = pd.read_csv(locked/'training.csv').set_index('start')
    bars = np.rint(100*p[:,1:5]).astype('int64').T
    ok = p[:,5]>0
    fresh,diff = refits(weights,heads,raw[0],notes,bars,ok)
    record.update(refits=32,largest_weight_gap=float(diff))
    marks,fee = series(cache,'mark'),series(cache,'fee')
    for phase,f in zip((0,15),raw):
        c = pd.read_csv(locked/f'calls{phase}.csv.gz')
        check_ranks(f,c,weights,heads,fresh)
        count = check_outputs(c,phase,bars,ok,marks,fee,out)
        record['phase'+str(phase)] = dict(scored=len(c),price_checks=count)
    record['intervals']=resampling(out)
    print(record)
    with log.open('x') as g:
        print(json.dumps(record,indent=2,sort_keys=True),file=g)


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))

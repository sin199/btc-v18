"""Outcome review from separately decoded arrays, independent of the scoring implementation."""
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from check_inputs import series, M
from audit_inputs import ORIGIN, BEGIN, END, TEST

PERIODS = {'early':(BEGIN,TEST),'primary':(TEST,END)}
METHODS = ['R','G','A','U','J','V','N','rare']
VERSUS = ['G','A','U','J','long','short','follow','fade','rule']


def probe(high, low, ix, ref, n):
    # Walk backward, so more recent touches are replaced by earlier ones.
    minute = np.full(len(ix),-1)
    side = np.zeros(len(ix),int)
    for i in reversed(range(n)):
        up = (high[ix+i]-ref)*500 >= ref
        down = (ref-low[ix+i])*500 >= ref
        touch = up|down
        minute[touch] = i
        side[touch] = up[touch]*1-down[touch]*1
    return minute, side


def prices(cache, calls, obs):
    p = series(cache,'perp')
    mark = series(cache,'mark')
    fee = series(cache,'fee')
    op, high, low, close = np.rint(100*p[:,1:5]).astype('int64').T
    on = p[:,5]>0
    k = ((calls.t.to_numpy()-ORIGIN)//M)
    np.testing.assert_array_equal(k,calls.i)
    result, waves = {}, {}
    for d in [1,2,5]:
        dates = k+d
        to = dates+30
        x,y = op[dates],op[to]
        a = on[dates]&on[to]
        through = np.logical_and.reduce([on[k+j] for j in range(d+31)])
        race = probe(high,low,k,close[k-1],d)[0]
        hit,direction = probe(high,low,dates,x,30)
        j = to//480
        pay = j>dates//480
        funds = np.where(pay,fee[j,1]*mark[j*480-1,1]/(x/100)*10000,0.)
        r = obs.loc[obs.lag==d].reset_index(drop=True)
        actual = np.column_stack([calls.t,on[dates]*x,on[to]*y,a,through,race,hit,direction,pay])
        np.testing.assert_array_equal(actual,r[['t','entry','end','valid','full','prior_minute',
                                          'minute','side','settlements']].values)
        np.testing.assert_allclose(funds,r.funding_bp,atol=1e-12)
        result[d] = dict(x=x,y=y,mark=funds,delta=np.sign(y-x)*a,valid=a,
                         before=race<0,waiting=hit>=5,way=direction,full=through)
    for label,(start,stop) in PERIODS.items():
        ix = np.arange((start-ORIGIN)//M,(stop-ORIGIN)//M-30,5)
        minute, way = probe(high,low,ix,op[ix],30)
        final = op[ix+30]-op[ix]
        live = np.logical_and.reduce([on[ix+i] for i in range(31)])
        keep = (minute>=5)&live&(final*way*500>=op[ix])
        by_time = pd.DataFrame({'anchor':p[ix[keep],0].astype(int),'side':way[keep],
                                'touch':p[(ix+minute)[keep],0].astype(int)})
        by_time = by_time.sort_values(['touch','anchor']).reset_index(drop=True)
        found, i = [], 0
        date = by_time.touch.to_numpy()
        while i<len(date):
            found.append(i)
            i = np.searchsorted(date,date[i]+3600000)
        waves[label] = by_time.iloc[found].reset_index(drop=True)
    return result,waves


def predictions(c):
    z = {name:np.sign(c[name].to_numpy()) for name in METHODS if name!='rare'}
    z['rare'] = z['R']
    z['long'] = np.ones(len(c),int)
    z['short'] = -z['long']
    z['follow'] = c.s15.values
    z['fade'] = -z['follow']
    z['rule'] = np.where(c.state==1,c.s240,np.where(c.state==0,-c.s15,c.s15))
    return z


def assert_frame(data, fields, calc):
    np.testing.assert_allclose(data[fields].values.astype(float),calc[fields].values.astype(float),
                               atol=1e-8,rtol=1e-8, equal_nan=True)


def aggregates(calls, outcomes, signs, tables):
    std = pd.read_csv(tables/'summary.csv')
    month = pd.read_csv(tables/'monthly.csv')
    mon_id = pd.to_datetime(calls.t,unit='ms',utc=True).dt.strftime('%Y-%m')
    summary, bymonth = [], []
    for key in METHODS:
        s = signs[key]
        chosen = calls[key+'_act'].values==1
        assert all(np.diff(calls.t[chosen])>=60*M)
        hit = {d:v['delta']*s>0 for d,v in outcomes.items()}
        for d,v in outcomes.items():
            early = v['full'] & v['before'] & v['waiting'] & (v['way']==s) & hit[d]
            gross = np.where(v['valid'], (v['y']-v['x'])*s*10000/v['x'],np.nan)
            costs = (v['x']+v['y'])/v['x']
            basic = gross-s*v['mark']-7*costs
            hard = gross-s*v['mark']-15*costs
            for label,sign in (('all',0),('short',-1),('long',1)):
                include = chosen if not sign else chosen&(s==sign)
                for period,(lo,hi) in PERIODS.items():
                    use = include&(calls.t.values>=lo)&(calls.t.values<hi)
                    summary.append(dict(period=period,key=key,lag=d,side=label,n=use.sum(),
                                   good=hit[d][use].sum(),both=(hit[2]&hit[5]&use).sum(),
                                   early=early[use].sum(),gross_bp=np.nanmean(gross[use]),
                                   net_bp=np.nanmean(basic[use]),stress_bp=np.nanmean(hard[use]),
                                   positive_net=(basic[use]>0).sum(),net_n=np.isfinite(basic[use]).sum()))
                if d==2:
                    frame = pd.DataFrame(dict(month=mon_id,n=include.astype(int),
                             good=(include&hit[2]).astype(int),both=(include&hit[2]&hit[5]).astype(int),
                             correct5=(include&hit[5]).astype(int),correct1=(include&hit[1]).astype(int),
                             early=(include&early).astype(int)))
                    bymonth.append(frame.groupby('month').sum().reset_index().assign(key=key,side=label))
    for data,replica,key in [(std,pd.DataFrame(summary),['period','key','lag','side']),
                             (month,pd.concat(bymonth),['month','key','side'])]:
        a,b = [f.set_index(key).sort_index() for f in (data,replica)]
        assert a.index.equals(b.index)
        assert_frame(a,list(b.columns),b)
    return dict(summary=len(std),monthly=len(month))


def opportunities(c, w, observed, tables, sig):
    recall = pd.read_csv(tables/'recall.csv')
    cross = pd.read_csv(tables/'per_wave.csv.gz')
    monthly = pd.read_csv(tables/'recall_month.csv')
    counts = 0
    for period,frame in w.items():
        lo,hi = PERIODS[period]
        np.testing.assert_array_equal(frame,pd.read_csv(observed/(period+'_waves.csv.gz')))
        times = frame.touch.to_numpy()
        actual = frame.side.to_numpy()
        labels = pd.to_datetime(times,utc=True,unit='ms').strftime('%Y-%m')
        for key in METHODS:
            relevant = ((c[key+'_act']==1)&(c.t>=lo)&(c.t<hi)).values
            for d in (1,2,5):
                available = c.t.values[relevant]+M*d
                side = sig[key][relevant]
                # For each wave, which side was most recently received at least 5 min earlier?
                j = np.searchsorted(available,times-5*M,side='right')-1
                prediction = np.where((j>=0)&(times-available[j]<=30*M),side[j],0)
                matched = prediction*actual
                why = cross[(cross.lag==d)&(cross.touch>=lo)&(cross.touch<hi)]
                np.testing.assert_array_equal(why.touch,times)
                np.testing.assert_array_equal(why[key]=='aligned',matched==1)
                np.testing.assert_array_equal(why[key]=='opposite',matched==-1)
                counts += len(matched)
                for label,goal in [('all',0),('long',1),('short',-1)]:
                    select = np.ones(len(frame),bool) if not goal else actual==goal
                    s = recall[(recall.period==period)&(recall.key==key)&(recall.lag==d)&(recall.side==label)]
                    r = s.iloc[0]
                    assert len(s)==1 and r.n==select.sum()
                    assert r.aligned==(matched[select]==1).sum() and r.opposite==(matched[select]==-1).sum()
                    expected = pd.DataFrame(dict(month=labels,n=select,correct=select&(matched==1),
                                              opposite=select&(matched==-1))).groupby('month').sum()
                    good = monthly[(monthly.key==key)&(monthly.side==label)&(monthly.lag==d)].set_index('month')
                    assert_frame(good.loc[expected.index],['n','correct','opposite'],expected)
    return counts


def inference(c, results, pred, tables):
    intervals = pd.read_csv(tables/'intervals.csv')
    checks = 0
    for period,(lo,hi) in PERIODS.items():
        use = ((c.t>=lo)&(c.t<hi)).values
        code = pd.to_datetime(c.t[use],unit='ms').dt.strftime('%Y-%m')
        m = np.unique(code)
        sizes = len(m)
        # Select entire months by index, aggregate sampled rows directly (no weight matrix).
        sim = np.random.default_rng(26122601).choice(sizes,size=(10000,sizes),replace=True)
        idx = np.vstack([np.arange(sizes),sim])
        for d in (1,2,5):
            D = results[d]['delta']
            mat = {}
            for clock in ('G','R'):
                active = use&(c[clock+'_act'].values==1)
                label = pd.to_datetime(c.t[active],unit='ms').dt.strftime('%Y-%m').to_numpy()
                hit = np.column_stack([(pred[key][active]*D[active]>0) for key in ['R']+VERSUS])
                pairs = np.column_stack([np.ones(len(hit),int),hit])
                block = np.array([pairs[label==mon].sum(0) for mon in m])
                total = block[idx].sum(1)
                mat[clock] = total[:,1:]/total[:,:1]
            r,g = mat['R'],mat['G']
            values = {'direction':(r[:,0]+g[:,0]-r[:,1]-g[:,1])/2,
                      'over_best':r[:,0]-r[:,1:].max(1),'own_gap':r[:,0]-g[:,1],
                      'R_rate':r[:,0],'G_rate':g[:,1],
                      'clock':(r[:,0]+r[:,1]-g[:,0]-g[:,1])/2,
                      'coin_on_R':r[:,0]-r[:,2],'coin_on_G':g[:,1]-g[:,3],
                      'on_R':r[:,0]-r[:,1],'on_G':g[:,0]-g[:,1],
                      'G_minus_fade':g[:,1]-g[:,8],'G_minus_simple':g[:,1]-g[:,5:].max(1)}
            for title,v in values.items():
                check = intervals[(intervals.period==period)&(intervals.lag==d)&(intervals.name==title)]
                expected = [v[0],*np.percentile(v[1:],[1.25,98.75])]
                assert len(check)==1
                np.testing.assert_allclose(check[['estimate','low','high']].values[0],
                                           expected,atol=1e-9,rtol=1e-9)
                checks += 1
    assert checks==len(intervals)
    return checks


if __name__=='__main__':
    assert __debug__
    cache, locked, observed, tables, out = map(Path,sys.argv[1:])
    calls = pd.read_csv(locked/'calls.csv.gz')
    obs = pd.read_csv(observed/'outcomes.csv.gz')
    o,w = prices(cache,calls,obs)
    signs = predictions(calls)
    review = dict(delivery_windows=len(obs), waves={k:len(v) for k,v in w.items()},
                  entries=aggregates(calls,o,signs,tables),
                  method_lag_wave_checks=opportunities(calls,w,observed,tables,signs),
                  intervals=inference(calls,o,signs,tables))
    print(review)
    with out.open('x') as f:
        print(json.dumps(review,sort_keys=True,indent=2),file=f)

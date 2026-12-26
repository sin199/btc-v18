"""Hold the RG01 G clock fixed for both primary comparisons. Own clocks stay secondary."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from inputs import PRIMARY
from market import MIN, ROOT, sha
from score import load, evaluate, SIDES, LAGS, save, fraction, average

CONTROLS = ['B0','Y','G','fade','book','reverse']
PREDICTORS = ['B0','D','Y','G']
SEED = 26122603


def matching(locked):
    path = locked/'calls.csv.gz'
    pin = (ROOT/'DEPTH_LOCK.sha256').read_text().splitlines()
    assert [v.split()[0] for v in pin if v.endswith('/calls.csv.gz')]==[sha(path.read_bytes())]
    f = pd.read_csv(path)
    original,obs = load(ROOT/'locked',ROOT/'observed')
    match = (original.t.values>=PRIMARY)&(original.common.values==1)
    np.testing.assert_array_equal(original.loc[match,['t','i','G','G_act']],f[['t','i','G','G_act']])
    for d in LAGS:
        obs[d] = {key:val[match] for key,val in obs[d].items()}
    return f,obs


def phases(f):
    ready = f.available.values==1
    g = f.G_act.values==1
    masks = dict(G_fixed=ready&g, G_full=g, G_missing=g&~ready, eligible=ready)
    for name in ('B0','D','Y'):
        masks[name+'_own'] = f[name+'_act'].values==1
    return masks


def scores(f,o,masks,out):
    signs = {k:np.sign(f[k].values) for k in PREDICTORS}
    signs.update(fade=-f.s15.values,book=f.book.values,reverse=-f.book.values)
    monthly, overview, pairs, split, stratified = [],[],[],[],[]
    months = pd.to_datetime(f.t,unit='ms',utc=True).dt.strftime('%Y-%m').values
    cal = np.unique(months)
    assert len(cal)==36
    for name in PREDICTORS:
        side = signs[name]
        met = {d:evaluate(side,o[d]) for d in LAGS}
        both = met[2]['good']&met[5]['good']
        startup = met[2]['early']&met[5]['early']
        for clock,mask in masks.items():
            if clock in ('G_missing','G_full') and name!='G':
                continue
            for code,label in SIDES.items():
                use = mask if not code else mask&(side==code)
                n = int(use.sum())
                for d in LAGS:
                    e = met[d]
                    overview.append(dict(clock=clock,key=name,side=label,lag=d,n=n,
                         correct=int(e['good'][use].sum()),acc=fraction(e['good'][use].sum(),n),
                         both=both[use].sum(),startup=startup[use].sum(),early=e['early'][use].sum(),
                         neutral=int((use&(side==0)).sum()),no_price=int((use&~e['usable']).sum()),
                         early_move=e['pre_move'][use].sum(),untouched=e['untouched'][use].sum(),
                         gross_bp=average(e['gross'][use]),funding_bp=average(e['paid'][use]),
                         net_bp=average(e['net'][use]),stress_bp=average(e['stress'][use]),
                         net_n=int(np.isfinite(e['net'][use]).sum()),net_pos=e['positive_net'][use].sum()))
            if clock=='G_fixed' or clock==name+'_own' or (clock=='G_full' and name=='G'):
                for m in cal:
                    j = mask&(months==m)
                    monthly.append(dict(clock=clock,key=name,month=m,n=j.sum(),long=(j&(side>0)).sum(),
                             short=(j&(side<0)).sum(),both=both[j].sum(),startup=startup[j].sum(),
                             early2=met[2]['early'][j].sum(),net_bp=average(met[2]['net'][j]),
                             **{f'correct{d}':met[d]['good'][j].sum() for d in LAGS}))
                for k in range(3):
                    use = mask&(f.state.values==k)
                    stratified.append(dict(clock=clock,key=name,state=k,n=use.sum(),
                                      correct2=met[2]['good'][use].sum(),correct5=met[5]['good'][use].sum(),
                                      early=met[2]['early'][use].sum(),net_bp=average(met[2]['net'][use])))
    for d in LAGS:
        y = o[d]['movement']
        correct = {k:y*v>0 for k,v in signs.items()}
        for clock,mask in masks.items():
            if clock in ('G_full','G_missing'):
                continue
            for competitor in CONTROLS:
                for code,label in SIDES.items():
                    j = mask if not code else mask&(signs['D']==code)
                    n = j.sum()
                    a,b = correct['D'],correct[competitor]
                    pairs.append(dict(clock=clock,lag=d,side=label,control=competitor,n=n,
                                 agree=(j&(signs['D']==signs[competitor])).sum(),D=a[j].sum(),base=b[j].sum(),
                                 rescued=(j&a&~b).sum(),lost=(j&~a&b).sum(),
                                 gap=fraction(a[j].sum()-b[j].sum(),n)))
        for m in cal:
            fixed = (months==m)&masks['G_fixed']
            counts = dict(month=m,lag=d,n=fixed.sum(),missing=(masks['G_missing']&(months==m)).sum())
            for name in ['D']+CONTROLS:
                counts[name] = correct[name][fixed].sum()
            for method in ['D','B0','Y']:
                which = (months==m)&masks[method+'_own']
                counts[method+'_own_n'] = which.sum()
                counts[method+'_own_k'] = correct[method][which].sum()
            split.append(counts)
    save(overview,out,'summary')
    save(monthly,out,'monthly')
    save(pairs,out,'matched')
    save(stratified,out,'states')
    return save(split,out,'counts'),signs


def uncertainty(months,out):
    generator = np.random.default_rng(SEED)
    draw = generator.integers(0,36,size=(10000,36))
    weights = np.zeros((10001,36),dtype='int64')
    weights[0,:] = 1
    np.add.at(weights,(np.arange(1,len(weights))[:,None],draw),1)
    rows = []
    for d in LAGS:
        m = months[months.lag==d].sort_values('month')
        assert len(m)==36
        n = weights@m.n.values
        assert n.min()>0
        rates = {key:(weights@m[key].values)/n for key in ['D']+CONTROLS}
        own = {k:(weights@m[k+'_own_k'].values)/(weights@m[k+'_own_n'].values) for k in ('B0','D','Y')}
        best = np.max([rates[k] for k in CONTROLS],axis=0)
        comparator = ','.join(k for k in CONTROLS if rates[k][0]==best[0])
        vals = dict(D_minus_B0=rates['D']-rates['B0'],over_best=rates['D']-best,
                    D_minus_Y=rates['D']-rates['Y'], D_minus_G=rates['D']-rates['G'],
                    D_rate=rates['D'],D_own_rate=own['D'],D_own_gap=own['D']-own['B0'])
        for name,v in vals.items():
            low,high = np.quantile(v[1:],[.0125,.9875])
            rows.append(dict(lag=d,name=name,main=int(d==2 and name in ('D_minus_B0','over_best')),
                             estimate=v[0],low=low,high=high,control=comparator if name=='over_best' else ''))
    return save(rows,out,'intervals')


def recall(f,masks,sig,out):
    market = pd.read_csv(ROOT/'observed/primary_waves.csv.gz')
    assert len(market)==15897
    rows = []
    for d in LAGS:
        t = market.touch.values
        candidate = ((t//MIN-5-d)//30)*(30*MIN)
        idx = np.minimum(np.searchsorted(f.t.values,candidate),len(f)-1)
        reach = (candidate>=t-(30+d)*MIN)&(f.t.values[idx]==candidate)
        matched = reach & (f.available.values[idx]==1)
        for clock in ['G_full','G_fixed','D_own','B0_own','Y_own']:
            alerted = reach & masks[clock][idx]
            for key in (PREDICTORS if clock=='G_fixed' else [clock.split('_')[0]]):
                s = sig[key][idx]
                answer = s*market.side.values
                for side,label in SIDES.items():
                    use = market.side.values==side if side else np.ones(len(t),bool)
                    delivered = use&alerted
                    count = lambda category:int((delivered&category).sum())
                    rows.append(dict(clock=clock,key=key,side=label,lag=d,n=use.sum(),
                                no_eligible_clock=(use&~reach).sum(),missing_book=(use&reach&~matched).sum(),
                                aligned=count(answer>0),opposite=count(answer<0),none=count(answer==0),
                                unalerted=(use&~alerted).sum()))
    save(rows,out,'recall')


def run(locked,out):
    assert __debug__
    frame,obs = matching(locked)
    out.mkdir(exist_ok=False)
    masks = phases(frame)
    monthly,sig = scores(frame,obs,masks,out)
    ci = uncertainty(monthly,out)
    recall(frame,masks,sig,out)
    print(ci[ci.main==1].to_string(index=False))


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))

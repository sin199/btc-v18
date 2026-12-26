"""Evaluate two fixed phases at continuous delay settings, after both lists were committed."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from inputs import PRIMARY, PACK, LEVELS, cents
from market import ROOT, MIN, read, sha
from observe import first_passage, carrying
from score import BLOCKS, SIDES, evaluate, save, fraction, average
from phase.predict import KEYS

LAGS = (0,1,2,3,4,5,10)
SEED = 26122602


def data(raw, calls, phase):
    p,marks,fees = raw
    op, high, low, close = cents(p[:,1:5]).T
    full = p[:,5]>0
    k = calls.i.values
    assert np.array_equal(p[k,0],calls.t)
    follow = np.sign(close[k-1]-close[k-16])
    assert np.array_equal(calls.s15,follow)
    frames, observation = [], {}
    for d in LAGS:
        at = k+d
        finish = at+30
        valid = full[at]&full[finish]
        idx = at[:,None]+np.arange(30)
        continuous = full[idx].all(1)&valid
        earlier = np.full(len(k),-1)
        if d:
            pre = k[:,None]+np.arange(d)
            continuous &= full[pre].all(1)
            earlier = first_passage(close[k-1],high[pre],low[pre])[0]
        minute,way = first_passage(op[at],high[idx],low[idx])
        event,paid = carrying(p[at,0],p[finish,0],op[at],fees,marks)
        obs = dict(movement=np.where(valid,np.sign(op[finish]-op[at]),0),
                   ratio=np.where(valid,op[finish]/op[at],np.nan),
                   ok=valid,full=continuous,premium=paid,settled=event,prior=earlier,
                   minute=minute,hit=way)
        observation[d] = obs
        frames.append(pd.DataFrame(dict(t=calls.t,phase=phase,lag=d,entry=op[at],end=op[finish],
                      valid=valid*1,full=continuous*1,before=earlier,minute=minute,side=way,
                      event=event,fund_bp=paid)))
    fixed = np.where(full[k+5]&full[k+32],np.sign(op[k+32]-op[k+5]),0)
    return observation,fixed,pd.concat(frames,ignore_index=True)


def performance(c, obs, fixed, phase):
    result = dict(summary=[], monthly=[], delay=[], paired=[], regimes=[])
    months = pd.to_datetime(c.t,unit='ms',utc=True).dt.strftime('%Y-%m').values
    labels = pd.period_range('2022-12','2026-11',freq='M').astype(str)
    z = {k:np.sign(c[k].values) for k in KEYS}
    z['fade'] = -c.s15.values
    for key in KEYS:
        s = z[key]
        f = c[key+'_act'].values==1
        met = {d:evaluate(s,v) for d,v in obs.items()}
        h = {d:v['good'] for d,v in met.items()}
        joint = h[2]&h[5]
        early = met[2]['early']&met[5]['early']
        every = np.logical_and.reduce([h[i] for i in range(1,6)])
        fixed_hit = fixed*s>0
        assert not (early&~joint).any() and not (every&~joint).any()
        for month in labels:
            j = f&(months==month)
            result['monthly'].append(dict(phase=phase,key=key,month=month,n=int(j.sum()),
                        long=int((j&(s==1)).sum()),short=int((j&(s==-1)).sum()),
                        early2=met[2]['early'][j].sum(),early5=met[5]['early'][j].sum(),
                        early_both=early[j].sum(),both=joint[j].sum(),all_1_5=every[j].sum(),
                        fixed32=fixed_hit[j].sum(),fade=int((j&(z['fade']*obs[2]['movement']>0)).sum()),
                        **{f'correct{d}':h[d][j].sum() for d in LAGS}))
        for period,(lo,hi) in BLOCKS.items():
            keep = f&(c.t.values>=lo)&(c.t.values<hi)
            for side,name in SIDES.items():
                j = keep if not side else keep&(s==side)
                n = int(j.sum())
                identity = dict(phase=phase,period=period,key=key,side=name,n=n)
                size = 1e4*abs(obs[2]['ratio']-1)
                result['summary'].append(dict(**identity,
                          right2=int(h[2][j].sum()),right5=int(h[5][j].sum()),
                          acc2=fraction(h[2][j].sum(),n),acc5=fraction(h[5][j].sum(),n),
                          both=int(joint[j].sum()),all_1_5=every[j].sum(),fixed32=fixed_hit[j].sum(),
                          start_lost=(j&h[2]&~fixed_hit).sum(),start_gained=(j&~h[2]&fixed_hit).sum(),
                          end_lost=(j&fixed_hit&~h[5]).sum(),end_gained=(j&~fixed_hit&h[5]).sum(),
                          lost=(j&h[2]&~h[5]).sum(),gained=(j&~h[2]&h[5]).sum(),
                          correct_under14=(j&h[2]&(size<14-1e-9)).sum(),
                          early2=met[2]['early'][j].sum(),early5=met[5]['early'][j].sum(),
                          early_both=early[j].sum(),early_rate=fraction(early[j].sum(),n),
                          net2=average(met[2]['net'][j]),net5=average(met[5]['net'][j]),
                          gross2=average(met[2]['gross'][j]),gross5=average(met[5]['gross'][j])))
                for d in LAGS:
                    m = met[d]
                    result['delay'].append(dict(**identity,lag=d,correct=int(h[d][j].sum()),
                         acc=fraction(h[d][j].sum(),n),valid=m['usable'][j].sum(),
                         flat=m['flat'][j].sum(),early=m['early'][j].sum(),moved=m['pre_move'][j].sum(),
                         instant=m['instant'][j].sum(),unused=m['untouched'][j].sum(),
                         wrong_first=m['against'][j].sum(),paid=average(m['paid'][j]),
                         net_n=int(np.isfinite(m['net'][j]).sum()),net_positive=m['positive_net'][j].sum(),
                         gross_bp=average(m['gross'][j]),net_bp=average(m['net'][j]),
                         stress_bp=average(m['stress'][j])))
            for i,state in enumerate(LEVELS):
                k = keep&(c.state.values==i)
                result['regimes'].append(dict(period=period,phase=phase,key=key,state=state,n=k.sum(),
                      correct2=h[2][k].sum(),correct5=h[5][k].sum(),both=joint[k].sum(),
                      early_both=early[k].sum(),net_bp=average(met[2]['net'][k])))
            for compare,dir2 in z.items():
                e = [evaluate(dir2,obs[d]) for d in (2,5)]
                for label,base,other in [('acc2',h[2],e[0]['good']), ('acc5',h[5],e[1]['good']),
                                         ('early_both',early,e[0]['early']&e[1]['early'])]:
                    result['paired'].append(dict(phase=phase,key=key,period=period,metric=label,
                            rival=compare,n=int(keep.sum()),same=(keep&(s==dir2)).sum(),
                            own=base[keep].sum(),other=other[keep].sum(),
                            own_only=(keep&base&~other).sum(),rival_only=(keep&~base&other).sum()))
    return result


def wave_audit(c, phase, grid, waves, out):
    for period,(lo,hi) in BLOCKS.items():
        w = waves[period]
        for d in (2,5):
            t = w.touch.values
            eligible = ((t//MIN-d-5-phase)//30*30+phase)*MIN
            ok = (eligible>=lo)&(eligible<hi)&(eligible>=t-(30+d)*MIN)
            available = grid.reindex(eligible).status.fillna('missing').values
            ii = c.set_index('t').reindex(eligible)
            assert np.array_equal(ii.i.notna().values&ok,(available=='ready')&ok)
            for key in KEYS:
                side = np.sign(ii[key].fillna(0).values)
                top = ii[key+'_act'].fillna(0).values
                ready = ok&(available=='ready')
                scheduled = ready&(top==1)
                for s,name in SIDES.items():
                    select = w.side.values==s if s else np.ones(len(t),bool)
                    cnt = lambda cond:int((select&cond).sum())
                    out.append(dict(period=period,phase=phase,key=key,lag=d,side=name,n=int(select.sum()),
                              off=cnt(~ok),ineligible=cnt(ok&~ready),weak=cnt(ready&(top==0)),
                              cooldown=cnt(ready&(top==-1)),aligned=cnt(scheduled&(side==w.side.values)),
                              opposite=cnt(scheduled&(side!=w.side.values))))


def intervals(frame, out):
    rows = []
    for period in BLOCKS:
        part = frame[(frame.month>='2023-12')==(period=='primary')]
        rng = np.random.default_rng(SEED)
        n = 36 if period=='primary' else 12
        draw = np.vstack([np.arange(n),rng.integers(0,n,size=(10000,n))])
        def ratio(clock, key, metric):
            f = part[(part.phase==clock)&(part.key==key)].sort_values('month')
            assert len(f)==n and f.month.is_unique
            denominator = f.n.values[draw].sum(1)
            assert (denominator>0).all()
            return f[metric].values[draw].sum(1)/denominator
        metrics = ['correct2','correct5','both','early2','early_both','all_1_5']
        for name in metrics:
            for clock in (0,15):
                metric = ratio(clock,'H',name)-ratio(clock,'G',name)
                rows.append((period,clock,'H_minus_G',name,metric))
            for key in KEYS:
                metric = ratio(15,key,name)-ratio(0,key,name)
                rows.append((period,15,key+'_clock_change',name,metric))
        for phase in (0,15):
            for key in KEYS:
                rows.append((period,phase,key+'_minus_fade','correct2',
                             ratio(phase,key,'correct2')-ratio(phase,key,'fade')))
                for name in ['correct2','early_both']:
                    rows.append((period,phase,key+'_rate',name,ratio(phase,key,name)))
    return save([dict(period=p,phase=c,comparison=k,metric=m,
                      main=int(p=='primary' and c==15 and k=='H_minus_G' and m in ('correct2','early_both')),
                      value=a[0],low=np.quantile(a[1:],.0125),high=np.quantile(a[1:],.9875))
                 for p,c,k,m,a in rows],out,'intervals')


def run(cache, locked, out):
    assert __debug__
    for line in (ROOT/'PHASE_LOCK.sha256').read_text().splitlines():
        pin, path = line.split()
        assert sha((locked/Path(path).name).read_bytes()) == pin
    out.mkdir(exist_ok=False)
    waves = {period:pd.read_csv(ROOT/'observed'/(period+'_waves.csv.gz')) for period in BLOCKS}
    raw = [read(cache,k) for k in ['perp','mark','fee']]
    results = dict(recall=[])
    price_logs = []
    for phase in [0,15]:
        frame = pd.read_csv(locked/f'calls{phase}.csv.gz')
        grid = pd.read_csv(locked/'shifted_grid.csv.gz' if phase else ROOT/'calendar.csv.gz')
        wave_audit(frame,phase,grid.set_index('t'),waves,results['recall'])
        emit = frame[[k+'_act' for k in KEYS]].eq(1).any(axis=1)
        c = frame.loc[emit].reset_index(drop=True)
        observations,fixed,prices = data(raw,c,phase)
        price_logs.append(prices)
        for name,records in performance(c,observations,fixed,phase).items():
            results.setdefault(name,[]).extend(records)
    pd.concat(price_logs,ignore_index=True).to_csv(out/'windows.csv.gz',index=False,compression=PACK)
    for name,records in results.items():
        save(records,out,name)
    conf = intervals(pd.DataFrame(results['monthly']),out)
    print(conf[conf.main==1].to_string(index=False))


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))

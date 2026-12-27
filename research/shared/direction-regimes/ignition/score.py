"""Grade each previously locked routing rule with a shared signed, delayed price path."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from first_move import train as parent
from premium.files import check,csv,dump,require_files
from premium.grade import calendar
from spot.judgment import wave_responses
from .gate import ROOT,METHODS,verify

PAST=parent.ROOT
PREM=PAST.parent/'premium'
BASES=['long','short','move15','reverse15','move1','reverse1']
KEY=['window','method','lag']
SIDES={'all':0,'long':1,'short':-1}
FIELDS=['right','flat','missing','both_end','same','opposite','none','tie','no_entry','both_first',
        'early','activity','launch','up_launch','down_launch','early_both','wrong_launch','priced','positive','flag']
VALUES=['gross_bp','funding_bp','net_bp','stress_bp']


def paired(a,b):
    check(a.t.equals(b.t) and a.direction.equals(b.direction),'aligned candidates')
    active=np.ones(len(a),bool)
    eligible=np.ones(len(a),bool)
    for g in [a,b]:
        valid=g.entry.gt(0)&g.end.gt(0)
        first=g.entry.gt(0)&g.hit_sec.between(0,1799)&g.first_side.ne(0)
        active&=first.values
        late=valid&first&g.pre_sec.eq(-1)&g.hit_sec.ge(300)&((g.end-g.entry)*g.first_side>0)
        eligible&=late.values
    side=np.where(eligible&a.first_side.eq(b.first_side),a.first_side,0)
    return dict(activity=active,launch=side!=0,up_launch=side==1,down_launch=side==-1,
                early_both=side*a.direction.values>0,wrong_launch=side*a.direction.values<0)


def observations():
    state=pd.read_csv(ROOT/'locked/states.csv.gz')
    old=pd.read_csv(PAST/'results/ledger.csv.gz')
    g=old[old.t.isin(state.t)].sort_values(['t','lag']).reset_index(drop=True)
    control=g[g.model.isin(BASES)].pivot(index=['t','lag'],columns='model',values='right')
    base=g[g.model=='O'].merge(control,on=['t','lag'],validate='one_to_one')
    risk=pd.read_csv(PAST/'quality/results/exposure.csv.gz')[['t','flag']]
    indexed=base.merge(risk,on='t',validate='many_to_one')
    parts=[]
    for lag in (180,360):
        sub=indexed[indexed.lag==lag].sort_values('t').reset_index(drop=True)
        check(sub.t.equals(state.t) and sub.direction.equals(state.O) and
              sub.panel.equals(state.panel) and sub.window.equals(state.window),'same signs and clocks')
        parts.append(sub)
    add=paired(*parts)
    check(np.array_equal(add['early_both'],parts[0].early&parts[1].early),'strict joint label')
    led=pd.concat([g.assign(**add) for g in parts],ignore_index=True)
    return led.merge(state[['t']+[m+'_state' for m in METHODS]],on='t',validate='many_to_one')


def summary(g):
    d=dict(n=len(g))
    d.update({k:int(g[k].sum()) for k in FIELDS})
    d.update({k:float(g[k].mean()) for k in VALUES})
    d.update({'base_'+k:int(g[k].sum()) for k in BASES})
    d['right_lo']=int((~g.flag&g.right).sum())
    d['right_hi']=d['right_lo']+d['flag']
    for k in ['right','activity','same','early','launch','early_both']:
        d[k+'_rate']=d[k]/len(g) if len(g) else np.nan
    d['direction_if_launch']=d['early_both']/d['launch'] if d['launch'] else np.nan
    return d


def wave_report(g,waves,lag):
    rows=[]
    for offset in [0,59]:
        v=wave_responses(g.t.values,g.direction.values,np.ones(len(g),bool),lag,waves,offset)
        s=waves.side.values
        for name,q in SIDES.items():
            mask=s==q if q else s!=0
            total=int(mask.sum())
            hits=int(((v==s)&mask).sum())
            wrong=int(((v==-s)&mask).sum())
            missing=int(((v==0)&mask).sum())
            check(hits+wrong+missing==total,'independent waves')
            rows.append(dict(edge=offset,side=name,waves=total,hits=hits,wrong=wrong,miss=missing,share=hits/total))
    return rows


def tally(ledger):
    market=pd.read_csv(PREM/'market/waves.csv.gz')
    overall,months,transitions,coverage=[],[],[],[]
    for (win,lag),pool in ledger.groupby(['window','lag']):
        pool=pool.sort_values('t')
        waves=market[market.window==win].sort_values('touch')
        for method in METHODS:
            info=dict(window=win,method=method,lag=lag)
            act=pool[method+'_state']=='send'
            g=pool.loc[act]
            for label,v in SIDES.items():
                z=g[g.direction==v] if v else g
                overall.append(dict(**info,side=label,**summary(z)))
            for month in calendar(win):
                q=g[g.month==month]
                base=summary(q)
                for name,v in [('long',1),('short',-1)]:
                    r=q[q.direction==v]
                    base[name+'_n']=len(r)
                    base[name+'_right']=int(r.right.sum())
                months.append(dict(**info,month=month,**base))
            # Exhaustive partition by source, decision and the unfiltered cooldown.
            routing=pool.assign(decision=pool[method+'_state'])
            for (src,state,u),sub in routing.groupby(['panel','decision','U_state']):
                transitions.append(dict(**info,source=src,decision=state,unfiltered=u,**summary(sub)))
            coverage.extend([{**info,**row} for row in wave_report(g,waves,lag)])
    return [pd.DataFrame(z) for z in (overall,months,transitions,coverage)]


def resample(months):
    p=months[months.window=='primary']
    seed=np.random.default_rng(27122616)
    trials=seed.integers(0,30,(20000,30))
    result=[]
    for lag in [180,360]:
        part=p[p.lag==lag]
        for other,field in [('U','early_both'),('A','early_both'),('H','right'),('simple','right')]:
            if lag==360 and field=='early_both':
                continue
            def proportions(method,columns):
                sub=part[part.method==method].sort_values('month')
                check(len(sub)==30,'all primary months')
                den=sub.n.to_numpy()
                c=sub[columns].to_numpy()
                multiple=den[trials].sum(1)
                check((multiple>0).all(),'bootstrap denominator')
                totals=c.sum(0)
                return (max(totals)/sum(den),columns[np.argmax(totals)],
                        c[trials].sum(axis=1).max(1)/multiple)
            w,_,draws=proportions('W',[field])
            control='W' if other=='simple' else other
            fields=['base_'+k for k in BASES] if other=='simple' else [field]
            ref,best,cmp=proportions(control,fields)
            low,high=np.quantile(draws-cmp,[.05/8,1-.05/8])
            result.append(dict(lag=lag,metric=field,against=other,best=best,rate=w,reference=ref,
                               delta=w-ref,low=low,high=high,draws=len(draws),level=.9875))
    return pd.DataFrame(result)


def sensitivity(ledger):
    tape=pd.read_csv(PREM/'arrival/grid.csv.gz')
    vote=ledger[ledger.lag==180]
    tape=tape[tape.t.isin(vote.t)].sort_values(['t','lag'])
    trace=[]
    for win,pool in vote.groupby('window'):
        for code in METHODS:
            g=pool[pool[code+'_state']=='send'].sort_values('t')
            paths=tape[tape.t.isin(g.t)]
            check(np.array_equal(np.repeat(g.t.values,181),paths.t) and
                  np.array_equal(paths.lag,np.tile(np.arange(180,361),len(g))),'second grid')
            valid=(paths.entry.values>0)&(paths.end.values>0)
            direction=np.where(valid,np.sign((paths.end-paths.entry).values),0).reshape(-1,181)
            right=direction*g.direction.values[:,None]>0
            sure=right[~g.flag.values].sum(0)
            trace.append(pd.DataFrame(dict(window=win,method=code,n=len(g),lag=np.arange(180,361),
                          right=right.sum(0),low=sure,high=sure+int(g.flag.sum()),
                          robust=int(right.all(1).sum()),oracle=int(((direction!=0).all(1)&
                             (direction==direction[:,0,None]).all(1)).sum()))))
    return pd.concat(trace,ignore_index=True)


def outcome(overall,ci):
    w=overall.query("window=='primary' and method=='W'")
    check(len(w)==6,'two lags and two sides each')
    gates=dict(count=bool((w.n>=np.where(w.side=='all',600,100)).all()),
               direction=bool((10*w.right>=7*w.n).all()),
               four_lower_bounds=bool((ci[ci.lag==180].low>0).all()),
               slower_advantage=bool((ci[ci.lag==360].delta>0).all()))
    return dict(**gates,passed=all(gates.values()))


def run(out):
    verify('PLAN','MODEL','LOCK','FIT_CHECK','GRADE')
    parent.verify('LOCK','RESULTS','QUALITY_RESULTS','AUDIT')
    require_files('ARRIVAL_GRID','MARKET')
    out.mkdir()
    ledger=observations()
    totals,monthly,parts,waves=tally(ledger)
    ci=resample(monthly)
    decision=outcome(totals,ci)
    for fn,frame in [('events.csv.gz',ledger),('summary.csv',totals),('monthly.csv.gz',monthly),
                     ('flow.csv',parts),('recall.csv',waves),('pairs.csv',ci),('seconds.csv.gz',sensitivity(ledger))]:
        csv(frame,out/fn)
    dump(decision,out/'decision.json')
    print(totals.query("window=='primary' and lag==180 and side=='all'")[[
        'method','n','activity','launch','early_both','right','right_rate','net_bp']].to_string(index=False))
    print(ci.to_string(index=False))
    print(decision)


if __name__=='__main__':
    run(Path(sys.argv[1]))

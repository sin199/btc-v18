"""PD-09: score only after freezing. Never rematch market events on a direction."""
# Load under a unique name. The archived simulator imports its own train.py.
from pathlib import Path
import importlib.util,sys
spec=importlib.util.spec_from_file_location("pd09_train",Path(__file__).with_name("train.py"))
module=importlib.util.module_from_spec(spec)
sys.modules[spec.name]=module
spec.loader.exec_module(module)
from pd09_train import H,P,BASE,ALL,read,tapes,check,pd,np
from first import labels
from minute import refine
from clock03 import settle


def contrasts(g):
    days=g.i.to_numpy()//288-95
    draws=np.random.default_rng(191209).integers(270,size=(10000,39))
    idx=((draws[:,:,None]+np.arange(7))%270).reshape(10000,-1)[:,:270]
    def bootstrap(x):
        w=np.bincount(days,weights=x,minlength=270)
        return np.r_[sum(x),w[idx].sum(1)]
    for key in BASE:
        rows=[]
        counts=[]
        diff=(g.full==g.y).astype(int)-(g[key]==g.y).astype(int)
        for side in (1,-1):
            keep=g.y==side
            counts.append(keep.sum())
            total=bootstrap(keep)
            rows.append(np.divide(bootstrap(keep*diff),total,out=np.full(len(total),np.nan),where=total>0))
        change=np.mean(rows,axis=0)
        valid=change[1:][np.isfinite(change[1:])]
        lo,hi=np.quantile(valid,[.05/48,1-.05/48])
        yield dict(control=key,delta=change[0],lo=lo,hi=hi,positive=lo>0,valid=len(valid),
                    passed=min(counts)>=20 and len(valid)>=9900 and lo>0)


def evaluate(out):
    check('PRICES','FROZEN')
    assert not out.exists()
    calls=read(H/'frozen/calls.csv')
    mins=read(H/'prices/bars.csv')
    market=read(P/'results/market.csv').query("policy=='NY'")
    logs,stats,costs,records,changes,details,coverage=[],[],[],[],[],[],[]
    for v,t,b in tapes():
        info=dict(venue=v,start=t)
        g=calls[(calls.venue==v)&(calls.start==t)].copy().reset_index(drop=True)
        i=g.i.to_numpy()
        g=g.merge(labels(b,i),on='i',validate='1:1')
        g['beijing']=pd.to_datetime(g.decision_ms+15000,unit='ms',utc=True).dt.tz_convert('Asia/Shanghai').dt.strftime('%Y-%m-%d %H:%M:%S')
        g['refined']=g.state
        for r in g[g.state.isin(['both','uncertain'])].itertuples():
            result=refine(b,r,mins)
            details.append(result)
            if result['status'] not in ['missing','revision']:
                g.loc[r.Index,'refined']=result['status']
        g['minute']=g.expansion*(g.refined=='early')
        for sec in (0,89,90):
            g['delay'+str(sec)]=labels(b,i,sec).y
        events=market[(market.venue==v)&(market.start==t)]
        matches=events[events.matched>=0].set_index('matched')
        g['market']=g.i.map(matches.side).fillna(0).astype(int)
        g['sweep']=(g.above_back+g.below_back)>0
        logs.append(g)
        stats.extend(dict(**info,**a) for a in contrasts(g))
        for group,sub in g.groupby('sweep'):
            for side in [1,-1]:
                valid=sub[sub.y==side]
                changes.append(dict(**info,sweep=group,side=side,n=len(sub),early=len(valid),
                   flips=(sub.full!=sub.base).sum(),new=((valid.full==side)&(valid.base!=side)).sum(),
                   lost=((valid.full!=side)&(valid.base==side)).sum()))
        for gate in (False,True):
            for key in ALL:
                meta=dict(**info,gate=gate,rule=key)
                s=g[key].where(g.keep,0) if gate else g[key]
                for label in ['y','minute','delay0','delay89','delay90','market']:
                    sent=s if label!='delay90' else s*0
                    for side in [1,-1]:
                        yes=sent==side
                        valid=g[label]==side
                        total=(events.side==side).sum() if label=='market' else valid.sum()
                        correct=(yes&valid).sum()
                        records.append(dict(**meta,label=label,side=side,alerts=yes.sum(),events=total,available=valid.sum(),
                            right=correct,wrong=((sent==-side)&valid).sum(),silent=((sent==0)&valid).sum(),
                            missed=total-correct,retained=(valid&(sent!=0)).sum()))
                cash=settle(b,{j:d for j,d in zip(i,s) if d})
                if key=='full' and not gate: coverage.append(cash.assign(**info))
                for wait,h in cash.groupby('delay_min'):
                    for side in (0,1,-1):
                        part=h[h.side==side] if side else h
                        costs.append(dict(**meta,side=side,wait=wait,n=len(part),missing=(~part.valid).sum(),
                                      correct=part.correct.sum(),gross=part.bp0.mean(),net=part.bp7.mean(),stress=part.bp15.mean()))
    out.mkdir()
    for filename,data in [('ledger',pd.concat(logs)),('tests',stats),('directions',records),('costs',costs),
                         ('changes',changes),('minutes',details),('settlement',pd.concat(coverage))]:
        pd.DataFrame(data).to_csv(out/(filename+'.csv'),index=False)


if __name__=='__main__':
    evaluate(Path(sys.argv[1]))

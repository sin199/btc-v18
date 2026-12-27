"""Independent minute-open reference, including candidates withheld by both clocks."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from ..audit_clock import raw_rows, exact, CUT, LO, MS
from ..files import check, HERE, csv, require_files

RANGES=['00_50','50_90','90_98','98_99','99_100']


def prices(cache):
    opening=np.zeros((CUT[-1]-LO)//MS,np.int64)
    for i,(_,r) in enumerate(raw_rows(cache,['perp'])):
        check(int(r[0])==LO+MS*i,'bar continuity')
        if int(r[8])>0:
            opening[i]=exact(r[1],100)
    check(i+1==len(opening),'closed range')
    return opening


def named(z):
    s={k:np.sign(z[k].to_numpy()) for k in ['P','D','C','L']}
    p=z.P_act.eq(1).to_numpy()
    r=z.R_act.eq(1).to_numpy()
    yield 'P',p,s['P']
    yield 'R',r,s['D']
    yield 'F',p,np.where(s['D']!=0,s['D'],s['P'])
    yield 'V',z.V_act.eq(1).to_numpy(),s['P']
    yield 'M',z.M_act.eq(1).to_numpy(),s['C']
    yield 'L',z.L_act.eq(1).to_numpy(),s['L']
    yield 'C_at_P',p,np.where(s['C']!=0,s['C'],s['P'])
    yield 'P_at_R',r,s['P']
    for src,mask in [('P',p),('R',r)]:
        for v,k,a in [('unit','up','down'),('move15','trend15','fade15'),
                      ('move1','trend1','fade1'),('b','press','contra')]:
            x=(np.ones(len(z),int) if v=='unit' else z[v].to_numpy())
            yield src+'_'+k,mask,x
            yield src+'_'+a,mask,-x


def endpoints(t,opening,lag):
    i=(t-LO)//MS+lag//60
    a=opening[i]
    b=opening[i+30]
    valid=(a>0)&(b>0)
    return a,b,np.where(valid,np.sign(b-a),0)


def bins(n,le):
    check(np.all((le>=0)&(le<=n)&(n>=400)),'rank bounds')
    return np.array(RANGES)[sum((100*le>=cut*n).astype(int) for cut in (50,90,98,99))]


def aggregate(rows):
    # These categories overlap across views, never within a named partition.
    stats=['n','unpriced','flat','P_hit','D_hit','saved','lost','changed',
           'P_long','P_long_hit','P_short_hit','D_long','D_long_hit','D_short_hit']
    base=['window','lag','group']
    groups=[]
    for field in ['all','phase','block','month']:
        z=rows.groupby(base+[field],sort=True)[stats].sum().reset_index().rename(columns={field:'bucket'})
        z.insert(2,'view',field)
        groups.append(z)
    totals=pd.concat(groups,ignore_index=True)
    check((totals.D_hit-totals.P_hit==totals.saved-totals.lost).all(),'changes')
    return totals


def census(f,opening):
    f=f[(f.before==1)&(f.quiet==1)&(f.P!=0)&(f.D!=0)&(f.P_n>=400)&(f.D_n>=400)].copy()
    dates=pd.to_datetime(f.t,unit='ms')
    p=np.sign(f.P.to_numpy())
    d=np.sign(f.D.to_numpy())
    left=(f.P_act==1).astype(int)
    right=(f.R_act==1).astype(int)
    sets={'percentile':bins(f.D_n.to_numpy(),f.D_le.to_numpy()),
          'selection':np.array(['neither','only_P','only_R','both'])[left+2*right],
          'overall':np.full(len(f),'eligible')}
    summaries=[]
    for lag in [180,360]:
        a,b,y=endpoints(f.t.to_numpy(),opening,lag)
        x=p*y>0
        z=d*y>0
        rows=pd.DataFrame(dict(window=f.window,month=dates.dt.to_period('M').astype(str),lag=lag,
            phase=dates.dt.minute,block=pd.to_datetime(f.block,unit='ms').dt.to_period('M').astype(str),
            n=1,unpriced=(a*b==0)*1,flat=((a==b)&(a!=0))*1,P_hit=x*1,D_hit=z*1,
            saved=(z&~x)*1,lost=(x&~z)*1,changed=(p!=d)*1,P_long=(p>0)*1,
            P_long_hit=(x&(p>0))*1,P_short_hit=(x&(p<0))*1,D_long=(d>0)*1,
            D_long_hit=(z&(d>0))*1,D_short_hit=(z&(d<0))*1))
        rows['all']='all'
        for field,group in sets.items():
            r=aggregate(rows.assign(group=group))
            r.insert(2,'partition',field)
            summaries.append(r)
    return pd.concat(summaries,ignore_index=True)


def fixed(f,opening):
    frames=[]
    for name,mask,side in named(f):
        frames.append(pd.DataFrame(dict(t=f.t[mask],window=f.window[mask],model=name,side=side[mask])))
    merge=pd.read_csv(HERE/'pace/merged.csv')
    for name,g in merge[merge.reason=='send'].groupby('rule'):
        frames.append(g[['window','t','direction']].rename(columns={'direction':'side'}).assign(model=name))
    h=merge[merge.rule.eq('K_R')&merge.source.eq('H')]
    frames.append(h[['window','t','direction']].rename(columns={'direction':'side'}).assign(model='H'))
    base=pd.concat(frames,ignore_index=True)
    check(not base.duplicated(['model','t']).any(),'double entry')
    ledger=[]
    for d in [180,360]:
        px,end,y=endpoints(base.t.to_numpy(),opening,d)
        led=base.assign(lag=d,entry=px,end=end,hit=(base.side*y>0).astype(int))
        ledger.append(led)
    ledger=pd.concat(ledger,ignore_index=True)
    results=[]
    for name,sign in [('all',0),('long',1),('short',-1)]:
        part=ledger[ledger.side==sign] if sign else ledger
        out=part.assign(unpriced=((part.entry==0)|(part.end==0))*1).groupby(
            ['window','model','lag']).agg(n=('t','size'),right=('hit','sum'),unpriced=('unpriced','sum')).reset_index()
        results.append(out.assign(side=name,rate=out.right/out.n))
    return ledger,pd.concat(results,ignore_index=True)


def run(cache,out):
    require_files('REFERENCE_PLAN','LOCK','PACE_LOCK','SCORING')
    out.mkdir()
    market=prices(cache)
    f=pd.read_csv(HERE/'locked/actions.csv.gz')
    scores=census(f,market)
    ledger,summary=fixed(f,market)
    csv(scores,out/'census.csv.gz')
    csv(ledger,out/'minute_ledger.csv.gz')
    csv(summary,out/'minute_counts.csv')
    print(summary.query("window=='primary' and lag==180 and side=='all' and model in ['P','F','R','V','L','H','K_R','K_P']")[['model','n','right','unpriced','rate']].to_string(index=False))
    print(scores.query("window=='primary' and lag==180 and view=='all'")[['group','n','P_hit','D_hit','saved','lost']].to_string(index=False))


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))

"""Diagnostic on disjoint calendar dates. No fitted direction in early history."""
from pathlib import Path
import sys
H=Path(__file__).resolve().parent
sys.path.insert(0,str(H.parent/'pd08-timing'))
from history import evaluate,F,net,np,pd,subprocess
FIXED=['wick','trend','reverse','long','short','none']


def analyze(out):
    if out.exists() or not __debug__: raise ValueError('Need fresh path and assertions')
    for key in ('WINTER','RESULTS'):
        subprocess.run(['sha256sum','-c','--quiet',key+'.sha256'],cwd=H,check=True)
    bars=pd.read_csv(H/'winter/bars.csv.gz',float_precision='round_trip').set_index('t')
    rows,costs=[],[]
    for year in range(2020,2027):
        for at in pd.date_range(f'{year}-01-01 09:10',f'{year}-03-20 09:10',tz='America/New_York'):
            t=at.value//10**6
            b=bars.reindex(t+F*np.arange(-25,12)).reset_index().to_numpy()
            mask=(b[:,5]>0)&(b[:,3]>0)&(b[:,3]<=np.minimum(b[:,1],b[:,4]))&(b[:,2]>=np.maximum(b[:,1],b[:,4]))
            b[~mask,1:]=np.nan
            info=evaluate(b,24,{})
            r=dict(year=year,decision_ms=t,valid=info['valid'],state=info.get('state','missing'),
                   y=info.get('target',0),market=info.get('event',0))
            available=mask[9:25].all()
            above=max(b[10:22,2])
            below=min(b[10:22,3])
            down=int(available and max(b[22:25,2])>above>b[24,4])
            up=int(available and min(b[22:25,3])<below<b[24,4])
            signal=up-down
            s=info.get('side',0)
            r.update(ready=available,wick=signal,trend=-s,reverse=s,long=1,short=-1,none=0)
            rows.append(r)
            if signal:
                for key in FIXED:
                    side=r[key]
                    if not side: continue
                    for lag in [0,5,10]:
                        x,y=b[25+lag//5,1],b[36,4]
                        good=r['valid']
                        costs.append(dict(year=year,decision_ms=t,rule=key,side=side,lag=lag,valid=good,
                                correct=int((y-x)*side>0) if good else np.nan,
                                **{name:net(x,y,side,f,l) if good else np.nan for name,f,l in
                                   [('gross',0,0),('net',5,2),('stress',10,5)]}))
    winter=pd.DataFrame(rows)
    recent=pd.read_csv(H/'results/ledger.csv')
    recent['year']=pd.to_datetime(recent.decision_ms,unit='ms',utc=True).dt.year
    recent['none']=0
    stats=[]
    for venue,g in [('winter',winter),('bn',recent[recent.venue=='bn']),('okx',recent[recent.venue=='okx'])]:
        for year,a in g.groupby('year'):
            pick=a.wick!=0
            for label in (['y','market'] if venue=='winter' else ['y','minute','market']):
                for key in (FIXED if venue=='winter' else FIXED+['base','full','prior']):
                    s=a[key].where(pick,0)
                    hit=(s==a[label])&(s!=0)
                    stats.append(dict(venue=venue,year=year,label=label,rule=key,days=len(a),alerts=(s!=0).sum(),
                        fast=((s!=0)&((a.refined if label=='minute' else a.state)=='fast')).sum(),
                        possible=(a[label]!=0).sum(),paired=(pick&(a[label]!=0)).sum(),right=hit.sum(),
                        correct_up=(hit&(s==1)).sum(),correct_down=(hit&(s==-1)).sum(),
                        wrong=((s==-a[label])&(s!=0)).sum(),missed=(a[label]!=0).sum()-hit.sum()))
    hourly=[]
    for label in ['y','minute','market']:
        g=recent[(recent.wick!=0)&(recent[label]!=0)]
        for key in FIXED+['base','full','prior']:
            scores=(g[key]==g[label]).groupby(g.decision_ms).mean()
            hourly.append(dict(label=label,rule=key,times=len(scores),hits=scores.sum()))
    out.mkdir()
    for key,data in [('winter',winter),('costs',costs),('paired',stats),('clock',hourly)]:
        pd.DataFrame(data).to_csv(out/(key+'.csv'),index=False)


if __name__=='__main__':
    analyze(Path(sys.argv[1]))

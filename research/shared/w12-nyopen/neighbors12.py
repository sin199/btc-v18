"""Post-score clock sensitivity and P&L decomposition. No new direction candidate."""
from clock12 import HERE,Path,sys,read,np,pd,VENUES,tape,interval
from revision12 import reconcile


def run(src,dest):
    assert __debug__ and not dest.exists()
    days = read(src/'days.csv.gz')
    alerts = read(src/'alerts.csv.gz')
    hourly,paired,returns = [],[],[]
    for k in VENUES:
        base = tape(k)
        for (p,v),x in days[days.venue==k].groupby(['period','variant']):
            if p in ('main','prior'):
                continue
            b = base if v=='archive' else reconcile(base,HERE/'revisions')
            key = dict(venue=k,period=p,variant=v)
            hits = {}
            for hour in range(3,18):
                j = x.i.to_numpy(int)+(hour-9)*12
                assert ((j+12)//288==j//288).all()
                valid = (b[j+2,5]>0)&(b[j+12,5]>0)
                g = 1e4*(b[j+12,4]/b[j+2,1]-1)
                if hour in (7,9,11):
                    np.testing.assert_allclose(np.where(valid,g,np.nan),x['g'+str(hour)],atol=1e-10)
                y = np.where(valid&x.weekday.to_numpy(),abs(g)>=50-1e-8,np.nan)
                hits[hour] = y
                hourly.append(dict(**key,hour=hour,n=np.isfinite(y).sum(),
                                   count=np.nansum(y),rate=np.nanmean(y)))
            ok = np.isfinite(hits[8]+hits[9]+hits[10])
            for name,ref in [('08:15',hits[8]),('10:15',hits[10]),('mean',(hits[8]+hits[10])/2)]:
                diff = np.where(ok,hits[9]-ref,np.nan)
                paired.append(dict(**key,ref=name,n=ok.sum(),center=hits[9][ok].mean(),
                                   other=ref[ok].mean(),gain=np.nanmean(diff),**interval(diff)))
            a = alerts[(alerts.venue==k)&(alerts.period==p)&(alerts.variant==v)&alerts.priced]
            for by,group in [('correct',a.correct==1),('large',a.gross.abs()>=50-1e-8)]:
                for flag in (True,False):
                    sub = a[group==flag]
                    returns.append(dict(**key,by=by,flag=flag,n=len(sub),priced=len(a),
                         correct=sub.correct.mean(),gross=sub.gross.mean(),net=sub.net_bp.mean(),
                         contribution=sub.gross.sum()/len(a)))
    dest.mkdir(parents=True)
    for name,rows in [('hourly',hourly),('paired',paired),('pnl',returns)]:
        pd.DataFrame(rows).to_csv(dest/(name+'.csv'),index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]),Path(sys.argv[2]))

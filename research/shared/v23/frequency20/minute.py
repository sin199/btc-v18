"""Secondary common-minute clock for all methods and both venues. Never fill a missing trade."""
from select20 import ROOT,OLD,WINDOWS,PERIODS,METHODS,DAY,read,np,pd,check,Path,sys
COUNT = 'right missing flat hit5 hit30 sustained three first_right first_wrong dual quiet fade5 trend5 trend60 long short'.split()


def records():
    frozen = read(ROOT/'locked/calls.csv.gz')
    ledger = read(OLD/'results/ledger.csv.gz')
    keys = ['t','venue','year','j','side','ready']
    f = ledger[keys+['delay']+COUNT].merge(frozen,on=keys,how='inner',validate='many_to_one')
    assert len(f)==2*len(frozen)==len(ledger) and not f.duplicated(['venue','t','delay']).any()
    f['stratum'] = (f.block-1)//3
    return f


def stats(x):
    return dict(n=len(x),**{k:x[k].sum() for k in COUNT},accuracy=x.right.mean())


def main(out):
    check('LOCK')
    a = records()
    summary,blocks,old = [],[],[]
    for (venue,delay),group in a.groupby(['venue','delay']):
        for period,ys in PERIODS.items():
            day_count = sum(WINDOWS[y][1] for y in ys)
            f = group[group.year.isin(ys)]
            g = f[f.ready]
            base = ['year','stratum','side']
            p = g.groupby(base).right.transform('mean')
            for side in [0,1,-1]:
                q = f[f.side==side] if side else f
                key = dict(venue=venue,delay=delay,period=period,side=side)
                for name in METHODS:
                    x = q[q[name]]
                    summary.append(dict(**key,method=name,days=day_count,**stats(x),
                                        monthly=len(x)*30/day_count if day_count>=30 else np.nan,
                                        silent=day_count-x.day.nunique(),raw=len(q),
                                        missed_right=q.right.sum()-x.right.sum(),
                                        missed_sustained=q.sustained.sum()-x.sustained.sum(),
                                        matched=p.loc[x.index].mean() if name!='raw' else np.nan))
                for name,flag in [('retained',q.f20&q.strict),('new',q.f20&~q.strict),
                                  ('omitted',~q.f20&q.strict)]:
                    old.append(dict(**key,group=name,**stats(q[flag])))
        for (year,block),q in group.groupby(['year','block']):
            start = pd.Timestamp(WINDOWS[year][0],tz='UTC')+pd.Timedelta(days=(block-1)*30)
            n = 7 if year==1222 else 30
            chosen = q[q.f20]
            blocks.append(dict(venue=venue,delay=delay,year=year,block=block,begin=str(start.date()),
                               days=n,n=len(chosen),long_n=(chosen.side==1).sum(),short_n=(chosen.side==-1).sum(),
                               active_days=chosen.day.nunique(),right=chosen.right.sum(),accuracy=chosen.right.mean()))
    out.mkdir(exist_ok=False)
    for name,rows in [('summary',summary),('blocks',blocks),('change',old)]:
        pd.DataFrame(rows).to_csv(out/(name+'.csv'),index=False)
    q = pd.DataFrame(summary)
    print(q.query("period=='main' and delay==89 and (side==0 or method=='f20')")[
        ['venue','side','method','n','right','accuracy','fade5','matched','missing','missed_sustained']].round(4).to_string(index=False))


if __name__=='__main__':
    main(Path(sys.argv[1]))

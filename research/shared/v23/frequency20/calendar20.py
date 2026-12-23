"""Frequency diagnostics for the main sample, with months that have no study gaps in Beijing."""
import calendar
from select20 import ROOT,WINDOWS,DAY,read,np,pd,check,Path,sys


def run(out):
    check('LOCK')
    q = read(ROOT/'locked/calls.csv.gz').query("year in [2024,2025] and f20")
    months,metrics,rolling = [],[],[]
    for k,f in q.groupby('venue'):
        x = pd.to_datetime(f.t+89000,unit='ms',utc=True).dt.tz_convert('Asia/Shanghai')
        for y in (2024,2025):
            group = f[f.year==y]
            for d in pd.date_range(str(y)+'-10-01',periods=11,freq='MS',tz='Asia/Shanghai'):
                end = d+pd.offsets.MonthBegin()
                assert d.tz_convert('UTC')>=pd.Timestamp(WINDOWS[y][0],tz='UTC')
                assert end.tz_convert('UTC')<=pd.Timestamp(WINDOWS[y][0],tz='UTC')+pd.Timedelta(days=360)-pd.Timedelta(hours=1)
                g = f.loc[(x>=d)&(x<end)]
                months.append(dict(venue=k,month_bj=d.strftime('%Y-%m'),days=calendar.monthrange(d.year,d.month)[1],
                                   n=len(g),long_n=sum(g.side==1),short_n=sum(g.side==-1)))
            start = pd.Timestamp(WINDOWS[y][0]).value//10**6//DAY
            a = np.bincount(group.day-start,minlength=360)
            assert max(a)<=2 and len(a)==360
            counts = np.convolve(a,np.ones(30,dtype=int),'valid')
            for i,n in enumerate(counts):
                rolling.append(dict(venue=k,year=y,start_date=str(pd.Timestamp((start+i)*DAY,unit='ms').date()),n=n))
            metrics.append(dict(venue=k,year=y,silent=sum(a==0),one=sum(a==1),two=sum(a==2),
                                longest_gap_hours=group.t.diff().max()/3600000,
                                rolling_min=min(counts),rolling_max=max(counts),rolling_ge20=sum(counts>=20)))
    out.mkdir(exist_ok=False)
    for name,rows in [('months',months),('rolling',rolling),('timing',metrics)]:
        t = pd.DataFrame(rows)
        t.to_csv(out/(name+'.csv'),index=False)
        if name!='timing':
            print(name,t.groupby('venue').n.agg(['size','mean','min','max','median',lambda a:sum(a>=20)]))
        else:
            print(t.to_string(index=False))


if __name__=='__main__':
    run(Path(sys.argv[1]))

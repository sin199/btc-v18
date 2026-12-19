"""Fixed historical local-time controls. No fitting or threshold search."""
from predict import H,sys,Path,pd,np,subprocess
from first import labels
from clock03 import net
F = 300000


def evaluate(b,j,r):
    sub = b[j-12:j+13]
    if np.isfinite(sub).all() and min(sub[:,5])>0:
        r['valid'] = True
    else:
        r['valid'] = False
    c = b[:,4]
    if np.isfinite(b[j-12:j+1]).all() and min(b[j-12:j+1,5])>0:
        r['side'] = int(np.sign(c[j-12]-c[j]))
    if not r['valid']:
        return r
    s = r['side']
    y = labels(b,np.array([j])).iloc[0]
    r.update(state=y.state,target=int(y.y),event=0,endpoint=0)
    for e in range(j+2,j+13):
        z = b[e-24:e+1]
        if not np.isfinite(z).all() or min(z[:,5])<=0:
            continue
        shocks = z[12:,4]/z[:-12,4]-1
        sign = int(np.sign(shocks[-1]))
        if abs(shocks[-1])<.01-1e-12 or (sign*shocks[:-1]>=.01-1e-12).any():
            continue
        if sign*(c[e]/c[j]-1)<.0075-1e-12 or sign*(c[e]/b[j+2,1]-1)<.005-1e-12:
            continue
        leg = labels(b,np.array([e-12])).iloc[0]
        if leg.y==sign and (e-12+leg.bar-j-1)*300>=615:
            r.update(event=sign,endpoint=int(b[e,0]))
            break
    if s:
        for lag in [0,5,10]:
            x,beyond = b[j+1+lag//5,1],c[j+12]
            r['right'+str(lag)] = int(s*(beyond-x)>0)
            for key,f,l in [('raw',0,0),('net',5,2),('stress',10,5)]:
                r[key+str(lag)] = net(x,beyond,s,f,l)
    return r


def main(out):
    if out.exists() or not __debug__:
        raise RuntimeError('Enable assertions, choose fresh output')
    subprocess.run(['sha256sum','--quiet','-c','ARCHIVE.sha256'],cwd=H,check=True)
    source = pd.read_csv(H/'archive/ny.csv.gz',float_precision='round_trip').set_index('t')
    rows = []
    for year in range(2020,2025):
        dates = pd.date_range(f'{year}-03-21 09:10',periods=270,tz='America/New_York')
        assert dates[-1].strftime('%m%d')=='1215'
        for stamp in dates:
            index = stamp.value//1000000 + F*np.arange(-37,24)
            b = source.reindex(index).reset_index().to_numpy()
            ok = np.isfinite(b).all(1)&(b[:,5]>0)&(b[:,3]>0)&(b[:,3]<=np.minimum(b[:,1],b[:,4]))&(b[:,2]>=np.maximum(b[:,1],b[:,4]))
            b[~ok,1:] = np.nan
            for j in [24,36,48]:
                r = dict(year=year,date=stamp.strftime('%Y-%m-%d'),hour=9+(j-36)//12,decision_ms=int(index[j]+F))
                rows.append(evaluate(b,j,r))
    book = pd.DataFrame(rows)
    book['paired_day'] = book.groupby('date').valid.transform('all')
    table = []
    for (year,hour),g in book[book.paired_day].groupby(['year','hour']):
        for s in [0,1,-1]:
            q = g[g.side!=0] if not s else g[g.side==s]
            actual = lambda key: g[key]!=0 if not s else g[key]==s
            right = lambda key: (actual(key)&(g[key]==g.side)).sum()
            table.append(dict(year=year,hour=hour,side=s,days=len(g),calls=len(q),
                fast=sum(q.state=='fast'),early=actual('target').sum(),early_right=right('target'),
                matched=actual('event').sum(),reversal=right('event'),trend=(actual('event')&(g.event==-g.side)).sum(),
                **{key:q[key].mean() for key in q if key.startswith(('raw','net','stress','right'))}))
    out.mkdir()
    book.to_csv(out/'days.csv',index=False)
    pd.DataFrame(table).to_csv(out/'summary.csv',index=False)


if __name__=='__main__':
    main(Path(sys.argv[1]))

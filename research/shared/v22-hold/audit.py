"""Independent scoring with clock-keyed minute lookups. Additional archival tests per CHECK.md."""
from pathlib import Path
from hashlib import sha256
import sys
from market import np,pd,T,M,F,N,D,CUT,END,ROOT,public,tape,read
from first import inputs
from hold import path,stats

HASH={'bn':'639586a15bfbdaac3d61df33378b1ff1c07a7383b62c48a5a8e0f45cbc2128a3',
      'okx':'fca37db4adb0b363b6690a53e55aaf477282362eb2ea8fa2ae57a234aac5164b'}


def check(raw,m):
    opens=pd.Series(m[:,0],index=T+np.arange(len(m))*M)
    closes=pd.Series(m[:,3],index=opens.index+M)
    issued=T+(raw.i.to_numpy(int)+1)*F
    delay=raw.delay.to_numpy(int)
    anchor=issued+delay*M
    x=np.where(delay==0,closes.reindex(issued).values,opens.reindex(anchor).values)
    np.testing.assert_allclose(x,raw.entry,rtol=0,atol=1e-8,equal_nan=True)
    s=raw.side.to_numpy()
    for h in [30,45,60]:
        y=closes.reindex(anchor+h*M).values
        val=1e4*s*(y-x)/x
        after=val-7*(1+y/x)-.001*s*(1-y/x)
        for name,arr in [('close',y),('bp',val),('dir',np.sign(val)),('net',after)]:
            np.testing.assert_allclose(arr,raw[name+str(h)],rtol=0,atol=1e-7,equal_nan=True)
    prices=np.column_stack([closes.reindex(anchor+h*M).values for h in range(30,61)])
    bp=1e4*s[:,None]*(prices-x[:,None])/x[:,None]
    np.testing.assert_allclose(bp.max(1),raw.peak,rtol=0,atol=1e-7,equal_nan=True)
    np.testing.assert_allclose(bp.min(1),raw.trough,rtol=0,atol=1e-7,equal_nan=True)
    if 'beijing' in raw.columns:
        stamp=pd.to_datetime(issued,unit='ms',utc=True).tz_convert('Asia/Shanghai')
        np.testing.assert_array_equal(stamp.strftime('%Y-%m-%d %H:%M'),raw.beijing)
        gap=(pd.to_datetime(raw.beijing)-pd.to_datetime(raw.source)).dt.total_seconds()
        np.testing.assert_array_equal(gap,300*(raw.version=='V17.1'))


def model_check(k,src,b,m,q):
    tab=read(src/(k+'-scores.csv.gz'))
    w=read(src/'weights.csv').query('venue==@k')
    a,names=inputs(b,m,q)['flow']
    full=np.isfinite(a).all(1)
    for stop in [CUT+1,CUT+8123,N-10]:
        sub=inputs(b[:stop],m[:5*stop],q[:5*stop])['flow'][0]
        np.testing.assert_allclose(sub[-120:],a[stop-120:stop],rtol=0,atol=1e-10,equal_nan=True)
    worst=0.
    for h in [30,60]:
        scores=np.full(END,np.nan)
        for day,params in w[w.h==h].groupby('day'):
            start=day*D
            assert names==list(params.feature)
            idx=np.arange((day-90)*D,start-13)
            e=(idx+1)*5+1
            assert (e+h).max()<start*5
            y=np.sign(m[e+h-1,3]-m[e,0])
            use=(y!=0)&full[idx]
            idx=idx[use]
            assert len(idx)==params.n.iloc[0] and idx[-1]==params['last'].iloc[0]
            rms=np.sqrt((a[idx]**2).mean(0))
            np.testing.assert_allclose(rms,params.rms,rtol=1e-9,atol=1e-10)
            tr=np.clip(a[idx]/rms,-5,5)
            coef=params.weight.values
            delta=(tr.T@(1/(1+np.exp(-tr@coef))-(y[use]>0))+1000*coef)/len(idx)
            worst=max(worst,float(np.max(abs(delta))))
            j=slice(start,min(END,start+30*D))
            scores[j]=1/(1+np.exp(-np.clip(a[j]/rms,-5,5)@coef))
        np.testing.assert_allclose(scores[tab.i],tab[f'score{h}'],rtol=0,atol=1e-10,equal_nan=True)
    np.testing.assert_array_equal(tab.signal,np.select([(tab.score30>=.55)&(tab.score60>=.55),
        (tab.score30<=.45)&(tab.score60<=.45)],[1,-1],0))
    assert worst<1e-5
    return worst


def run(archive,src,out):
    assert __debug__
    out.mkdir(parents=True)
    base=ROOT/'codex-b/versions/results'
    old=read(base/'decisions.csv.gz')
    folds=read(base/'splits.csv')
    assert (folds.train_last_end<folds.test_first).all()
    assert (folds.cal_last_end.dropna()<folds.dropna(subset=['cal_last_end']).test_first).all()
    logs,extra,detail=[],[],[]
    for k in ['bn','okx']:
        b,p,q,_,_=tape(k)
        m=np.vstack([p[:N*5],public(k,'swap',1)[:,1:5]])
        day=read(src/'day.csv').query('venue==@k')
        hist=read(src/'history.csv.gz').query('venue==@k')
        check(day,m)
        check(hist,m)
        worst=model_check(k,src,b,m,q)
        replay=archive/f'versions/v17/study/{k}-replay.csv'
        assert sha256(replay.read_bytes()).hexdigest()==HASH[k]
        all_rows=read(replay)
        recent=all_rows.query("part=='recent' and passDir")
        np.testing.assert_array_equal(recent.i.to_numpy()+1,hist[hist.method=='V17.1'].i)
        for period,frame in all_rows[all_rows.passDir].groupby('part'):
            np.testing.assert_array_equal(frame['at'],T+(frame.i+2)*F)
            j=frame.i.to_numpy(int)+1
            s=frame.s.to_numpy(int)
            moved=s*(m[5*(j+1)-1,3]-m[5*j-1,3])
            np.testing.assert_array_equal(np.sign(moved),np.sign(frame.move))
            for name,keep in [('pullback',moved<0),('continued',moved>=0),('all',np.ones(len(j),bool))]:
                a=path(m,j[keep],s[keep])
                check(a,m)
                extra.append(dict(venue=k,period=period,method='V17.1',part=name,**stats(a)))
                if name!='all':
                    detail.append(a.assign(venue=k,period=period,method='V17.1',part=name))
        for tag in ['R15x','R17x']:
            ref=old[(old.venue==k)&(old[tag]!=0)]
            a=path(m,ref.i,ref[tag])
            check(a,m)
            extra.append(dict(venue=k,period='recent',method=tag,part='all',**stats(a)))
            detail.append(a.assign(venue=k,period='recent',method=tag,part='all'))
        logs.append(dict(venue=k,daily=len(day),historical=len(hist),endpoints=(len(hist)+len(day))*3,
                         gradient=worst,models=20))
        print(logs[-1],flush=True)
    pd.DataFrame(extra).to_csv(out/'older.csv',index=False,float_format='%.12g')
    pd.DataFrame(logs).to_csv(out/'checks.csv',index=False,float_format='%.8g')
    pd.concat(detail).to_csv(out/'detail.csv',index=False,float_format='%.12g')


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))

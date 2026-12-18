"""Fixed W11 probability models. Feature construction does not receive targets."""
from pathlib import Path
import os
import sys
import subprocess
import tempfile

os.environ.update(OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1')
HERE = Path(__file__).resolve().parent
W10 = HERE.parent/'w10-launch'
sys.path.insert(0,str(W10))
from base10 import D,N,F,T,ROOT,W09,read,lag,roll,pd,np,inputs,VENUES
from launch import exposure
from sklearn.linear_model import LogisticRegression
from collect11 import START,check

YEARS = ('earlier','recent')
BANDS = dict(full=(95,365),prior=(95,275),main=(275,365),tail=(365,367))
BASE = ('Vol','Shape')
ACTIVE = ('Matched','Flow')
INTEREST = ('NoOI','OI')


def check_inputs():
    if not __debug__:
        raise RuntimeError('Do not disable assertions')
    for folder,manifest in [(ROOT,'CHECKSUMS'),(W09,'SHA256SUMS'),(W10,'INPUTS.sha256'),
                            (W10,'SHA256SUMS'),(HERE,'INPUTS.sha256')]:
        subprocess.run(['sha256sum','-c','--quiet',manifest],cwd=folder,check=True)


def datasets():
    check_inputs()
    early = read(HERE/'inputs/earlier.csv.gz')
    with tempfile.TemporaryDirectory() as temp:
        tape = Path(temp)/'flows.npz'
        subprocess.run([sys.executable,'-B',str(W09/'flows.py'),str(tape)],check=True)
        with np.load(tape) as z:
            for k in VENUES:
                b,buy,_ = inputs(k,z)
                recent = b[:367*D]
                prior = early[early.venue==k].drop(columns='venue').to_numpy()
                np.testing.assert_array_equal(prior[:,0],START+np.arange(N)*F)
                np.testing.assert_array_equal(recent[:,0],T+np.arange(N+2*D)*F)
                assert prior[-1,0]+F==recent[0,0]
                check(prior)
                check(recent[:,:7])
                yield k,'earlier',prior,None
                yield k,'recent',recent,buy[:len(recent)]


def variables(k,b,buy):
    t,o,h,l,c,v,q = b[:,:7].T
    r = np.log(c/lag(c))*1e4
    windows = (3,12,48,D,3*D)
    vol = {n:np.sqrt(roll(r*r,n)) for n in windows}
    rv = vol[12]
    cutoff = pd.Series(rv).shift(12).rolling(3*D).quantile(.25).to_numpy()
    quiet = rv<=cutoff
    assert np.isfinite(cutoff[5*D:]).all()
    phase = 2*np.pi*((t+F)%86400000)/86400000
    clock = [np.sin(phase),np.cos(phase),(((t+F)//86400000+3)%7>=5).astype(float)]
    a0 = [np.log(vol[n]+.1) for n in windows]+clock
    d0 = [roll(r,n,'sum')/(np.sqrt(n)*vol[n]+.1) for n in windows]
    compression = np.log((rv+.1)/(cutoff+.1))
    surge = np.log(np.maximum(roll(v,3)/lag(roll(v,48),3),1e-12))
    weighted = roll(q,12,'sum')/roll(v,12,'sum')
    premium = (c/weighted-1)*1e4/(rv+.1)
    aa = [quiet.astype(float),compression,surge,np.abs(premium),
          np.log((vol[3]+.1)/(lag(rv,3)+.1)),compression*surge,
          np.log(roll(v,12)/lag(roll(v,D),12)),np.abs(d0[1])]
    dd = [premium,d0[1]*compression,d0[0]*surge,d0[1]*quiet]
    for n in (1,3,12,48):
        top,bot = roll(h,n,'max'),roll(l,n,'min')
        width = np.maximum(.1,top-bot)
        start = lag(o,n-1)
        body = (c-start)/width
        wicks = (np.minimum(start,c)-bot)-(top-np.maximum(start,c))
        pos = (2*c-top-bot)/width
        relv = np.log(np.maximum(roll(v,n)/lag(roll(v,D),n),1e-12))
        signed = [pos,body,wicks/width]
        if n>=12:
            hi,lo = lag(top),lag(bot)
            sweep = (np.maximum(0,lo-l)*(c>=lo)-np.maximum(0,h-hi)*(c<=hi))/width
            signed.append(sweep)
        aa.extend([np.log(1+(top/bot-1)*1e4),relv,relv/(1+abs(body)),*[abs(x) for x in signed]])
        dd.extend(signed+[pos*relv,body*compression])
    out = {'Vol':(np.column_stack(a0),np.column_stack(d0)),
           'Shape':(np.column_stack(a0+aa),np.column_stack(d0+dd))}
    if buy is not None:
        # Lag every flow feature as a complete block, including price response.
        fa,fd = [],[]
        for n in (1,3,12):
            amount = roll(2*buy-v,n,'sum')
            total = roll(v,n,'sum')
            imb = amount/total
            cvd = (amount-lag(amount,n))/(total+lag(total,n))
            move = roll(r,n,'sum')/(np.sqrt(n)*rv+.1)
            pressure = [imb,cvd,imb/(1+abs(move)),imb*(move*imb<0)]
            fd.extend([lag(x) for x in pressure])
            fa.extend([lag(abs(x)) for x in pressure]+[lag(imb*move)])
        out['Matched'] = out['Shape']
        out['Flow'] = (np.column_stack(a0+aa+fa),np.column_stack(d0+dd+fd))
        oi = exposure(k,b)
        out['NoOI'] = out['Flow']
        out['OI'] = (np.column_stack(a0+aa+fa+oi+[abs(x) for x in oi]),
                     np.column_stack(d0+dd+fd+[z*m for z in oi for m in [d0[1],fd[0]]]))
    masks = {n:np.isfinite(a).all(1)&np.isfinite(d).all(1) for n,(a,d) in out.items()}
    for n in BASE:
        assert masks[n][5*D:].all()
    for name in masks:
        masks[name] &= (v>0)&(roll(v,3)>0)
    if buy is not None:
        masks['Matched'] = masks['Flow']
        masks['NoOI'] = masks['OI']
    return out,masks,quiet,rv,cutoff


def outcomes(b):
    g = np.full(len(b),np.nan)
    g[:-12] = np.where((b[2:-10,5]>0)&(b[12:,5]>0),1e4*(b[12:,4]/b[2:-10,1]-1),np.nan)
    a = np.where(np.isfinite(g),(abs(g)>=50-1e-8).astype(float),np.nan)
    d = .5+.5*np.sign(g)
    return g,a,d


def prob(x,y,tr,ix,signed):
    # A sign-symmetric design has zero center. RMS equals the standard
    # deviation of the signed observations together with their reflections.
    center = np.zeros(x.shape[1]) if signed else x[tr].mean(0)
    scale = np.maximum(np.sqrt(((x[tr]-center)**2).mean(0)),1e-9)
    z = lambda j:np.clip((x[j]-center)/scale,-5,5)
    target = y[tr]
    assert np.isfinite(target).all()
    if np.ptp(target)==0:
        return np.full(len(ix),.5 if signed else target[0])
    if signed:
        # For a zero change both signs receive equal weight at this point.
        zz = z(tr)
        train = np.vstack([zz,-zz,zz,-zz])
        yy = np.repeat([1,0,0,1],len(tr))
        w = np.r_[target,target,1-target,1-target]*.5
        take = w>0
        train,yy,w = train[take],yy[take],w[take]
    else:
        train,yy,w = z(tr),target.astype(int),None
    model = LogisticRegression(C=.01,fit_intercept=not signed,solver='lbfgs',max_iter=500,
                               tol=1e-9,random_state=191111)
    model.fit(train,yy,sample_weight=w)
    assert model.n_iter_[0]<500
    return model.predict_proba(z(ix))[:,1]


def fold(name,features,valid,a,d,day):
    lo,mid,hi = (day-90)*D,(day-30)*D,day*D
    tr = np.flatnonzero(valid[lo:mid-12]&np.isfinite(a[lo:mid-12]))+lo
    cal = np.flatnonzero(valid[mid:hi-12])+mid
    te = np.arange(hi,min((day+30)*D,(365*D if day<365 else len(d))-12))
    test = te[valid[te]]
    assert tr[-1]+12<mid and cal[-1]+12<hi and test[-1]+12<len(d)
    ix = np.r_[cal,test]
    pa = prob(features[0],a,tr,ix,False)
    pdirection = prob(features[1],d,tr,ix,True)
    cut = np.quantile(pa[:len(cal)],.98)
    table = pd.DataFrame(index=te,columns=['pa','pd'],dtype=float)
    table.loc[test] = np.column_stack([pa[len(cal):],pdirection[len(cal):]])
    table['cut'],table['mean'],table['day'] = cut,a[tr].mean(),day
    meta = dict(model=name,day=day,train_n=len(tr),last_train_target=tr[-1]+12,
                cal_start=mid,cal_n=len(cal),last_cal_target=cal[-1]+12,test_start=hi,
                available=len(test),grid=len(te),base=a[tr].mean(),cut=cut)
    return table,meta


def predict(k,year,b,buy):
    x,m,quiet,rv,cutoff = variables(k,b,buy)
    g,a,d = outcomes(b)
    series,logs = {},[]
    for name in x:
        parts = []
        for day in range(95,366,30):
            if day==365 and buy is None:
                continue
            if name in INTEREST and day not in (275,305,335):
                continue
            row,log = fold(name,x[name],m[name],a,d,day)
            parts.append(row)
            logs.append(dict(venue=k,year=year,**log))
        series[name] = pd.concat(parts)
    labels = pd.DataFrame(dict(g=g,a=a,d=d,quiet=quiet,rv=rv,q25=cutoff))
    return series,labels,logs

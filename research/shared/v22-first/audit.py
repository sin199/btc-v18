"""Independent integer-tick label checks and trained-model reconstruction from the frozen input tape."""
from pathlib import Path
import sys
from tape import np,pd,tape,read,START,LEFT,CUT,END,N,D,T,F
from first import first,inputs

CASES = {'y':(20,15,1),'near':(10,15,1),'far':(30,15,1),'quick':(20,5,1),
         'longer':(20,30,1),'instant':(20,15,0),'later':(20,15,5)}


def order(prices,ids,width,limit,wait):
    tick = np.rint(prices*10).astype(np.int64)
    np.testing.assert_allclose(tick/10,prices,atol=1e-8,rtol=0)
    start = (ids+1)*5+wait
    base = tick[start,0] if wait else tick[start-1,3]
    seek = start[:,None]+np.arange(limit)
    change = (tick[seek,2]-base[:,None])*10000
    lower = change<=-width*base[:,None]
    higher = (tick[seek,1]-base[:,None])*10000>=width*base[:,None]
    j = np.where(higher.any(1),higher.argmax(1),limit)
    k = np.where(lower.any(1),lower.argmax(1),limit)
    t = np.minimum(j,k)
    answer = np.sign(k-j)
    ambiguous = (j==k)&(j<limit)
    for a in np.flatnonzero(ambiguous):
        op = 10000*(tick[start[a]+t[a],0]-base[a])
        answer[a] = np.sign(op) if abs(op)>=width*base[a] else 2
    return answer,np.where(t==limit,0,t+1),base/10


def boundaries():
    p = np.full((32,4),100.)
    p[5] = [100,110,90,100]  # before the delayed anchor
    def test(row,code,n):
        p[6] = row
        y,t,*_ = first(p,20,15,1,count=1)
        assert (int(y[0]),int(t[0]))==(code,n)
    test([100,100,100,100],0,0)
    test([100,100.2,99.8,100],2,1)
    test([100,100.2,100,100],1,1)
    test([100,100,99.8,100],-1,1)
    p[7] = [99.7,101,99,100]
    test([100]*4,-1,2)
    p[7] = [100.3,101,99,100]
    test([100]*4,1,2)
    p[7] = 100
    p[21] = [100,101,100,100]
    test([100]*4,0,0)
    p[20] = [100,100,99,99]
    test([100]*4,-1,15)


def check(src,diag,out):
    assert __debug__
    boundaries()
    logs = []
    table = read(src/'main.csv')
    models = read(src/'models.csv')
    plans = read(src/'folds.csv')
    clocks = read(diag/'clocks.csv')
    for k in ['bn','okx']:
        b,m,q,d1,calls = tape(k)
        saved = read(src/f'{k}.csv.gz')
        ix = saved.i.to_numpy(int)
        np.testing.assert_array_equal(ix,np.arange(START,END))
        np.testing.assert_array_equal(saved['T'],T+(ix+1)*F)
        np.testing.assert_array_equal(saved.D1,d1[ix])
        np.testing.assert_array_equal(saved.alert,calls[ix])
        for key,args in CASES.items():
            y,t,a = order(m,ix,*args)
            np.testing.assert_array_equal(y,saved[key])
            if key=='y':
                np.testing.assert_array_equal(t,saved.minute)
                np.testing.assert_allclose(a,saved.anchor,rtol=0,atol=1e-8)
        allx = inputs(b,m,q)
        for stop in [LEFT+8,CUT+1,CUT+333,N+3,END-14]:
            x = inputs(b[:stop],m[:5*stop],q[:5*stop])
            for name in x:
                np.testing.assert_allclose(x[name][0][-100:],allx[name][0][stop-100:stop],
                                           rtol=0,atol=1e-11,equal_nan=True)
        truth = np.zeros(END,int)
        truth[ix] = saved.y
        # The feature and weight implementations are shared. Check training masks and
        # first-order optimality independently, then reconstruct every test prediction.
        largest = 0
        for key,(features,names) in allx.items():
            folds = plans.query('venue==@k and model==@key')
            scores = np.full(END,np.nan)
            for fold in folds.itertuples():
                day = fold.day
                weights = models.query('venue==@k and model==@key and day==@day')
                assert weights.feature.tolist()==names
                i = np.arange(END)
                tr = (i>=fold.start-90*D)&(i<fold.start-4)&(abs(truth)==1)&np.isfinite(features).all(1)
                assert tr.sum()==fold.train and np.flatnonzero(tr)[-1]==fold.last_train
                assert (fold.last_train+1)*5+16<fold.start*5
                xx = features[tr]
                rms = np.sqrt(np.mean(xx*xx,0))
                np.testing.assert_allclose(rms,weights.rms,atol=1e-10,rtol=1e-10)
                scale = lambda z: np.clip(z/rms,-5,5)
                w = weights.weight.to_numpy()
                z = scale(xx)
                gradient = w/.001+z.T@(1/(1+np.exp(-z@w))-(truth[tr]>0))
                err = np.max(abs(gradient))/len(xx)
                largest = max(largest,err)
                assert err<1e-5
                dest = slice(fold.start,fold.stop)
                scores[dest] = 1/(1+np.exp(-(scale(features[dest])@w)))
            np.testing.assert_allclose(scores[ix],saved[key+'_score'],equal_nan=True,atol=1e-10,rtol=0)
            if key=='flow':
                got = np.select([scores[ix]>=.55,scores[ix]<=.45],[1,-1])
                np.testing.assert_array_equal(got,saved.three)
        for line in table.query("venue==@k and period=='recent'").itertuples():
            if line.method not in ['D1','alert','three','flow','price','D1_same','price_same']:
                continue
            s = saved[line.method.split('_')[0]].to_numpy(int)
            take = (ix>=CUT)&(s==line.side if line.side else s!=0)
            if line.method.endswith('_same'):
                take &= saved.three.to_numpy()!=0
            verdict = saved.y.to_numpy()[take]
            assert (take.sum(),sum(verdict==s[take]),sum(verdict==-s[take]),sum(verdict==0),
                    sum(verdict==2))==(line.sent,line.correct,line.wrong,line.untouched,line.ambiguous)
        old = clocks.query("venue==@k and period=='year'").iloc[0]
        assert round(old.end55*(END-START))=={'bn':54648,'okx':54668}[k]
        logs.append(dict(venue=k,times=len(ix),verified_labels=len(ix)*len(CASES),
                         folds=len(plans[plans.venue==k]),max_gradient=largest,cutoffs=5))
        print(logs[-1],flush=True)
    out.mkdir(parents=True)
    pd.DataFrame(logs).to_csv(out/'checks.csv',index=False,float_format='%.8g')


if __name__=='__main__':
    check(*map(Path,sys.argv[1:]))

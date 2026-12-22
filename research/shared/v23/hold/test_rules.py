"""Small deterministic tests only. Market results use the real calendars."""
from forecast import features,constrain,np,pd,PRICE
from itertools import product


def check_budget():
    # Exhaust all six-alert sequences, including agreements and repeated blocked votes.
    for cases in product(((1,1),(1,-1),(-1,1),(-1,-1)),repeat=6):
        base,raw=map(np.array,zip(*cases))
        a=constrain(base,raw)
        np.testing.assert_array_equal(a[:,1],np.cumsum((a[:,0]-base)//2))
        assert max(abs(a[:,1]))<=1
        prev=np.r_[0,a[:-1,1]]
        np.testing.assert_array_equal(a[:,0]!=raw,np.abs(prev+(raw-base)//2)>1)
        np.testing.assert_array_equal(constrain(base[:3],raw[:3]),a[:3])
        changes=np.flatnonzero(a[:,0]!=base)
        assert len(changes)%2==abs(a[-1,1])
        if len(changes)%2:
            a[changes[-1],0]=base[changes[-1]]
        assert sum(a[:,0])==sum(base)


def check_clock():
    n=40
    x=pd.DataFrame(np.zeros((n,len(PRICE))),columns=PRICE)
    b=pd.DataFrame(dict(open=np.full(n,100.),close=np.full(n,99.)))
    q=np.tile([100.,50.],(n,1))
    q[20]=[100.,20.]
    b.loc[20,'close']=100.
    z=features(b,x,q)
    np.testing.assert_allclose(z['raw'][20:25,-2],[0,.2,.2,.2,0],atol=1e-12)
    np.testing.assert_allclose(z['slowraw'][20:25,-2],[0,0,.2,.2,.2],atol=1e-12)
    assert (z['raw'][20:25,-1]==0).all()
    # A price decline means the same pressure no longer satisfies the hold condition.
    b.loc[20,'close']=99.
    assert features(b,x,q)['raw'][21,-2]==0
    q[20,1]=80.
    np.testing.assert_allclose(features(b,x,q)['raw'][21,-1],.2,atol=1e-12)
    # Disturb the unavailable bar. Neither horizon may read it at T.
    ref=features(b,x,q)
    q[21:]=np.nan
    test=features(b,x,q)
    for key in ref:
        np.testing.assert_allclose(ref[key][:22],test[key][:22],equal_nan=True)
    assert np.isnan(test['raw'][22]).any() and np.isfinite(test['slowraw'][22]).all()


if __name__=='__main__':
    check_budget()
    check_clock()
    print('4096 budget sequences, concurrent response, lag and gap checks passed')

"""Single predeclared fit with a separate score-distribution window."""
import argparse
from predictor import np,pd,d1,d2,DAY,design,H,LAG,VERSION,SYMBOL,require,predict,raw_score
from pathlib import Path
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
import sklearn


def archive():
    root = d2.BASE
    a = root/'shared/w05-absorption/history/minutes.csv.gz'
    b = root/'okx-minute.npz'
    bars = d2.training_frame()
    df = pd.read_csv(a,float_precision='round_trip')
    require(len(df)==184*1440 and np.array_equal(df.t,d1.START+np.arange(len(df))*60000),
            'archive minute index')
    first=df[['trades','first','last','o','h','l','c','sats','buy_sats']].to_numpy(float)
    first[:,7:9]/=1e8
    last=np.load(b,allow_pickle=False)['a'][:,:,:9].reshape(-1,9)
    minutes=np.concatenate((first,last))
    n,start,end,o,h,l,c,v,take=minutes.T
    require(len(n)==len(bars)*5 and start[len(first)]==end[len(first)-1]+1,'archive join')
    ok=np.isfinite(minutes).all(1)&(n>0)&(end-start+1==n)&np.r_[True,start[1:]==end[:-1]+1]
    ok[:len(first)] &= df.consecutive.to_numpy()==1
    ok &= (o>0)&(l>0)&(l<=np.minimum(o,c))&(np.maximum(o,c)<=h)&(v>0)&(take>=0)&(take<=v)
    summary=np.column_stack([o[::5],h.reshape(-1,5).max(1),l.reshape(-1,5).min(1),
                             c[4::5],v.reshape(-1,5).sum(1)])
    match=np.isclose(summary,bars[['open','high','low','close','volume']].values,
                     atol=1e-6,rtol=1e-7).all(1)
    good=ok.reshape(-1,5).all(1)&match
    buy=pd.Series(take.reshape(-1,5).sum(1)).where(good)
    inputs={str(p.relative_to(root)):d1.digest(p) for p in [a,b,root/'okx.bin']}
    # If either source disagrees, do not trust even a seemingly valid minute
    # inside that five-minute bucket as the start or end of a training label.
    return bars,buy,o,ok & np.repeat(good,5),inputs


def export_trees(m):
    result=[]
    for (tree,) in m._predictors:
        nodes=[]
        for i,r in enumerate(tree.nodes):
            if r['is_leaf']:
                nodes.append([0,0.,i,i,float(r['value'])])
            else:
                nodes.append([int(r['feature_idx']),float(r['num_threshold']),
                              int(r['left']),int(r['right']),0.])
        result.append(nodes)
    return float(m._baseline_prediction[0,0]),result


def targets(minutes,ref,opens,ok,usable,stop):
    # The row opened at 5*i. Its close is at 5*(i+1). Both labels are one minute later.
    ix=np.arange(DAY,stop)
    entry=(ix+1)*5+1
    keep=entry+minutes<stop*5
    ix,entry=ix[keep],entry[keep]
    end=entry+minutes
    valid=ok[entry]&ok[end]&usable[ix]&(opens[end]!=opens[entry])
    ix,entry,end=ix[valid],entry[valid],end[valid]
    return ix,entry,end,((opens[end]-opens[entry])*ref[ix]>0).astype(int)


def fit(out):
    require(not out.exists(),'refuse overwrite')
    b,buy,o,ok,ids=archive()
    x,r=design(b,buy)
    stop=335*DAY
    m=x.values
    usable=np.isfinite(m).all(1)
    quant=np.flatnonzero(usable & (np.arange(len(b))>=stop))
    require(len(quant)>8000,'too few threshold rows')
    model=dict(version=VERSION,symbol=SYMBOL,cutoff=d1.CUTOFF,lag=LAG,inputs=ids,
               through=d1.START+stop*d1.STEP,features=list(x),sklearn=sklearn.__version__,
               invalid_flow_bars=b.t[buy.isna()].tolist(),threshold_n=len(quant),heads=[])
    for minutes in H:
        i,entry,end,y=targets(minutes,r.to_numpy(),o,ok,usable,stop)
        require(len(i)>90000 and i[-1]<stop and end[-1]<stop*5,'label boundary')
        z=m[i]
        mean=z.mean(0)
        scale=z.std(0).clip(min=1e-7)
        clf=LogisticRegression(C=.0005,solver='lbfgs',max_iter=500,tol=1e-9)
        clf.fit((z-mean)/scale,y)
        require(clf.n_iter_.max()<500,'optimization failed')
        tree=HistGradientBoostingClassifier(max_iter=80,max_depth=3,max_leaf_nodes=5,
                 min_samples_leaf=1400,l2_regularization=80,learning_rate=.04,max_bins=64,
                 early_stopping=False,random_state=23048).fit(z,y)
        coeff=clf.coef_[0]/scale
        initial,trees=export_trees(tree)
        head=dict(minutes=minutes,n=len(i),continued=int(y.sum()),first=int(b.t.iat[i[0]]),
                  last=int(b.t.iat[i[-1]]),end=int(d1.START+end[-1]*60000),
                  coef=coeff.tolist(),offset=float(clf.intercept_[0]-coeff@mean),
                  initial=initial,trees=trees)
        test=m[np.r_[i[::97],quant]]
        u,v,score=raw_score(test,head)
        np.testing.assert_allclose(u,clf.decision_function((test-mean)/scale),rtol=0,atol=1e-11)
        np.testing.assert_allclose(v,tree.decision_function(test),rtol=0,atol=1e-11)
        head['threshold']=float(np.quantile(abs(score[-len(quant):]),.90))
        require(head['threshold']>0,'zero threshold')
        model['heads'].append(head)
        print('trained',minutes,len(i),'end',head['end'],'threshold',head['threshold'],flush=True)
    for row in [quant[0],quant[-1]]:
        buf=b.iloc[row-DAY:row+1].reset_index(drop=True)
        audit=predict(buf,buy.iloc[row-24:row].to_list(),model)
        expect=[raw_score(m[row:row+1],head)[2][0] for head in model['heads']]
        np.testing.assert_allclose(audit['continuation_logits'],expect,rtol=0,atol=1e-9)
    d1.save(out,model)
    print('exports checked',len(model['features']),len(quant),model['invalid_flow_bars'],d1.digest(out))


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('out',type=Path)
    fit(ap.parse_args().out)

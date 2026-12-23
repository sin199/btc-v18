"""Supplemental nonlinear controls, preserving the linear test and its locked predictions."""
from clocks import ROOT,read,np,pd,oi,Path,verify,json,sys
from sklearn.ensemble import HistGradientBoostingClassifier
NEW = 'extent end_position fraction consecutive impulse last'.split()


def run(out):
    verify('LOCK','INDEX','DECISIONS')
    fit = read(ROOT/'frozen/fit.csv.gz')
    t = fit[fit.index_ok&fit.target.ne(0)]
    assert len(t)==7845
    q = read(ROOT/'frozen/decisions.csv')
    heads = {}
    for name,cols in [('tree_price',oi.PRICE),('tree_index',oi.PRICE+NEW)]:
        key = name+'_p'
        q[key] = np.nan
        for side in (1,-1):
            train = t[t.side==side]
            mask = q.index_ok&(q.side==side)
            model = HistGradientBoostingClassifier(loss='log_loss',learning_rate=.05,max_iter=80,
                      max_depth=3,max_leaf_nodes=8,min_samples_leaf=120,l2_regularization=10,
                      early_stopping=False,random_state=2321)
            model.fit(train[cols],train.target==1)
            assert model.n_iter_==80
            q.loc[mask,key] = model.predict_proba(q.loc[mask,cols])[:,1]
            def encode(node):
                if node['is_leaf']:
                    return [float(node['value'])]
                return [int(node['feature_idx']),float(node['num_threshold']),int(node['left']),int(node['right'])]
            trees = [[encode(z) for z in tree[0].nodes] for tree in model._predictors]
            heads[name+str(side)] = dict(cols=cols,n=len(train),intercept=model._baseline_prediction.item(),trees=trees)
        q[name] = np.where(q[key]<.5,-q.side,q.side)
    out.mkdir(exist_ok=False)
    (out/'trees.json').write_text(json.dumps(heads,allow_nan=False,sort_keys=True)+'\n')
    q.to_csv(out/'decisions.csv',index=False)
    g = q[q.price20&q.period.isin(['first','second'])]
    print('Supplemental direction changes:',sum(g.tree_price!=g.side),sum(g.tree_index!=g.side))


if __name__=='__main__':
    run(Path(sys.argv[1]))

"""Post hoc attribution, never an input to training or prediction."""
from freeze_risk import HERE,pin,read,np,pd,Path,sys
from sklearn.metrics import roc_auc_score


def attribution(f):
    for k,g in f.groupby('venue'):
        for side in [0,1,-1]:
            a = g if not side else g[g.side==side]
            for state,mask in [('both',a.direction&a.guard),('added',a.guard&~a.direction),
                               ('removed',a.direction&~a.guard),('neither',~a.direction&~a.guard)]:
                q = a[mask]
                yield dict(venue=k,side=side,group=state,n=len(q),known=int(q.complete.sum()),
                           right=int(q.correct89.sum()),large=int(q.large89.sum()),
                           mean_net=q.net89.mean(),caught=int(q.early89.sum()))


def separation(f):
    for k,g in f[f.complete&f.eligible].groupby('venue'):
        for side in [1,-1]:
            a = g[g.side==side]
            big = 200*(a.exit-a.entry89).abs()>=a.entry89
            for task,positives,keep in [('large_loss',a.large89,a.complete),
                                        ('either_large',big,a.complete),('loss_given_large',a.large89,big)]:
                for col in ['s_loss','rv']:
                    y = positives[keep].values
                    score = a.loc[keep,col].values
                    comparison = score[y,None]-score[~y][None,:]
                    if comparison.size:
                        auc = (np.sum(comparison>0)+.5*np.sum(comparison==0))/comparison.size
                        np.testing.assert_allclose(auc,roc_auc_score(y,score),rtol=0,atol=1e-12)
                    else:
                        auc = np.nan
                    yield dict(venue=k,side=side,task=task,metric=col,positive=int(y.sum()),
                               negative=int(sum(~y)),auc=auc)


if __name__=='__main__':
    pin('FORECAST','RESULTS')
    out = Path(sys.argv[1])
    ledger = read(HERE/'results/ledger.csv.gz')
    main = ledger[ledger.year<2026]
    pd.DataFrame(attribution(main)).to_csv(out/'changes.csv',index=False)
    pd.DataFrame(separation(main)).to_csv(out/'ranking.csv',index=False)

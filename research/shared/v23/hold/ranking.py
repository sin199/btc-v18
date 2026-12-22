"""Post hoc ranking diagnostic. No fitting and no selection of deployed thresholds."""
from venues import HERE,Path,sys,np,pd,verify
from scipy.stats import rankdata


def run(out):
    verify('DATA','PREDICTIONS','RESULTS')
    a=pd.read_csv(HERE/'results/alerts.csv.gz',float_precision='round_trip')
    rows=[]
    for (k,y,day),g in a.groupby(['venue','year','block']):
        for model,action in [('base','base'),('raw','main'),('slowraw','slow')]:
            v=g[model+'_up']-g[model+'_down']
            assert v.notna().all()
            active=g.eligible15.ne(0)
            u=v[g.eligible15==1].values
            d=v[g.eligible15==-1].values
            matrix=u[:,None]-d[None,:]
            hits=float(np.sum(matrix>0)+.5*np.sum(matrix==0))
            rank=rankdata(v[active])
            check=rank[g.loc[active,'eligible15'].eq(1)].sum()-len(u)*(len(u)+1)/2
            assert check==hits
            long=g[action].eq(1)
            rows.append(dict(venue=k,year=y,block=day,score=model,decision=action,n=len(g),
               issued_long=long.sum(),up=len(u),down=len(d),correct_up=sum(long&(g.eligible15==1)),
               correct_down=sum(~long&(g.eligible15==-1)),random_up=long.mean()*len(u),
               random_down=(1-long.mean())*len(d),ordered=hits,pairs=matrix.size,
               lag_flips=sum(g.main!=g.slow),active_lag_flips=sum((g.main!=g.slow)&active)))
    df=pd.DataFrame(rows)
    df.to_csv(out,mode='x',index=False)
    q=df[df.decision=='main'].groupby('year').sum(numeric_only=True)
    q['auc']=q.ordered/q.pairs
    print(q[['n','up','down','correct_up','random_up','correct_down','random_down','ordered','pairs',
             'auc','lag_flips','active_lag_flips']].round(3).to_string())


if __name__=='__main__':
    run(Path(sys.argv[1]))

"""Post hoc accounting. Separate forecast precision, directional recall and exposure bias."""
from gather import HERE,Path,sys,np,pd,D,verify


def run(out):
    verify('INPUTS','DATA','PREDICTIONS','RESULTS')
    g=pd.read_csv(HERE/'results/alerts.csv.gz')
    groups=pd.read_csv(HERE/'results/summary.csv')
    rows=[]
    for (k,y),s in g.groupby(['venue','year']):
        for scope,part in [('all',s),('disagree',s[s.disagree]),('agree',s[~s.disagree])]:
            a=part[part.eligible15!=0]
            for rule in ('main','match','lag10','always_flow','a1','short'):
                pred=a[rule]
                up=a.eligible15.eq(1)
                tp=int(sum(up&pred.eq(1)))
                tn=int(sum(~up&pred.eq(-1)))
                f=int(sum(pred==1))
                if scope=='all':
                    ref=groups[(groups.venue==k)&(groups.year==y)&(groups.rule==rule)].set_index('side')
                    assert (tp,tn,up.sum(),len(a)-up.sum())==(ref.hit.at[1],ref.hit.at[-1],
                           ref.possible.at[1],ref.possible.at[-1])
                if scope=='disagree':
                    assert pred.eq(a.original).sum()+pred.eq(a.a1).sum()==len(a)
                rows.append(dict(venue=k,year=y,scope=scope,rule=rule,n=len(part),eligible=len(a),
                    issued_long=sum(part[rule]==1),active_long=f,active_short=len(a)-f,
                    up=int(up.sum()),down=int((~up).sum()),correct_up=tp,correct_down=tn,
                    balanced=(tp/up.sum()+tn/(~up).sum())/2 if up.any() and not up.all() else np.nan))
    df=pd.DataFrame(rows)
    df.to_csv(out,index=False,mode='x')
    q=df[df.scope=='all'].groupby('rule').sum(numeric_only=True)
    q['balanced']=(q.correct_up/q.up+q.correct_down/q.down)/2
    print(q[['issued_long','active_long','up','down','correct_up','correct_down','balanced']].round(5))


if __name__=='__main__':
    run(Path(sys.argv[1]))

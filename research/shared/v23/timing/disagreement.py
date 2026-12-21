"""Descriptive direction breakdown at the already frozen chain timestamps."""
from source import HERE,Path,pd,sys,verify


def run(file):
    verify('RESULTS','CALLS')
    e=pd.read_csv(HERE/'results/events.csv.gz')
    q=e[e.chain!=0]
    rows=[]
    for (k,y,s,agree),g in q.groupby(['venue','year','chain',q.a1.eq(q.chain)]):
        ok=g.eligible15.ne(0)
        new=g.eligible15.eq(g.chain)
        old=g.eligible15.eq(g.a1)
        if agree:
            assert new.equals(old)
        else:
            assert (new|old).equals(ok) and not (new&old).any()
        rows.append(dict(venue=k,year=y,forecast=s,agree=agree,n=len(g),eligible=ok.sum(),
                         three_class=new.sum(),a1=old.sum(),unchanged_short=g.eligible15.eq(-1).sum()))
    df=pd.DataFrame(rows)
    assert df.n.sum()==len(q)
    summary=pd.read_csv(HERE/'results/summary.csv')
    for (k,y),a in df.groupby(['venue','year']):
        sub=summary[(summary.venue==k)&(summary.year==y)&(summary.side==0)&(summary.scope=='same')]
        hits=sub.set_index('rule').hit
        assert (a.three_class.sum(),a.a1.sum(),a.unchanged_short.sum())==(hits['all'],hits.a1,hits.short)
    df.to_csv(file,index=False,mode='x')
    print(df.groupby(['venue','year','agree']).sum().drop(columns='forecast'))


if __name__=='__main__':
    run(Path(sys.argv[1]))

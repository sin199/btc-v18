"""Descriptive only. Expected matches with unchanged fold counts."""
from first import require,pd,sys,Path,H,RULES,D


def main(out):
    require('FROZEN','RESULTS','CANDLES','MINUTE')
    assert not out.exists()
    book = pd.read_csv(H/'refined/review.csv')
    book['day'] = 95+(book.i//D-95)//30*30
    rows,clocks = [],[]
    for rule in RULES:
        for (v,t,d),g in book.groupby(['venue','start','day']):
            for s in [1,-1]:
                sent = g[rule]==s
                actual = g.target==s
                rows.append(dict(venue=v,start=t,day=d,side=s,rule=rule,n=len(g),sent=sent.sum(),
                        events=actual.sum(),right=(actual&sent).sum(),expected=sent.mean()*actual.sum()))
        for t,g in book[book.target!=0].groupby('start'):
            w = (g.target==g[rule]).groupby(g.decision_ms).mean()
            clocks.append(dict(start=t,rule=rule,times=len(w),hits=w.sum(),rate=w.mean()))
    out.mkdir()
    pd.DataFrame(rows).to_csv(out/'rates.csv',index=False)
    pd.DataFrame(clocks).to_csv(out/'clock.csv',index=False)


if __name__=='__main__':
    main(Path(sys.argv[1]))

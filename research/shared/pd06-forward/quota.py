"""Frequency controls. Only the cumulative quota policy is causal."""
from train06 import np,pd,Path,HERE,subprocess,argparse


def main(out):
    if not __debug__ or out.exists():
        raise RuntimeError('Use a fresh folder and assertions')
    subprocess.run(['sha256sum','-c','--quiet','RESULTS.sha256'],cwd=HERE,check=True)
    data = pd.read_csv(HERE/'results/review.csv')
    timing = pd.read_csv(HERE/'forecasts/calls.csv')
    data = data.merge(timing[['venue','start','i','fold']],on=['venue','start','i'],validate='1:1')
    from clock03 import tapes,settle
    groups,freq,audit = [],[],[]
    for venue,start,b in tapes():
        g = data[(data.venue==venue)&(data.start==start)].sort_values('i').copy()
        info = dict(venue=venue,start=start)
        balance = 0
        choices = []
        for row in g.itertuples():
            balance += int(row.split<0)
            short = row.forward<0 and balance>0
            balance -= int(short)
            choices.append(-1 if short else 1)
        g['limited'] = choices
        g['balance'] = (g.split<0).cumsum()-(g.limited<0).cumsum()
        assert (g.balance>=0).all() and g.balance.iloc[-1]==balance
        for fold,a in g.groupby('fold'):
            p = (a.forward<0).mean()
            freq.append(dict(**info,fold=fold,n=len(a),shorts=(a.forward<0).sum(),
                        down_expected=p*(a.target<0).sum(),up_expected=(1-p)*(a.target>0).sum(),
                        down_actual=((a.forward<0)&(a.target<0)).sum(),
                        up_actual=((a.forward>0)&(a.target>0)).sum()))
        for rule in ['split','forward','limited']:
            book = settle(b,dict(zip(g.i,g[rule])))
            book = book[book.delay_min==5]
            for s in [1,-1]:
                a = book[book.side==s]
                actual = g.target==s
                chosen = g[rule]==s
                old = g.split==s
                groups.append(dict(**info,rule=rule,side=s,n=len(a),events=actual.sum(),
                       early=(chosen&actual).sum(),missed=(~chosen&actual).sum(),
                       correct_new=(chosen&actual&~old).sum(),correct_lost=(old&actual&~chosen).sum(),
                       expiry=a.correct.mean(),net=a.bp7.mean()))
        audit.append(g[['venue','beijing','start','i','split','forward','limited','balance','target','state','old_side','first_side']])
    ledger = pd.concat(audit)
    old = ledger[ledger.old_side==-1]
    assert len(old)==23 and (old.split==-1).sum()==18
    out.mkdir(parents=True)
    pd.DataFrame(groups).to_csv(out/'summary.csv',index=False)
    pd.DataFrame(freq).to_csv(out/'frequency.csv',index=False)
    ledger.to_csv(out/'ledger.csv',index=False)
    old.to_csv(out/'old_down.csv',index=False)


if __name__=='__main__':
    p = argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    main(p.parse_args().out)

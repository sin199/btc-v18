"""Post-hoc error attribution at fixed alert times. No fits and no revised forecasts."""
import argparse
from pathlib import Path

from model_basis import HERE, RULES, verify, pd, np


def report(g):
    # Recover the attributable first direction from opposing constant controls.
    pivot=g.pivot(index=['year','t'],columns='rule',values='hit15')
    assert set(pivot)==set(RULES) and not pivot.isna().any().any()
    up,down=pivot['long'],pivot['short']
    assert not (up&down).any() and up.any() and down.any()
    actual=up.astype(int)-down.astype(int)
    for name,part in g.groupby('rule'):
        x=part.set_index(['year','t']).loc[pivot.index]
        np.testing.assert_array_equal(actual.ne(0),x.state15.eq('eligible'))
        np.testing.assert_array_equal(actual[actual!=0],x.side35[actual!=0])
        np.testing.assert_array_equal(pivot[name],x.side.eq(actual))
        skip=x.loc[actual==0,'state15'].value_counts()
        causes={k:int(skip.get(k,0)) for k in ['no25','late','no35','crossed','unclear']}
        assert sum(causes.values())+up.sum()+down.sum()==len(x)
        lu,sd=(int((pivot[name]&mask).sum()) for mask in [up,down])
        yield dict(rule=name,total=len(x),**causes,up=up.sum(),down=down.sum(),
                   long_calls=x.side.eq(1).sum(),short_calls=x.side.eq(-1).sum(),
                   correct_up=lu,correct_down=sd,miss_up=up.sum()-lu,miss_down=down.sum()-sd,
                   alert_hit=(lu+sd)/len(x),eligible_accuracy=(lu+sd)/(up.sum()+down.sum()),
                   up_recall=lu/up.sum(),down_recall=sd/down.sum(),
                   balanced=.5*(lu/up.sum()+sd/down.sum()))


def run(out):
    rows=[]
    for window,manifest,ledger in [
        ('primary','RESULTS.sha256','results/primary.csv.gz'),
        ('later','FOLLOW_RESULTS.sha256','forward90/results/ledger.csv.gz')
    ]:
        verify(manifest)
        data=pd.read_csv(HERE/ledger)
        for venue,g in data.groupby('venue'):
            for year,part in [('all',g),*g.groupby('year')]:
                rows.extend(dict(window=window,venue=venue,year=year,**r) for r in report(part))
    df=pd.DataFrame(rows)
    df.to_csv(out,mode='x',index=False)
    print(df.query("year=='all' and rule in ['v23','basis','price','hour']")[
        ['window','venue','rule','up','down','correct_up','correct_down','eligible_accuracy',
         'up_recall','down_recall','balanced']].round(4).to_string(index=False))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    run(p.parse_args().out)

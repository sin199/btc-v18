"""Bundle the read-only observer. No remote scripts, accounts or saved state."""
import json
import sys
from pathlib import Path
from prepare import HERE, pd, load, STEP, np, HORIZONS


def data():
    votes = pd.read_csv(HERE/'locked.csv.gz')
    events = pd.read_csv(HERE/'events.csv.gz')
    ledger = pd.read_csv(HERE/'results/ledger.csv.gz',low_memory=False)
    answer = {}
    for v in ('okx','bn'):
        answer[v] = {}
        for name in ('recent','extra'):
            f = votes[(votes.venue==v)&(votes.period==name)]
            b = load(v,name)
            first = b.t.searchsorted(f.t.min())
            cut = b.iloc[first-24:].reset_index(drop=True)
            close = cut.close.to_numpy()
            g = f[f.h==30]
            n = len(g)
            rows = []
            for h in HORIZONS:
                x = f[f.h==h]
                np.testing.assert_array_equal(x.t,cut.t.iloc[24:24+n])
                np.testing.assert_array_equal(x.started,g.started)
                vals = ledger[(ledger.period==name)&(ledger.venue==v)&(ledger.h==h)&(ledger.delay==0)]
                np.testing.assert_array_equal(x.t,vals.t)
                np.testing.assert_array_equal(x.g2,vals.g2)
                np.testing.assert_array_equal(x.t9,vals.t9)
                np.testing.assert_allclose(close[24:24+n],vals.entry,rtol=0,atol=1e-7)
                np.testing.assert_allclose(close[24+h//5:24+n+h//5],vals.exit_px,rtol=0,atol=1e-7)
                rows.append(x.g2.to_numpy())
            ev = events[(events.venue==v)&(events.period==name)].set_index('start')
            for t in g.started.unique():
                if t:
                    assert g[g.started==t].state.eq(ev.loc[t,'side']).all()
            answer[v][name] = dict(t=int(g.t.iat[0]),closes=close.tolist(),
                g2=np.column_stack(rows).tolist(), starts=g.started.tolist(),
                events=ev[['side','end','pivot','trigger','from','to','impulseAt']].to_dict('index'))
    rec = pd.read_csv(HERE/'results/receipts.csv')
    answer['shown'] = {}
    for stamp,x in rec.groupby('issued'):
        t = int(pd.Timestamp('2026-12-31 '+stamp[:5]+'+08:00').timestamp()*1000)
        assert list(x.h)==list(HORIZONS)
        assert x.g2_real.eq(1).all() and x.t9_hypothetical.eq(-1).all()
        info = answer['okx']['recent']
        i = (t-info['t'])//STEP
        assert info['g2'][i]==[1,1,1] and info['starts'][i]
        answer['shown'][t] = dict(stamp=stamp,entry=x.entry.iat[0],exits=x.exit_px.tolist())
    rates = pd.read_csv(HERE/'consensus.csv')
    for v in ('okx','bn'):
        tab = rates[(rates.venue==v)&(rates.delay==5)].set_index('side')
        answer[v]['rates'] = tab[['wrong','scored','all_wrong_pct']].to_dict('index')
    return answer


def build(path):
    page = (HERE/'observer.html.in').read_text()
    market = (HERE.parent/'supervised/live/market.mjs').read_text()
    trend = (HERE/'trend.mjs').read_text()
    for token,source in [('ARCHIVE',json.dumps(data(),separators=(',',':'),allow_nan=False)),
                         ('MARKET',market.replace('export ','')),
                         ('TRACKER',trend.replace('export ',''))]:
        assert page.count('/*'+token+'*/')==1 and '</script' not in source.lower()
        page = page.replace('/*'+token+'*/',source.rstrip())
    path.write_text(page)


if __name__=='__main__':
    build(Path(sys.argv[1]))

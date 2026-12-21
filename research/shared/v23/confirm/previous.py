"""Check direction persistence using the preceding closed candle at each original alert."""
import argparse
from pathlib import Path
from forecast import HERE, data, lock, rate, inputs, np, pd, STEP

def run(out):
    ledger = pd.read_csv(HERE/'results/ledger.csv',float_precision='round_trip')
    rows = []
    for (year,venue),g in ledger[ledger.rule=='first'].groupby(['year','venue']):
        b = data(year,venue)
        model = lock(year,venue)['V23']
        x = inputs(b)
        indices = g.i.to_numpy()-1
        assert np.array_equal(b.t.values[indices],g.t-STEP)
        ready = x.iloc[indices].notna().all(axis=1).values
        side = np.zeros(len(g),dtype=int)
        scores = rate(model,x.iloc[indices[ready]])/model['cuts']
        side[ready] = np.sign(scores[:,0]-scores[:,1]).astype(int)
        rows.append(g.assign(previous_side=side,confirm=g.side==side))
    decisions = pd.concat(rows)
    table = []
    for (year,venue),g in decisions.groupby(['year','venue']):
        for side in (0,1,-1):
            d = g if not side else g[g.side==side]
            sent=d[d.confirm]
            blocked=d[~d.confirm]
            old_waves = d[d.hit15].cluster.nunique()
            new_waves = sent[sent.hit15].cluster.nunique()
            table.append(dict(year=year,venue=venue,side=side,initial=len(d),sent=len(sent),
                              initial_hit=d.hit15.sum(),hit=sent.hit15.sum(),hit89=sent.hit89.sum(),
                              hit_rate=sent.hit15.mean(),oracle_direction_rate=sent.hit15.sum()/max(1,sent.state15.eq('eligible').sum()),
                              old_waves=old_waves,waves=new_waves,retention=new_waves/old_waves if old_waves else None,
                              correct_blocked=blocked.hit15.sum(),false_blocked=(~blocked.hit15).sum(),
                              fills=sent.fill.sum(),per_fill_net=sent.net.mean(),per_fill_funded=sent.funded.mean(),
                              per_original_net=sent.net.fillna(0).sum()/len(d)))
    out.mkdir(parents=True,exist_ok=False)
    decisions.to_csv(out/'calls.csv',index=False)
    result=pd.DataFrame(table)
    result.to_csv(out/'summary.csv',index=False)
    print(result.query('side==0')[['year','venue','initial','sent','initial_hit','hit','old_waves','waves','per_fill_net']].round(2).to_string(index=False))

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    run(p.parse_args().out)

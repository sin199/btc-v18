"""Post-score diagnosis. No new decisions. All path labels use future prices."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from score import HERE, inputs, save


def diagnose(dst):
    a = pd.read_csv(dst/'alerts.csv.gz')
    e = pd.read_csv(dst/'events.csv')
    n = pd.read_csv(dst/'native-detail.csv').query("model == 'Radar'")
    detail, stats, overlap = [], [], []
    for (period,venue), group in a.groupby(['period','venue']):
        c, _ = inputs(venue,period)
        waves = e[(e.period == period) & (e.venue == venue)].set_index('pivot')
        # Which legacy milestone hits were also early, with a pivot before the old hit?
        native = n[(n.period == period) & (n.venue == venue)]
        for (method,d), r in group.groupby(['method','delay']):
            tag = dict(period=period,venue=venue,method=method,delay=d)
            if method == 'Radar':
                b = r.merge(native, on=['period','venue','t'], validate='one_to_one')
                assert len(b)==len(r)==len(native) and b.side.eq(b.s).all()
                k = b[b.native_hit == 1]
                j = k[k.state == 'hit']
                overlap.append(dict(tag,alerts=len(r),prior_same=b.pre30_bp.gt(0).sum(),
                    legacy_hits=len(k),median_pre30=k.pre30_bp.median(),
                    legacy_and_early=len(j),pivot_after_legacy=(j['pivot']>j.launch_t).sum(),
                    legacy_and_follow=k.state.eq('follow').sum()))
            q = r[r.state == 'hit'].copy()
            if q.empty:
                continue
            q['base'] = waves.base.loc[q['pivot']].to_numpy()
            q['target'] = waves.target.loc[q['pivot']].to_numpy()
            q['pre_pivot_bp'] = 1e4*q.side*(q.base/q.entry-1)
            q['to_cross_bp'] = 1e4*q.side*(q.target/q.entry-1)
            prior = np.searchsorted(waves.index,q.arrival,side='right')-1
            q['previous_active'] = (prior>=0) & (q.arrival < waves.cross.to_numpy()[prior])
            q['mae_to_pivot_bp'] = [1e4*min(s*(c.loc[a:b].to_numpy()/px-1))
                for a,b,s,px in zip(q.arrival,q['pivot'],q.side,q.entry)]
            assert (q.mae_to_pivot_bp <= .000001).all()
            detail.append(q[['period','venue','method','delay','t','arrival','side','entry',
                'pivot','base','cross','target','lead','pre_pivot_bp','mae_to_pivot_bp',
                'to_cross_bp','previous_active','gross30','net30']])
            stats.append(dict(tag,early_hits=len(q),previous_active=q.previous_active.sum(),
                adverse_to_pivot=(q.pre_pivot_bp<0).sum(),median_to_pivot=q.pre_pivot_bp.median(),
                median_mae=q.mae_to_pivot_bp.median(),median_to_cross=q.to_cross_bp.median(),
                underwater_at_cross=(q.to_cross_bp<=0).sum(),correct30=q.gross30.gt(0).sum(),
                positive_net30=q.net30.gt(0).sum(),mean_net30=q.net30.mean()))
    save(pd.concat(detail),dst/'paths.csv.gz')
    save(pd.DataFrame(stats),dst/'paths-summary.csv')
    save(pd.DataFrame(overlap),dst/'overlap.csv')


if __name__ == '__main__':
    diagnose(HERE/'results' if len(sys.argv)==1 else Path(sys.argv[1]))

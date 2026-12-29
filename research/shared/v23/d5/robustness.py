"""Post-hoc sensitivity only. Leave thresholds, parameters and release decisions unchanged."""
import argparse
from pathlib import Path

from d5_model import D, STEP, HORIZONS, HERE, np, pd
from metrics import describe


def require(ok,message):
    if not ok:
        raise ValueError(message)


def intervals(day,block):
    # Direct indexing, independently of metrics.paired_intervals' count matrix.
    # Draw the same seed and reconstruct the paired hits in 250-draw chunks.
    n = len(day)
    rng = np.random.default_rng(2305)
    sample = []
    for _ in range(40):
        start = rng.integers(0,n,(250,(n+block-1)//block,1))
        index = ((start+np.arange(block))%n).reshape(250,-1)[:,:n]
        values = day[index].sum(axis=1)
        sample.extend(values[:,1]/values[:,0])
    return np.quantile(sample,[.025,.975])


def check(g,expected):
    require(len(g)==expected.n and g.t.is_monotonic_increasing and g.t.is_unique,'horizon clock')
    require((g.t>g.fit_end).all() and (g.t%STEP==0).all(),'training boundary')
    require(np.array_equal(np.sign(g.end-g.start),g.actual),'label')
    require(np.array_equal(np.where(g.score>0,1,-1),g.d5),'D5 decision')
    require(np.array_equal(np.abs(g.score)>=g.cut,g.strong),'strength')
    n,old,new = len(g),g.actual==g.d1,g.actual==g.d5
    require(old.sum()==expected.d1 and new.sum()==expected.d5 and
            (old & ~new).sum()==expected.broken and (new & ~old).sum()==expected.fixed,'paired totals')
    return np.column_stack((np.ones(n,dtype=int),new.astype(int)-old.astype(int)))


def process(folder,venue):
    phases,intervals_out,influence = [],[],[]
    published = pd.read_csv(HERE/'results'/venue/'summary.csv')
    for period,days in [('archive',365 if venue=='okx' else 180),('recent',11)]:
        table = pd.read_csv(folder/(period+'.csv.gz'),float_precision='round_trip')
        for h in HORIZONS:
            g = table[table.h==h].reset_index(drop=True)
            expected = published[(published.period==period)&(published.h==h)]
            all_rows = expected.loc[expected.group=='all'].iloc[0]
            values = check(g,all_rows)
            common = dict(venue=venue,period=period,h=h)
            # Every possible alignment on the five-minute grid, including the registered first one.
            shifts = ((g.t-g.t.iat[0])//STEP)%(h//5)
            total = 0
            for k in range(h//5):
                mask = shifts==k
                require(g.t[mask].diff().dropna().min()>=h*60000,'overlap')
                z = describe(g,mask)
                del z['coverage']
                if k==0:
                    ref = expected.loc[expected.group=='separate'].iloc[0]
                    require(all(ref[key]==z[key] for key in ('n','d1','d5','trend','fade')),
                            'first phase mismatch')
                total += z['n']
                phases.append(dict(**common,offset_min=5*k,**z))
            require(total==len(g),'lost phase')
            times = (g.t.to_numpy()-STEP)//(D*STEP)
            day = np.zeros((days,2),dtype=np.int64)
            np.add.at(day,times-times.min(),values)
            require((day[:,0]>0).all(),'unexpected empty day')
            primary = 7 if period=='archive' else 2
            for length in ([1,3,7,14,28] if period=='archive' else [1,2,3,5]):
                lo,hi = intervals(day,length)
                if length==primary:
                    np.testing.assert_allclose([lo,hi],[all_rows.delta_lo,all_rows.delta_hi],
                                               rtol=0,atol=5.1e-10)
                intervals_out.append(dict(**common,days_per_block=length,original=length==primary,
                                          low=lo,high=hi))
            for length in ([1,7,30] if period=='archive' else [1,2]):
                # Most and least favorable deletion of a consecutive period in the calendar.
                remove = np.lib.stride_tricks.sliding_window_view(day,length,axis=0).sum(axis=-1)
                kept = day.sum(axis=0)-remove
                delta = kept[:,1]/kept[:,0]
                for label,index in [('min',delta.argmin()),('max',delta.argmax())]:
                    influence.append(dict(**common,removed_days=length,extreme=label,
                                         first_open_ms=int(times.min()+index)*D*STEP,
                                         remaining=kept[index,0],net=kept[index,1],delta=delta[index]))
    return phases, intervals_out, influence


def run(root,out):
    out.mkdir(exist_ok=False,parents=True)
    frames = [process(root/k,k) for k in ('okx','bn')]
    for name,a,b in zip(('phases','blocks','deletion'),*frames,strict=True):
        data = pd.DataFrame(a+b)
        data.to_csv(out/(name+'.csv'),index=False,float_format='%.9f')
        if name=='phases':
            print(data.groupby(['venue','period','h']).delta.agg(
                  ['size',lambda s:sum(s>0),'min','max']).to_string())


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('replay_root',type=Path)
    p.add_argument('destination',type=Path)
    args = p.parse_args()
    run(args.replay_root,args.destination)

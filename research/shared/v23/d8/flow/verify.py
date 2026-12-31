from pathlib import Path
import json, gzip, itertools
import numpy as np
import pandas as pd
base=Path(__file__).resolve().parents[4]
flow=base/'shared/v23/d8/flow'
files=flow/'inputs'
locked=pd.read_csv(flow/'votes.csv.gz',float_precision='round_trip')
assert len(locked)==180390 and not locked.duplicated(['venue','t','h']).any()
assert (locked.g2.abs()==locked.f8.abs()).all()
assert np.array_equal(np.abs(locked.flow.fillna(locked.px))>=locked.cut,locked.strong)
assert np.array_equal(locked.flow.notna(),locked.flow_ok)
assert np.array_equal(np.where(locked.strong*locked.g2!=0,np.sign(locked.flow.fillna(locked.px)),locked.g2),locked.f8)
def history(v):
    fn='minute' if v=='bn' else 'okx-minute'
    obj=np.load(base/(fn+'.npz'))
    c=obj['c'] if v=='bn' else obj['a'][:,:,6]
    r='binance' if v=='bn' else v
    w=10 if v=='bn' else 9
    x=np.fromfile(base/(r+'.bin'),'<f8').reshape(-1,w)[-len(c):,:]
    np.testing.assert_array_equal(c[:,-1],x[:,4])
    t_min=x[:,0,None].astype(np.int64)+60000*np.arange(1,6)[None,:]
    return pd.Series(c.ravel(),index=t_min.ravel())
def recent(v):
    if v=='bn':
        raws=json.load(gzip.open(files/'bn-source.json.gz'))
        rows=[row for key,txt in raws.items() if '/klines?' in key for row in json.loads(txt)]
    else:
        rows=[row for name in (files/'okx-raw').glob('trade-*.json.gz') for row in json.load(gzip.open(name))['data'] if row[-1]=='1']
    s=pd.Series({int(row[0])+300000:float(row[4]) for row in rows}).sort_index()
    d=pd.read_csv(files/(v+'.csv.gz')).set_index('t')
    np.testing.assert_array_equal(s.loc[d.index],d.close)
    return s
for (v,period),df in locked.groupby(['venue','period']):
    price=(history if period=='90d' else recent)(v)
    stats = pd.read_csv(flow/"results"/"summary.csv")
    runs = pd.read_csv(flow/"results"/"triple.csv")
    for delay in ((0,2,5) if period=='90d' else (0,5)):
        y,wrong={},{}
        for h,sub in df.groupby('h'):
            t=sub.t.to_numpy()
            assert (np.diff(t)==300000).all()
            anchor=price.reindex(t+delay*60000).to_numpy()
            end=price.reindex(t+(delay+h)*60000).to_numpy()
            side=np.sign(end-anchor)
            active=(sub.g2.to_numpy()!=0) & np.isfinite(side)
            old=sub.g2.to_numpy()*side>0
            new=sub.f8.to_numpy()*side>0
            fixed=(~old&new).sum()
            broken=(old&~new).sum()
            wrong[h]=[active & ~old,active & ~new]
            rows=stats.query("venue==@v and period==@period and delay==@delay and h==@h").set_index("model")
            assert (active.sum(),old.sum(),new.sum(),fixed,broken)==(rows.at["f8","n"],rows.at["g2","hits"],rows.at["f8","hits"],rows.at["f8","fixed"],rows.at["f8","broken"])
        triple=np.all(np.asarray(list(wrong.values())),axis=0)
        r=runs.query("venue==@v and period==@period and delay==@delay").set_index("model")
        assert [sum(n for state,items in itertools.groupby(m) if state and (n:=len(list(items)))>=3) for m in triple]==[r.at["g2","rows3"],r.at["f8","rows3"]]
print("Matched 30 paired counts and 10 three-horizon streak comparisons from raw prices")

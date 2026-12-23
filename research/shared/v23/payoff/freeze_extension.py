"""Carry last locked payoff model into the seven previously archived days."""
import json
import sys
from pathlib import Path

from freeze_payoff import (HERE,WAVE,D,H,np,pd,GZIP,read,clocks,choose,portable,admit,pin)

EXT=HERE.parent/'delay-attribution'
sys.path.insert(0,str(EXT))
from frozen_day import markets, FIRST, EXT as SIX
from clocks_wave import inputs

DAY0=365*D


def setup(k):
    b,tape=markets(k)
    x=inputs(b)
    t=clocks(b,x)
    known=json.loads((HERE/'predictions/models'/f'{k}-2026-335.json').read_text())
    ok=np.isfinite(t.values).all(axis=1)
    indices=np.arange(DAY0,len(b)-H)
    rows=indices[ok[indices] & ((indices<FIRST-H)|(indices>=FIRST))]
    p=portable(known,t.values[rows])
    raw,side=choose(p,known['cuts'])
    worth=raw&(abs(p)>=16)&np.where(side>0,known['calibration'][0]['enabled'],known['calibration'][1]['enabled'])
    old=pd.concat([read(SIX/'forecasts/actions.csv'),read(EXT/'forecasts/actions.csv')],ignore_index=True)
    old=old[old.venue==k].set_index('j')
    assert old.index.isin(rows).all()
    is_old=np.isin(rows,old.index)
    keep=raw|is_old
    q=pd.DataFrame(dict(venue=k,year=2026,block=335,j=rows[keep],t=b.t.values[rows[keep]],
                    pred=p[keep],vote=side[keep],raw=raw[keep],economic=worth[keep],old=is_old[keep]))
    q['dual']=old.dual.reindex(q.j,fill_value=0).values
    return b,tape,q


def generate(out):
    pin('FORECASTS','RESULTS')
    older=read(HERE/'predictions/calls.csv.gz').query('year == 2026')
    rows=[]
    for k in ('okx','bn'):
        _,_,q=setup(k)
        hist=older[older.venue==k]
        extended=pd.concat([hist,q],ignore_index=True)
        assert extended.j.is_unique and extended.j.is_monotonic_increasing
        for rule in ('rank','worth','free'):
            wanted=extended.economic if rule=='worth' else extended.raw
            state=admit(extended.j,wanted,extended.old,2026,rule!='free')
            assert np.array_equal(state[:len(hist)],hist[rule])
            q[rule]=state[len(hist):]
        print(k,len(q),sum(q.old),sum(q['rank']=='sent'),sum(q.worth=='sent'),flush=True)
        rows.append(q)
    pd.concat(rows,ignore_index=True).to_csv(out,index=False,compression=GZIP)


if __name__=='__main__':
    generate(Path(sys.argv[1]))

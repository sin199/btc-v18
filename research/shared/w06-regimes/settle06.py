"""Settle the one frozen quarter-hour check. An absent input has no scored direction."""
import argparse
import json
from pathlib import Path
import subprocess

from feeds import clocks,candles,write,F
from inputs06 import HERE,np,pd,KEYS,read_csv,old


def settle(out,record):
    if not __debug__:
        raise RuntimeError('Enable assertions')
    subprocess.run(['sha256sum','-c','--quiet','SHADOW.sha256'],cwd=HERE,check=True)
    x = read_csv(HERE/'shadow/predictions.csv')
    stamp = json.loads((HERE/'shadow/times.json').read_text())
    assert x.expiry_ms.nunique()==1
    expiry = int(x.expiry_ms.min())
    start = expiry-3*F
    assert (x.decision_ms==start).all() and (x.entry_ms==start+F).all()
    assert stamp['finished_ms']<start+F and (x.ready|(x.action==0)).all()
    source = HERE/'expiry'
    if record:
        times = clocks()
        assert min(times.values())>=expiry
        data = pd.concat([candles(k,start,expiry,flow=False) for k in KEYS])
        source.mkdir()
        write(data,source/'bars.csv')
        (source/'times.json').write_text(json.dumps(times,indent=2)+'\n')
    assert min(json.loads((source/'times.json').read_text()).values())>=expiry
    bars = read_csv(source/'bars.csv')
    result = []
    for k in KEYS:
        z = bars[bars.venue==k]
        np.testing.assert_array_equal(z.t,np.arange(start,expiry,F))
        a,b = z.o.iloc[1],z.c.iloc[-1]
        for rec in x[x.venue==k].itertuples():
            s = int(rec.action)
            result.append(dict(venue=k,model=rec.model,ready=rec.ready,action=s,entry_reference=a,finish=b,
                market_from_decision=1e4*(b/rec.close-1),market_after_delay=1e4*(b/a-1),
                right=bool(s*(b-rec.close)>0) if s else None,net_bp=old.net(a,b,s) if s else None))
    answer = pd.DataFrame(result)
    write(answer,out)
    print(answer.to_string(index=False))


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--record',action='store_true')
    p.add_argument('--output',type=Path,required=True)
    args = p.parse_args()
    settle(args.output,args.record)

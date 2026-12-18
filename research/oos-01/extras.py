"""Build full-model extras from audited per-minute inputs and original-depth aggregates.

OKX minute arrays: count, first ID, last ID, O,H,L,C,BTC,buy BTC,large buy,large sell,other.
BN minute arrays: BTC,buy BTC,close. Depth fields are original archived aggregate
definitions (not a REST top-of-book substitution). Input records include availability
and immutable source SHA. This module validates arithmetic, not provenance.
"""
import argparse,json,csv,math,re
from pathlib import Path
import numpy as np
F=300000
def build(k,bars,inputs):
    b={int(r['t']):r for r in bars};valid={};out=[]
    for r in inputs:
        t=int(r['t']);a=np.asarray(r['minute'],float);bar=b.get(t)
        if not bar or t in valid or not re.fullmatch('[0-9a-f]{64}',r.get('source_sha','')):raise ValueError('input identity')
        if not np.isfinite(a).all():continue
        if k=='bn':
            if a.shape!=(5,3):raise ValueError('BN minute shape')
            v,buy,c=a.T;extra0=[]
            depth=r.get('depth')
            if depth is None:continue
            depth=np.asarray(depth,float)
            if depth.shape!=(8,) or not np.isfinite(depth).all() or (depth<=0).any():continue
            # [micro.bid,ask,bid1,ask1,depth.bid0,ask0,bid1,ask1]
            balances=(depth[::2]-depth[1::2])/(depth[::2]+depth[1::2])
            if not np.isclose(buy.sum(),float(bar['buy']),rtol=1e-7,atol=1e-6):continue
        else:
            if a.shape!=(5,12):raise ValueError('OKX minute shape')
            n,i0,i1,o,h,l,c,v,buy,lb,ls,other=a.T
            if (n<=0).any() or not np.equal(n,np.floor(n)).all() or not np.equal(i1-i0+1,n).all() or not np.equal(i1[:-1]+1,i0[1:]).all():continue
            if [o[0],h.max(),l.min(),c[-1]]!=[float(bar[z]) for z in ['o','h','l','c']]:continue
            if (lb<0).any() or (ls<0).any() or (lb>buy).any() or (ls>v-buy).any():continue
            extra0=[float((lb-ls).sum()/v.sum())]
        if (v<=0).any() or (buy<0).any() or (buy>v).any() or not np.isclose(v.sum(),float(bar['v']),rtol=1e-7,atol=1e-6) or c[-1]!=float(bar['c']):continue
        valid[t]=dict(v=v,buy=buy,c=c,at=int(r['available_ms']),extra0=extra0,
                      balances=balances if k=='bn' else None,depth=depth if k=='bn' else None,
                      first=int(i0[0]) if k=='okx' else None,last=int(i1[-1]) if k=='okx' else None)
    for t,z in sorted(valid.items()):
        ts=list(range(t-11*F,t+F,F))
        if any(u not in valid or u not in b for u in ts) or t-6*F not in b:continue
        q=[valid[u] for u in ts]
        if k=='okx' and any(x['last']+1!=y['first'] for x,y in zip(q,q[1:])):continue
        a=list(z['extra0'])
        if k=='bn':
            for x,y in zip(z['balances'],valid[t-3*F]['balances']):a.extend([float(x),float(x-y)])
            d=z['depth'];a.append(float(np.log(d[6]/d[4])-np.log(d[7]/d[5])))
        def flow(l):
            return float(sum((2*x['buy']-x['v']).sum() for x in l)/sum(x['v'].sum() for x in l))
        for n in [1,3,6]:
            f=flow(q[-n:]);prior=flow(q[-2*n:-n])
            a.extend([f,f-prior,10000*(float(b[t]['c'])/float(b[t-n*F]['c'])-1)/(abs(f)+.05)])
        early=2*z['buy'][:3].sum()/z['v'][:3].sum()-1;late=2*z['buy'][3:].sum()/z['v'][3:].sum()-1
        a.extend([float(late),float(early),float(late-early),float(10000*(z['c'][-1]/z['c'][2]-1))])
        out.append(dict(t=t,extra=a,available_ms=max(x['at'] for x in q),verified=True))
    return out
def main():
    p=argparse.ArgumentParser();p.add_argument('bars',type=Path);p.add_argument('minute',type=Path);p.add_argument('output',type=Path);p.add_argument('--venue',choices=['bn','okx'],required=True);a=p.parse_args()
    data=build(a.venue,list(csv.DictReader(a.bars.open())),json.loads(a.minute.read_text()))
    with a.output.open('x') as f:json.dump(data,f,allow_nan=False)
if __name__=='__main__':main()

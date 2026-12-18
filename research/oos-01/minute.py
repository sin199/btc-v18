"""Convert public packet minute/trade payloads into strict extras.py inputs.
BN depth values must come from a separately audited, original-definition source.
OKX recent trades are partial; only fully reconciled IDs/OHLC/volume are scored.
"""
import argparse,csv,hashlib,json
from pathlib import Path
from collections import defaultdict
from validate import rows
from extras import build
F=300000;M=60000
def main():
    p=argparse.ArgumentParser();p.add_argument('raw',type=Path);p.add_argument('bars',type=Path);p.add_argument('output',type=Path);p.add_argument('--venue',choices=['bn','okx'],required=True);p.add_argument('--depth',type=Path);a=p.parse_args()
    k=a.venue;observations={};depth={}
    if a.depth:
        for r in json.loads(a.depth.read_text()):depth[int(r['t'])]=r
    for path in sorted(a.raw.glob(k+'-*.json')):
        raw=path.read_bytes();packet=json.loads(raw);key='minute' if k=='bn' else 'trades';at=packet[key]['received_ms'];sha=hashlib.sha256(raw).hexdigest()
        if key not in packet:continue
        for r in rows(packet,key,k):
            if k=='bn':
                t=int(r[0])
                if int(r[6])!=t+M-1 or at<t+M:continue
                ident=t;val=[float(r[5]),float(r[9]),float(r[4])]
            else:
                if r['instId']!='BTC-USDT-SWAP' or r['side'] not in ('buy','sell'):raise ValueError('trade identity')
                ident=int(r['tradeId']);val=[int(r['ts']),float(r['px']),float(r['sz'])*.01,r['side']=='buy']
            if ident in observations and observations[ident][0]!=val:raise ValueError('conflicting minute/trade')
            if ident not in observations or at<observations[ident][1]:observations[ident]=(val,at,sha)
    groups=defaultdict(list)
    for ident,(val,at,sha) in sorted(observations.items()):
        t=ident if k=='bn' else val[0];groups[t//M*M].append((ident,val,at,sha))
    minutes={}
    for t,g in groups.items():
        if k=='bn':v=g[0][1]
        else:
            ids=[r[0] for r in g]
            if ids[-1]-ids[0]+1!=len(ids):continue
            pp=[r[1][1] for r in g];vol=[r[1][2] for r in g];buy=[r[1][3] for r in g]
            v=[len(g),ids[0],ids[-1],pp[0],max(pp),min(pp),pp[-1],sum(vol),sum(x for x,b in zip(vol,buy) if b),sum(x for x,b in zip(vol,buy) if b and x>=1),sum(x for x,b in zip(vol,buy) if not b and x>=1),0]
        minutes[t]=(v,max(x[2] for x in g),[x[3] for x in g])
    out=[]
    for t in sorted(minutes):
        if t%F or any(t+j*M not in minutes for j in range(5)):continue
        q=[minutes[t+j*M] for j in range(5)]
        if k=='bn' and t not in depth:continue
        r=dict(t=t,minute=[x[0] for x in q],available_ms=max(x[1] for x in q),source_sha=hashlib.sha256(''.join(s for x in q for s in x[2]).encode()).hexdigest())
        if k=='bn':
            d=depth[t];r['depth']=d['depth'];r['available_ms']=max(r['available_ms'],int(d['available_ms']))
            r['source_sha']=hashlib.sha256((r['source_sha']+d['source_sha']).encode()).hexdigest()
        out.append(r)
    with a.output.open('x') as f:json.dump(out,f,allow_nan=False)
if __name__=='__main__':main()

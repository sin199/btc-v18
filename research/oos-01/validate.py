"""Validate immutable public packets; emit earliest close-time observations, never fill gaps."""
import argparse,csv,json,math,hashlib
from pathlib import Path
F=300000
FIELDS='t o h l c v q buy index mark available_ms source_sha'.split()
def rows(packet,key,k):
    b=packet[key]['body']
    return b if k=='bn' else b['data']
def validated(packet,k):
    clock=packet['clock']; server=int(clock['body']['serverTime'] if k=='bn' else clock['body']['data'][0]['ts'])
    if abs(server-(clock['sent_ms']+clock['received_ms'])/2)>60000 or clock['received_ms']-clock['sent_ms']>6000:raise ValueError('clock')
    maps=[]
    for key in ['swap','index','mark']:
        m={}
        for r in rows(packet,key,k):
            t=int(r[0])
            if t%F:raise ValueError('alignment')
            if t+F>server:continue
            if k=='bn' and int(r[6])!=t+F-1 or k=='okx' and str(r[-1])!='1':continue
            if t in m:raise ValueError('duplicate candle')
            m[t]=r
        maps.append(m)
    available=max(packet[x]['received_ms'] for x in ['swap','index','mark'])
    for t,r in maps[0].items():
        if t not in maps[1] or t not in maps[2]:continue
        o,h,l,c=map(float,r[1:5]);v=float(r[5 if k=='bn' else 6]);q=float(r[7]);buy=float(r[9]) if k=='bn' else None
        idx,mark=(float(m[t][4]) for m in maps[1:])
        if not all(math.isfinite(x) and x>0 for x in [o,h,l,c,v,q,idx,mark]):raise ValueError('nonpositive')
        if not l<=min(o,c)<=max(o,c)<=h or not l-.01<=q/v<=h+.01:raise ValueError('OHLC/volume')
        if max(abs(c/idx-1),abs(c/mark-1))>=.05:raise ValueError('basis')
        if buy is not None and not 0<=buy<=v:raise ValueError('buy volume')
        yield dict(zip(FIELDS[:-1],[t,o,h,l,c,v,q,buy,idx,mark,available]))
def main():
    p=argparse.ArgumentParser();p.add_argument('raw',type=Path);p.add_argument('output',type=Path);p.add_argument('--venue',choices=['bn','okx'],required=True);a=p.parse_args()
    by={};errors=[]
    for path in sorted(a.raw.glob(a.venue+'-*.json')):
        try:
            raw=path.read_bytes();packet=json.loads(raw)
            for r in validated(packet,a.venue):
                r['source_sha']=hashlib.sha256(raw).hexdigest();t=r['t']
                if t in by and any(r[k]!=by[t][k] for k in FIELDS[1:10]):raise RuntimeError('conflicting final candles '+str(t))
                if t not in by or r['available_ms']<by[t]['available_ms']:by[t]=r
        except (ValueError,KeyError,TypeError,IndexError) as e:errors.append((path.name,str(e)))
    if not by:raise SystemExit('no valid observations')
    with a.output.open('x',newline='') as f:
        w=csv.DictWriter(f,FIELDS);w.writeheader();w.writerows(by[t] for t in sorted(by))
    print(json.dumps({'valid':len(by),'missing_internal':(max(by)-min(by))//F+1-len(by),'errors':errors}))
if __name__=='__main__':main()

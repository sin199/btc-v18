"""Raw public microstructure research; fail closed on partial trades.
These features are not equivalent to the original Binance depth aggregates.
"""
import argparse
from decimal import Decimal
from collections import defaultdict
from core import *
from collect import get,BN,OK
from data import load
M=60000
def capture(k,output):
    if k=='bn':
        spec=[('minute','/klines',dict(symbol='BTCUSDT',interval='1m',limit=60)),('depth','/depth',dict(symbol='BTCUSDT',limit=100))]
        base=BN
    else:
        # Bounded public REST window, often too short; never assume full tape.
        spec=[('trades','/market/trades',dict(instId='BTC-USDT-SWAP',limit=500)),('depth','/market/books',dict(instId='BTC-USDT-SWAP',sz=100))]
        base=OK
    output=Path(output);stamp=now();p={'venue':k,'responses':{},'errors':{}}
    for name,path,args in spec:
        try:p['responses'][name]=get(base,path,args)
        except Exception as e:p['errors'][name]={'type':type(e).__name__,'reason':str(e),'observed_ms':now()}
    dest=output/f'micro-{k}-{stamp}.json';put(dest,p);return dest
def bn_minute(packet,bar):
    response=packet['responses'].get('minute')
    if not response:return None
    t=bar['t'];got={}
    for r in response['body']:
        u=int(r[0])
        if not t<=u<t+F:continue
        if u%M or int(r[6])!=u+M-1 or response['received_ms']<u+M or u in got:return None
        got[u]=r
    if set(got)!=set(range(t,t+F,M)):return None
    r=[got[u] for u in sorted(got)]
    if [float(r[0][1]),max(float(x[2]) for x in r),min(float(x[3]) for x in r),float(r[-1][4])]!=[bar[z] for z in ('o','h','l','c')]:return None
    v=[Decimal(x[5]) for x in r];b=[Decimal(x[9]) for x in r]
    if any(x<=0 or not 0<=y<=x for x,y in zip(v,b)):return None
    if not math.isclose(float(sum(v)),bar['v'],rel_tol=1e-7,abs_tol=1e-6) or bar['buy'] is None or not math.isclose(float(sum(b)),bar['buy'],rel_tol=1e-7,abs_tol=1e-6):return None
    return [[float(x),float(y),float(z[4])] for x,y,z in zip(v,b,r)]
def okx_minutes(trades,bar):
    """Require contiguous IDs spanning both edges and OHLCV/turnover agreement.
    sz contract multiplier follows the original Tape (.01 BTC).
    """
    t=bar['t'];by={}
    for r in trades:
        i=int(r['tradeId']);need(r['instId']=='BTC-USDT-SWAP','wrong instrument')
        v=(int(r['ts']),Decimal(r['px']),Decimal(r['sz'])*Decimal('.01'),r['side'])
        need(v[1]>0 and v[2]>0 and v[3] in ('buy','sell'),'invalid trade')
        need(i not in by or by[i]==v,'conflicting trade ID');by[i]=v
    ordered=sorted(by.items())
    live=[(i,*r) for i,r in ordered if t<=r[0]<t+F]
    if not live:return None
    a,b=live[0][0],live[-1][0]
    if a-1 not in by or b+1 not in by or by[a-1][0]>=t or by[b+1][0]<t+F:return None
    if [r[0] for r in live]!=list(range(a,b+1)) or any(x[1]>y[1] for x,y in zip(live,live[1:])):return None
    prices=[r[2] for r in live];v=sum(r[3] for r in live);q=sum(r[2]*r[3] for r in live)
    if list(map(float,[prices[0],max(prices),min(prices),prices[-1]]))!=[bar[z] for z in ('o','h','l','c')]:return None
    if not math.isclose(float(v),bar['v'],rel_tol=1e-7,abs_tol=1e-6) or not math.isclose(float(q),bar['q'],rel_tol=1e-7,abs_tol=1e-5):return None
    out=[]
    for u in range(t,t+F,M):
        rr=[r for r in live if u<=r[1]<u+M]
        if not rr:return None
        p=[r[2] for r in rr];buy=sum(r[3] for r in rr if r[4]=='buy');lb=sum(r[3] for r in rr if r[4]=='buy' and r[3]>=1);ls=sum(r[3] for r in rr if r[4]=='sell' and r[3]>=1)
        out.append([len(rr),rr[0][0],rr[-1][0],*map(float,[p[0],max(p),min(p),p[-1],sum(r[3] for r in rr),buy,lb,ls]),0])
    return out
def attach(dataset,raw,output):
    _,bars,_=load(dataset);features={};quality={'packets':0,'accepted':0,'rejected':0,'errors':[]}
    for p in sorted(Path(raw).glob('micro-*.json')):
        packet=read(p);k=packet['venue'];quality['packets']+=1
        if packet['errors']:quality['errors'].append(dict(file=p.name,errors=packet['errors']))
        response=packet['responses'].get('minute' if k=='bn' else 'trades')
        if response is None:continue
        at=response['received_ms'];h=sha(p)
        for bar in bars:
            if bar['venue']!=k or not at-60*F<=bar['t'] or bar['t']+F>at:continue
            value=bn_minute(packet,bar) if k=='bn' else okx_minutes(response['body']['data'],bar)
            if value is None:quality['rejected']+=1;continue
            name='bn_minute_v1' if k=='bn' else 'okx_complete_minute_v1';key=(k,bar['t'],name)
            z=dict(venue=k,t=bar['t'],name=name,value=value,available_ms=max(at,bar['available_ms']),source_sha=h)
            if key in features:
                need(features[key]['value']==value,'conflicting validated features')
                if features[key]['available_ms']<=z['available_ms']:continue
            features[key]=z
    quality['accepted']=len(features);write_rows(output,[features[k] for k in sorted(features)]);return quality
def main():
    p=argparse.ArgumentParser(description=__doc__);s=p.add_subparsers(dest='cmd',required=True)
    a=s.add_parser('capture');a.add_argument('output',type=Path);a.add_argument('--venue',choices=VENUES,required=True)
    a=s.add_parser('attach');a.add_argument('dataset',type=Path);a.add_argument('raw',type=Path);a.add_argument('output',type=Path)
    a=p.parse_args()
    print(capture(a.venue,a.output) if a.cmd=='capture' else json.dumps(attach(a.dataset,a.raw,a.output),indent=2))
if __name__=='__main__':main()

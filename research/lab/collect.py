"""Public endpoints only. Single capture; externally repeat on each closed bar."""
import urllib.request,urllib.parse
from core import *
BN='https://fapi.binance.com/fapi/v1';OK='https://www.okx.com/api/v5'
def get(base,path,args):
    url=base+path+'?'+urllib.parse.urlencode(args);sent=now()
    with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'BTC-Lab-research/1'}),timeout=15) as r:
        body=json.load(r)
    need(not isinstance(body,dict) or body.get('code') in (None,'0'),'public API error')
    return dict(url=url,sent_ms=sent,received_ms=now(),body=body)
def capture(k,output):
    need(k in VENUES,'venue')
    if k=='bn':
        base=BN;spec=[('clock','/time',{}),('swap','/klines',dict(symbol='BTCUSDT',interval='5m',limit=10)),('index','/indexPriceKlines',dict(pair='BTCUSDT',interval='5m',limit=10)),('mark','/markPriceKlines',dict(symbol='BTCUSDT',interval='5m',limit=10)),('funding','/fundingRate',dict(symbol='BTCUSDT',limit=10))]
    else:
        base=OK;spec=[('clock','/public/time',{}),('swap','/market/candles',dict(instId='BTC-USDT-SWAP',bar='5m',limit=10)),('index','/market/index-candles',dict(instId='BTC-USDT',bar='5m',limit=10)),('mark','/market/mark-price-candles',dict(instId='BTC-USDT-SWAP',bar='5m',limit=10)),('funding','/public/funding-rate-history',dict(instId='BTC-USDT-SWAP',limit=10))]
    stamp=now();pack={'venue':k,'responses':{}}
    for name,path,args in spec:
        try:pack['responses'][name]=get(base,path,args)
        except Exception as e:
            pack['error']={'endpoint':path,'type':type(e).__name__,'message':str(e),'recorded_ms':now()}
            put(Path(output)/'failures'/f'{k}-{stamp}.json',pack)
            raise
    dest=Path(output)/f'{k}-{stamp}.json';put(dest,pack);return str(dest)
def normalize(packet,source_sha):
    k=packet['venue'];need(k in VENUES,'venue');p=packet['responses']
    def rows(name):
        b=p[name]['body'];return b if k=='bn' else b['data']
    clock=p['clock'];s=int(clock['body']['serverTime'] if k=='bn' else clock['body']['data'][0]['ts'])
    need(clock['received_ms']-clock['sent_ms']<=6000 and abs(s-(clock['received_ms']+clock['sent_ms'])/2)<=60000,'clock mismatch')
    maps=[]
    for key in ['swap','index','mark']:
        m={}
        for r in rows(key):
            t=int(r[0]);need(t%F==0,'unaligned candle')
            if t+F>s or (int(r[6])!=t+F-1 if k=='bn' else str(r[-1])!='1'):continue
            need(t not in m,'duplicate candle');m[t]=r
        maps.append(m)
    at=max(p[x]['received_ms'] for x in ('swap','index','mark'));out=[]
    for t,r in maps[0].items():
        if t not in maps[1] or t not in maps[2]:continue
        out.append(dict(venue=k,t=t,**dict(zip(('o','h','l','c'),map(float,r[1:5]))),v=float(r[5 if k=='bn' else 6]),q=float(r[7]),buy=float(r[9]) if k=='bn' else None,index=float(maps[1][t][4]),mark=float(maps[2][t][4]),available_ms=at,kind='observed',source_sha=source_sha))
    ff=[]
    for r in rows('funding'):
        t=int(r['fundingTime']);slot=round(t/(8*3600000))*8*3600000
        need(abs(t-slot)<=1000,'funding schedule changed')
        mark=float(r['markPrice']) if k=='bn' else next((x['mark'] for x in out if x['t']+F==slot),None)
        if mark and slot<=p['funding']['received_ms']:ff.append(dict(venue=k,t=slot,rate=float(r['fundingRate'] if k=='bn' else r['realizedRate']),mark=mark))
    return out,ff

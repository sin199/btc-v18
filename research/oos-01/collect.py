"""Read-only public REST collector: immutable response packets, no private endpoints."""
import argparse,json,time,urllib.request,urllib.parse
from pathlib import Path
F=300000
BN='https://fapi.binance.com/fapi/v1'
OK='https://www.okx.com/api/v5'
def get(base,path,query):
    url=base+path+'?'+urllib.parse.urlencode(query)
    sent=time.time_ns()//1000000
    with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'btc-oos-01-research'}),timeout=20) as r:
        body=json.load(r)
    if isinstance(body,dict) and body.get('code') not in (None,'0'):
        raise ValueError('API error: '+str(body.get('code')))
    return dict(url=url,sent_ms=sent,received_ms=time.time_ns()//1000000,body=body)
def capture(k):
    if k=='bn':
        req=[('clock','/time',{}),('swap','/klines',{'symbol':'BTCUSDT','interval':'5m','limit':3}),
             ('index','/indexPriceKlines',{'pair':'BTCUSDT','interval':'5m','limit':3}),
             ('mark','/markPriceKlines',{'symbol':'BTCUSDT','interval':'5m','limit':3}),
             ('minute','/klines',{'symbol':'BTCUSDT','interval':'1m','limit':20}),
             ('funding','/fundingRate',{'symbol':'BTCUSDT','limit':10})]
        base=BN
    else:
        base=OK
        req=[('clock','/public/time',{}),('swap','/market/candles',{'instId':'BTC-USDT-SWAP','bar':'5m','limit':3}),
             ('index','/market/index-candles',{'instId':'BTC-USDT','bar':'5m','limit':3}),
             ('mark','/market/mark-price-candles',{'instId':'BTC-USDT-SWAP','bar':'5m','limit':3}),
             ('trades','/market/trades',{'instId':'BTC-USDT-SWAP','limit':500}),
             ('funding','/public/funding-rate-history',{'instId':'BTC-USDT-SWAP','limit':10})]
    return {name:get(base,path,q) for name,path,q in req}
def main():
    p=argparse.ArgumentParser();p.add_argument('output',type=Path);p.add_argument('--venue',choices=['bn','okx'],required=True)
    a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True)
    packet=capture(a.venue)
    name=a.output/f'{a.venue}-{packet["clock"]["sent_ms"]}.json'
    with name.open('x') as f:json.dump(packet,f,separators=(',',':'),allow_nan=False)
    print(name)
if __name__=='__main__':main()

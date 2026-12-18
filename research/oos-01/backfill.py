"""Read-only price/index/mark warm-up backfill (not prospective predictions).
Actual retrieval time is preserved. Never backdates availability.
"""
import argparse,json,time
from pathlib import Path
from collect import get,BN,OK,F
START=1797379200000
def main():
    p=argparse.ArgumentParser();p.add_argument('output',type=Path);p.add_argument('--venue',choices=['bn','okx'],required=True);a=p.parse_args()
    k=a.venue;end=min(time.time_ns()//1000000//F*F,1797638400000);a.output.mkdir(parents=True,exist_ok=True)
    # Request windows of 100 bars; OKX after cursor is exclusive, filter in validator.
    for lo in range(START,end,100*F):
        hi=min(lo+100*F,end)
        if k=='bn':
            packet={'clock':get(BN,'/time',{})}
            for name,path,symbol in [('swap','/klines',{'symbol':'BTCUSDT'}),('mark','/markPriceKlines',{'symbol':'BTCUSDT'}),('index','/indexPriceKlines',{'pair':'BTCUSDT'})]:
                packet[name]=get(BN,path,dict(symbol,interval='5m',startTime=lo,endTime=hi-1,limit=100))
        else:
            packet={'clock':get(OK,'/public/time',{})}
            for name,path,inst in [('swap','/market/history-candles','BTC-USDT-SWAP'),('mark','/market/history-mark-price-candles','BTC-USDT-SWAP'),('index','/market/history-index-candles','BTC-USDT')]:
                packet[name]=get(OK,path,dict(instId=inst,bar='5m',after=hi,limit=100))
        with (a.output/f'{k}-warmup-{lo}-{packet["clock"]["sent_ms"]}.json').open('x') as f:json.dump(packet,f,allow_nan=False)
        time.sleep(.3)
if __name__=='__main__':main()

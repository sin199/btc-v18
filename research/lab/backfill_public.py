"""Limited public price history backfill, with actual retrieval time; no retrospective sealing."""
import argparse,time
from core import *
from collect import get,BN,OK
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('output',type=Path);p.add_argument('--venue',choices=VENUES,required=True);p.add_argument('--start',required=True);p.add_argument('--end',required=True);a=p.parse_args()
    start=instant(a.start);end=instant(a.end);need(start%F==end%F==0 and ARCHIVE_END<=start<end<=now()//F*F and end-start<=30*DAY,'bounded post-archive closed history only')
    k=a.venue
    for lo in range(start,end,100*F):
        hi=min(lo+100*F,end)
        if k=='bn':
            spec=[('clock','/time',{}),('swap','/klines',dict(symbol='BTCUSDT',interval='5m',startTime=lo,endTime=hi-1,limit=100)),('index','/indexPriceKlines',dict(pair='BTCUSDT',interval='5m',startTime=lo,endTime=hi-1,limit=100)),('mark','/markPriceKlines',dict(symbol='BTCUSDT',interval='5m',startTime=lo,endTime=hi-1,limit=100)),('funding','/fundingRate',dict(symbol='BTCUSDT',limit=10))]
            base=BN
        else:
            spec=[('clock','/public/time',{}),('swap','/market/history-candles',dict(instId='BTC-USDT-SWAP',bar='5m',after=hi,limit=100)),('index','/market/history-index-candles',dict(instId='BTC-USDT',bar='5m',after=hi,limit=100)),('mark','/market/history-mark-price-candles',dict(instId='BTC-USDT-SWAP',bar='5m',after=hi,limit=100)),('funding','/public/funding-rate-history',dict(instId='BTC-USDT-SWAP',limit=10))]
            base=OK
        pack={'venue':k,'responses':{n:get(base,path,q) for n,path,q in spec}}
        put(a.output/f'{k}-backfill-{lo}-{pack["responses"]["clock"]["sent_ms"]}.json',pack)
        time.sleep(.3)
if __name__=='__main__':main()

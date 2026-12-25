"""Check the original three OKX volume samples. No inference or trading."""
import argparse
import csv
from decimal import Decimal
import time
from study import feeds, require, model, HERE, d1


def raw(t):
    def page(**args):
        return feeds._fetch('okx','market/history-trades',instId=model.SYMBOL,limit=100,**args)[0]

    data=page(type=2,after=t+d1.STEP)
    first=int(data[0]['tradeId'])
    totals=dict(sell=Decimal(0),buy=Decimal(0))
    last,prev_time=first+1,t+d1.STEP
    for _ in range(150):
        for r in data:
            curr,at=int(r['tradeId']),int(r['ts'])
            require(r['instId']==model.SYMBOL and at<=prev_time and at<t+d1.STEP,'time')
            require(curr==last-1,'non-consecutive trades')
            if at<t:
                return last,first,totals
            last,prev_time=curr,at
            totals[r['side']]+=Decimal(r['sz'])
        time.sleep(.16)
        data=page(type=1,after=last)
    raise ValueError('incomplete page coverage')


def check(download):
    n=0
    with (HERE/'flow.csv').open() as f:
        for row in csv.DictReader(f):
            t=int(row['open_ms'])
            count=int(row['n'])
            a,b=int(row['first_id']),int(row['last_id'])
            require(b-a+1==count and t%d1.STEP==0,'interval')
            want={k:Decimal(row[k+'_contracts']) for k in ('sell','buy')}
            require(all(abs(v-Decimal(row['rubik_'+k]))<Decimal('.000001')
                        for k,v in want.items()),'side or size')
            if download:
                require(raw(t)==(a,b,want),'history differs')
            n+=count
    print(n,'transactions checked' if download else 'transactions in recorded aggregates')


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--download',action='store_true',help='fetch the public trade history again')
    check(p.parse_args().download)

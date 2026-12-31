"""Conservative directional outcome bound, not a reconstruction of any browser's issues.
Input is 100 closed 1m candles ending 18:12 Beijing, 2026-12-31.
"""
import csv
from datetime import datetime
from decimal import Decimal
import json
from pathlib import Path
import sys

here = Path(__file__).resolve().parent
def ms(value):
    return int(datetime.fromisoformat("2026-12-31T"+value+"+08:00").timestamp()*1000)

one=60000
votes=list(csv.DictReader((here/'votes.csv').open()))
out=csv.writer(sys.stdout,lineterminator='\n')
out.writerow(['venue','slot','minutes','hour_bp','limit_bp','min_start','max_start',
              'max_end','all_quotes_clear','always_lower'])
for venue in ['okx','bn']:
    raw=json.loads((here/(venue+'1m.json')).read_bytes())
    if venue=='okx':
        assert raw['code']=='0'
        raw=raw['data']
        assert all(r[8]=='1' for r in raw)
    else:
        assert all(r[6]==r[0]+one-1 for r in raw)
    candles={int(r[0]):list(map(Decimal,r[1:5])) for r in raw}
    assert len(raw)==100 and sorted(candles)==list(range(ms('16:32'),ms('18:12'),one))
    assert all(0<low<=min(o,c)<=max(o,c)<=high for o,high,low,c in candles.values())
    history=json.loads((here/(venue+'.json')).read_bytes())
    bars={int(r[0])+5*one:list(map(Decimal,r[1:5])) for r in history}
    sample=[r for r in votes if r['venue']==venue and ms('16:50')<=int(r['t'])<=ms('17:10')]
    assert len(sample)==15
    for r in sample:
        t,h=int(r['t']),int(r['h'])
        assert int(r['g2'])==1
        def extremes(at):
            # 90 s display window plus up to 15 s for the first trade after the target.
            pair=candles[at],candles[at+one]
            return min(x[2] for x in pair),max(x[1] for x in pair)
        low,high=extremes(t)
        _,maximum=extremes(t+h*one)
        ranges=[(bars[k][1]-bars[k][2])/bars[k][3] for k in range(t-55*one,t+one,5*one)]
        limit=min(45,max(15,round(sum(ranges)*10000/12,1)))
        clears=(low/bars[t][3]-1)*10000 > -limit+Decimal('1e-8')
        out.writerow([venue,r['beijing'],h,r['hourBp'],limit,low,high,maximum,int(clears),int(maximum<low)])

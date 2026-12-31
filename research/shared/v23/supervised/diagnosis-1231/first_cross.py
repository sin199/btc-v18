"""Counterfactual first crossing of the initial levels, never a paper trade.
Run offline with: python3 -B first_cross.py
"""
from receipts import ROOT, ms, bj, samples, Decimal, hashlib, json
raw=(ROOT/'raw/minutes.json').read_bytes()
assert hashlib.sha256(raw).hexdigest()==json.loads((ROOT/'manifest.json').read_text())['minutes'][1]
candles=sorted((int(row[0]),Decimal(row[2]),Decimal(row[3]),Decimal(row[4]))
               for row in json.loads(raw)['data'] if row[-1]=='1')
assert all(b[0]-a[0]==60000 for a,b in zip(candles,candles[1:]))
for label,_,price,stop in samples:
    t=ms(label)
    slot=t//300000*300000
    sl=Decimal(stop)
    tp1=Decimal(price)*2-sl
    bars=[x for x in candles if slot<=x[0] and x[0]+60000<=t+30*60000]
    assert len(bars)==30 and bars[0][0]==slot
    minute,high,low,close=next(x for x in bars if x[1]>=tp1 or x[2]<=sl)
    assert minute>=slot+300000 and high<tp1 and low<=sl
    print(label,'first minute crossing the original lower level after expiry',bj(minute),'low',low,'guard',sl,'1R',tp1)

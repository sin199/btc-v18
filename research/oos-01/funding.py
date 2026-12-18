"""Extract actually settled rates and settlement marks from captured public packets."""
import argparse,csv,json,math
from pathlib import Path
from validate import rows
def main():
    p=argparse.ArgumentParser();p.add_argument('raw',type=Path);p.add_argument('bars',type=Path);p.add_argument('output',type=Path);p.add_argument('--venue',choices=['bn','okx'],required=True);a=p.parse_args()
    mark={int(r['t'])+300000:float(r['mark']) for r in csv.DictReader(a.bars.open())}
    table={}
    for path in sorted(a.raw.glob(a.venue+'-*.json')):
        p=json.loads(path.read_text())
        if 'funding' not in p:continue
        for r in rows(p,'funding',a.venue):
            t=int(r['fundingTime']);slot=round(t/28800000)*28800000
            if abs(t-slot)>1000:raise ValueError('unexpected funding schedule; review manually')
            rate=float(r['fundingRate'] if a.venue=='bn' else r['realizedRate'])
            m=float(r['markPrice']) if a.venue=='bn' else mark.get(slot)
            if m is None or slot>p['funding']['received_ms']:continue
            if not math.isfinite(rate) or not math.isfinite(m) or m<=0:raise ValueError('invalid funding')
            if slot in table and table[slot]!=(rate,m):raise ValueError('conflicting funding')
            table[slot]=(rate,m)
    with a.output.open('x',newline='') as f:
        w=csv.writer(f);w.writerow(['ts_ms','rate','mark']);w.writerows([t,*table[t]] for t in sorted(table))
if __name__=='__main__':main()

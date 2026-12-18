"""Operational data readiness: closed UTC day; no performance or trading decision."""
import argparse
from core import *
from data import load
def check(rows,start,end,clock=now):
    need(start%DAY==end%DAY==0 and end-start>=DAY and end<=clock(),'completed full UTC days required')
    n=(end-start)//F;by={(r['venue'],r['t']):r for r in rows};result={}
    for k in VENUES:
        present=0;timely=0
        for t in range(start,end,F):
            r=by.get((k,t))
            if r is None or r['kind']!='observed':continue
            present+=1;timely+=r['available_ms']<=t+F+60000
        result[k]=dict(expected=n,present=present,timely=timely,coverage=present/n,timely_rate=timely/n,passed=timely/n>=.999)
    return dict(start=start,end=end,venues=result,passed=all(x['passed'] for x in result.values()))
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('dataset',type=Path);p.add_argument('--start',required=True);p.add_argument('--end',required=True);a=p.parse_args()
    m,rows,_=load(a.dataset);print(json.dumps(dict(dataset_id=m['dataset_id'],**check(rows,instant(a.start),instant(a.end))),indent=2))

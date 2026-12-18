"""One public-only shared capture cycle. No daemon, no order, no model selection.
Run externally after UTC 5-minute close; capture failure is retained.
"""
import argparse,concurrent.futures
from core import *
import collect,data
def cycle(raw,output):
    raw=Path(raw);stamp=now();errors={};paths={}
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        jobs={pool.submit(collect.capture,k,raw):k for k in VENUES}
        for job in concurrent.futures.as_completed(jobs):
            k=jobs[job]
            try:paths[k]=job.result()
            except Exception as e:errors[k]=str(e)
    quality={'started_ms':stamp,'finished_ms':now(),'packets':paths,'errors':errors,'status':'INCOMPLETE'}
    t=stamp//F*F-F
    try:
        m=data.from_packets(raw,output);_,rows,_=data.load(output)
        quality['dataset_id']=m['dataset_id']
        quality['latest_closed_t']=t
        quality['timely']={k:any(r['venue']==k and r['t']==t and r['available_ms']<=t+F+60000 for r in rows) for k in VENUES}
        if not errors and all(quality['timely'].values()):quality['status']='BOTH_VENUES_TIMELY'
    except Exception as e:quality['normalization_error']=str(e)
    put(raw/'cycles'/f'{stamp}.json',quality)
    return quality
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('raw',type=Path);p.add_argument('output',type=Path);a=p.parse_args()
    print(json.dumps(cycle(a.raw,a.output),indent=2))

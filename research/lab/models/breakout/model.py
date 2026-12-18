"""Independent fixed, untuned research rule: 12-bar range breakout + relative volume."""
import json,sys,statistics
F=300000
for line in sys.stdin:
    q=json.loads(line);h=q['history'][q['venue']][-25:]
    if len(h)!=25 or any(b['t']-a['t']!=F for a,b in zip(h,h[1:])):
        print(json.dumps(dict(side=0,status='missing',reason='gap / warmup')),flush=True);continue
    x=h[-1];prev=h[-13:-1];vol=statistics.median(b['v'] for b in h[:-1])
    # Two fixed preconditions. No tuning against the archive.
    s=1 if x['c']>max(b['h'] for b in prev) else -1 if x['c']<min(b['l'] for b in prev) else 0
    r=x['v']/vol
    print(json.dumps(dict(side=s if r>=2 else 0,status='ready',score=r)),flush=True)

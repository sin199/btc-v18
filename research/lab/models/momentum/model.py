"""Example only: freely replace the algorithm. Standard input/output protocol."""
import json,sys
for line in sys.stdin:
    q=json.loads(line);h=q['history'][q['venue']]
    if len(h)<13 or any(y['t']-x['t']!=300000 for x,y in zip(h[-13:],h[-12:])):
        print(json.dumps({'side':0,'status':'missing','reason':'warmup/gap'}),flush=True);continue
    m=h[-1]['c']/h[-13]['c']-1
    # illustrative threshold fixed in this example, not tuned or endorsed
    print(json.dumps(dict(status='ready',side=(1 if m>=.003 else -1 if m<=-.003 else 0),score=abs(m))),flush=True)

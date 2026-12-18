"""Independent checker against original score.py plus independent V17 labels."""
import argparse,json,sys,csv,math
from pathlib import Path
import numpy as np
import pandas as pd
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import score
F=300000
def check(barsfile,resultfile):
    result=json.loads(resultfile.read_text());f=json.loads((HERE/'freeze.json').read_text())
    rows=list(csv.DictReader(barsfile.open()));t=np.array([int(x['t']) for x in rows])
    # No interpolation. Independent checker fails closed if the tape is not contiguous.
    assert len(t)>24 and np.all(np.diff(t)==F)
    b=np.array([[int(r['t']),*[float(r[x]) for x in ['o','h','l','c','v','q','index','mark']]] for r in rows])
    z=int(t[0]);lo=f['start_ms']+12*F;hi=f['end_ms']-12*F
    score.A=0;score.N=len(b)
    ev=score.events(b)
    ev=ev[(ev.t-F>=lo)&(ev.t-F<hi)].reset_index(drop=True)
    for name,alerts in result['alerts'].items():
        i=np.array([(a['t']-z)//F for a in alerts],int);s=np.array([a['side'] for a in alerts],int)
        assert all(b[j,0]==a['t'] for j,a in zip(i,alerts))
        if len(i):
            g=score.ledger(b,i,s);e=score.pairing(b,ev,g)
            assert np.array_equal(g.hit,[a['hit'] is not None for a in alerts])
            assert np.array_equal(g.right,[a['right'] for a in alerts])
            for j,a in enumerate(alerts):
                x,y=g.entry.iloc[j],g.end.iloc[j];d=s[j]
                entry=x*(1+d*.0002);finish=y*(1-d*.0002)
                cost=5*(entry+finish)/x
                assert abs(a['net']-(10000*d*(finish-entry)/x-cost))<1e-8
                if a['hit'] is not None:assert int(g.hitT.iloc[j])-F==a['hit']
        else:e=ev
        assert list(ev.t-F)==[a['t'] for a in result['events'][name]]
        assert result['summary'][name]['events']==len(ev)
    for r in result['risk_rows']:
        i=(r['t']-z)//F
        assert r['hit']==bool((r['side']*(b[i+1:i+6,4]-r['limit'])<=0).any())
        assert r['right']==bool(r['side']*(b[i+5,4]-r['reference'])>0)
        base=f['models'][result['venue']]['risk_base_log_odds']
        assert abs(r['p']-1/(1+math.exp(-(base+r['danger']))))<1e-12
    print('PASS independent event, match, fee and risk labels')
def main():
    p=argparse.ArgumentParser();p.add_argument('bars',type=Path);p.add_argument('result',type=Path);a=p.parse_args();check(a.bars,a.result)
if __name__=='__main__':main()

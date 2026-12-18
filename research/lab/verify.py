"""Independent checker using original V18 score.py for event/one-to-one/price labels.
Fails closed on missing price tape (no interpolation); handles both archive and OOS.
"""
import argparse,sys
from pathlib import Path
import numpy as np
from core import *
from data import load
from leaderboard import load_result
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import score
def verify(dataset,result):
    m,rows,_=load(dataset);r=load_result(result);need(m['dataset_id']==r['dataset_id'],'dataset mismatch')
    start=r['spec']['start'];end=r['spec']['end']
    for k,v in r['venues'].items():
        a=sorted((x for x in rows if x['venue']==k and start<=x['t']<end),key=lambda x:x['t'])
        need(len(a)==(end-start)//F and all(x['t']==start+i*F for i,x in enumerate(a)),'independent verifier requires full price tape')
        # Add the 24 pre-cohort rows so original first-event suppression is defined.
        before=sorted((x for x in rows if x['venue']==k and start-24*F<=x['t']<start),key=lambda x:x['t'])
        need(len(before)==24 and all(x['t']==start-24*F+i*F for i,x in enumerate(before)),'missing independent event warmup')
        bars=np.array([[x['t'],*[x[j] for j in ('o','h','l','c','v','q','index','mark')]] for x in before+a],dtype=float)
        score.A=24;score.N=len(bars);events=score.events(bars)
        expected=[x['t'] for x in v['events']]
        need(list(events.t-F)==expected,'event key mismatch')
        aa=v['alerts'];i=np.array([(x['t']-start)//F+24 for x in aa],int);side=np.array([x['side'] for x in aa],int)
        if len(i):
            g=score.ledger(bars,i,side);e=score.pairing(bars,events,g)
            need(np.array_equal(g.hit,[x['hit'] is not None for x in aa]),'match mismatch')
            need(np.array_equal(g.right,[x['right'] for x in aa]),'direction mismatch')
            for j,x in enumerate(aa):
                if x['hit'] is not None:need(int(g.hitT.iloc[j])-F==x['hit'],'matched event mismatch')
                p,q=g.entry.iloc[j],g.end.iloc[j];s=side[j]
                A=p*(1+s*2/10000);B=q*(1-s*2/10000)
                precise=(s*10000*(B-A)-5*(A+B))/p
                need(abs(precise-x['net_bp'])<1e-8,'cost mismatch')
        print(k,len(expected),len(aa),'PASS original event, pairing, direction, net')
def main():
    p=argparse.ArgumentParser();p.add_argument('dataset',type=Path);p.add_argument('result',type=Path);a=p.parse_args();verify(a.dataset,a.result)
if __name__=='__main__':main()

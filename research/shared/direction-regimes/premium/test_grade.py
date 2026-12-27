import unittest
import numpy as np
import pandas as pd
from .files import HERE
from .grade import calendar,signals,bootstrap,by_fold,individual
from .compare import evaluate
from .pace.select import RULES
from .pace.grade import roster
from .pace.parent import legacy


class Scoring(unittest.TestCase):
    def test_empty_month_and_block(self):
        self.assertEqual([len(calendar(w)) for w in ['early','primary','recent']],[24,30,6])
        m=pd.DataFrame(dict(window='primary',lag=180,month=calendar('primary'),model='A',n=1,right=1))
        b=by_fold(m)
        self.assertEqual(len(b),5)
        self.assertEqual(b.block.tolist(),['2023-12','2024-06','2024-12','2025-06','2025-12'])
        self.assertTrue((b.n==6).all())

    def test_bootstrap_reselects(self):
        frames=[]
        periods=calendar('primary')
        for name,nums in [('A',[1]*30),('B',[0,2]*15),('C',[2,0]*15)]:
            for d in [180,360]:
                frames.append(pd.DataFrame(dict(month=periods,model=name,n=2,right=nums,lag=d,window='primary')))
        r=bootstrap(pd.concat(frames),[('A',['B','C'])],27122614)
        self.assertTrue((r.delta==0).all() and (r.high<=0).all() and (r.low<0).all())

    def test_signs_and_fallback(self):
        f=pd.DataFrame(dict(P=[1,-1],D=[-2,0],C=[0,0],P_act=1,R_act=[1,0],M_act=0,L_act=0,L=0,
                            V_act=0,move15=0,move1=1,b=0))
        arms=signals(f)
        self.assertEqual(arms['F'][1].tolist(),[-1,-1])
        self.assertEqual(arms['C_at_P'][1].tolist(),[1,-1])
        self.assertEqual(arms['R_up'][0].tolist(),[True,False])
        self.assertEqual(arms['P_press'][1].tolist(),[0,0])

    def test_net_changes_are_signed(self):
        rows=[['P',1,1,1],['P',2,1,1],['P',3,1,0],['R',2,-1,0],['R',3,1,0],['R',4,1,1]]
        ledger=pd.DataFrame(rows,columns=['model','t','direction','right']).assign(
            lag=180,early=0,window='primary',origin='test')
        s,t=evaluate(ledger,{},[('P','R')])
        self.assertEqual(set(t.action),{'unchanged','flip','in','out'})
        self.assertEqual((s.count_delta.sum(),s.right_delta.sum(),s.wrong_delta.sum()),(0,-1,1))

    def test_previous_price_control(self):
        f=pd.read_csv(HERE.parent/'near/price/locked/selected.csv')
        f=f[f.P_act.eq(1)].reset_index(drop=True)
        quotes=pd.read_csv(HERE.parent/'near/price/market/quotes.csv.gz')
        q={lag:quotes[(quotes.lag==lag)&quotes.t.isin(f.t)].reset_index(drop=True) for lag in [180,360]}
        df,_=individual(np.full(len(f),'test'), 'P',np.ones(len(f),bool),np.sign(f.P.to_numpy()),
                        q,180,'primary')
        self.assertEqual((len(df),sum(df.right),sum(df.both),sum(df.early)),(787,410,342,126))
        self.assertAlmostEqual(df.net_bp.mean(),-13.57,places=2)

    def test_mixture_and_caps(self):
        log=pd.read_csv(HERE/'pace/merged.csv')
        h,q=legacy()
        a=roster(log,h)
        self.assertEqual(len(q),2*len(h))
        for name in RULES:
            self.assertEqual(sum(a[name]!=0),sum(log.rule.eq(name)&log.reason.eq('send')))
        self.assertEqual(sum((a.H!=0)&(a.K_R==0)),4)

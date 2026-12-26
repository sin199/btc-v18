"""Verify independent paths with synthetic edge cases. No historical outcomes are evaluated here."""
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
import numpy as np
import pandas as pd

from tape.prices import passage
from tape.score import evaluate, export, intervals as bootstrap
from tape.windows import labels, make_inputs
from tape.predict import compute
from tape.check import touch, check_tables, check_methods, intervals as recheck
from tape.rebuild import fit_again, TEST0


class Audit(TestCase):
    def test_first_passage_agrees_with_integer_limits(self):
        rng=np.random.default_rng(258)
        a=np.arange(10001,10101)
        bars=np.zeros((100,1800,8),dtype=np.int64)
        bars[:,400:460,7]=1
        bars[:,400:460,0]=321
        bars[:,400:460,2]=a[:,None]+rng.integers(0,23,(100,60))
        bars[:,400:460,3]=a[:,None]-rng.integers(0,22,(100,60))
        u,v=passage(a,bars)
        self.assertEqual(list(zip(u,v)),[touch(b,p) for b,p in zip(bars,a)])

    def test_newton_and_cutoff(self):
        rng=np.random.default_rng(356)
        n=665+120
        times=TEST0+(np.arange(n)-120)*86400000
        g=rng.integers(-10_000_000,10_000_000,n)
        sample=pd.DataFrame(dict(t=times,G=g,direction=0,screen=0))
        x=np.zeros((n,2160,8),dtype='int64')
        for d in (0,75,150,330,1950,2130):
            x[:,d,0]=times+d*1000
            x[:,d,1:5]=rng.integers(10000,10100,n)[:,None]
            x[:,d,5:7]=rng.integers(1,100,(n,2))
            x[:,d,7]=1
        f=make_inputs(sample,x[:,:90],np.full(n,10030))
        l=labels(f,x)
        p,w=compute(f,l)
        x[120:,90:]=-2
        p2,w2=compute(make_inputs(sample,x[:,:90],np.full(n,10030)),labels(f,x))
        np.testing.assert_array_equal(p,p2)
        self.assertEqual(w,w2)
        train_ix=l.index
        design=np.column_stack([f.G/1e8,np.sign(f.G),
                                (f.close90/10030-1)*10000,(f.close90/f.close60-1)*10000])[train_ix]
        z=(design-np.mean(design,axis=0))/np.std(design,axis=0)
        for j,side in enumerate(('up','down')):
            solution=fit_again(z,l[side].values)
            np.testing.assert_allclose(solution,w['C']['coef'][j],atol=1e-6)

    def test_all_tables_and_abstentions(self):
        rng=np.random.default_rng(374)
        # Every test month is present and two controls issue on just one side.
        monthly=pd.date_range('2023-12-01','2026-11-01',freq='MS',tz='UTC')
        t=np.concatenate([m.value//10**6+np.arange(n)*3600000
            for m,n in zip(monthly,[26]*11+[29]+[28]*17+[27]*7)])
        side=rng.choice([-1,1],len(t))
        keep=np.arange(len(t))<737
        scan=pd.DataFrame(dict(t=t,direction=side*keep,screen=keep.astype(int),G=side))
        pred=scan[scan.t>=TEST0].reset_index(drop=True)
        for key in ['F','C','follow','fade']:
            pred[key]=rng.integers(-1,2,len(pred))
        pred['up']=1
        pred['down']=-1
        waves=pd.DataFrame(dict(touch=t+500000,side=-side))
        q={}; obs={}
        for d in [120,150,300,330]:
            q[d]=pd.DataFrame(dict(entry=10000,end=10000+rng.integers(-6,7,len(t)),
                         valid=1,full=1,pre_sec=-1,hit_sec=rng.integers(-1,1800,len(t)),side=-side,
                         carry_bp=np.zeros(len(t))))
            obs.update({(v,d):r for v,r in zip(t,q[d].to_dict('records'))})
        parts=evaluate(scan,pred,q,waves)
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            for name,piece in zip(['summary.csv','monthly.csv','paired.csv','recall.csv','ledger.csv.gz'],parts):
                export(piece,root,name)
            export(bootstrap(pd.DataFrame(parts[1])),root,'intervals.csv')
            (root/'observed').mkdir()
            export(waves,root/'observed','primary_waves.csv.gz')
            with patch('tape.check.ROOT',root):
                items,k=check_methods(root,scan.set_index('t'),pred.set_index('t'),obs)
            monthly,rows,pairs=check_tables(root,items)
            self.assertEqual((k,len(monthly),rows,pairs),(108,480,54,36))
            self.assertEqual(recheck(root,monthly),6)

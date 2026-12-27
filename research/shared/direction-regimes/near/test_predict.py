from unittest import TestCase
import numpy as np
import pandas as pd

from near.predict import TEST, MIN, DAY, BEGIN, rankings, schedule, train, project, columns


class TestSelection(TestCase):
    def test_rank_cutoff_and_threshold(self):
        t=TEST+np.arange(-400,1)*15*MIN
        q=np.arange(1,402)
        q[-1]=-392
        use=np.ones(len(t),bool)
        n,le=rankings(t,q,use)
        self.assertEqual((n[-1],le[-1]), (400,392))
        self.assertEqual(schedule(t,n,le)[-1],1)
        q[-1]=391
        n,le=rankings(t,q,use)
        self.assertEqual(schedule(t,n,le)[-1],0)
        use[0]=False
        q[-1]=10000
        n,le=rankings(t,q,use)
        self.assertEqual(n[-1],399)
        self.assertEqual(schedule(t,n,le)[-1],0)

    def test_past_only_and_nonzero(self):
        t=np.array([TEST-30*DAY-1,TEST-30*DAY,TEST-MIN,TEST,TEST+1])
        s=np.array([1,-1,0,1,1000])
        n,le=rankings(t,s,np.ones(5,bool))
        self.assertEqual((n[3],le[3]),(1,1))
        self.assertEqual((n[4],le[4]),(1,1))  # The 30-day left edge advanced too.
        self.assertRaises(ValueError,rankings,t[::-1],s,s!=0)

    def test_global_cooldown(self):
        t=TEST+np.arange(-1,6)*15*MIN
        n=np.ones(len(t),int)*400
        self.assertEqual(schedule(t,n,n).tolist(),[0,1,-1,-1,-1,1,-1])

    def test_one_feature_changing_later_does_not_train(self):
        t=BEGIN+np.arange(60)*15*MIN
        frame=pd.DataFrame(dict(valid=1,t=np.r_[t,TEST],x=np.arange(61.0)))
        y=pd.DataFrame(dict(t=t,up=np.arange(60)>32,down=np.arange(60)<21))
        fit=train(frame,y,['x'])
        frame.loc[60,'x']=-300
        self.assertEqual(fit,train(frame,y,['x']))
        p=project(pd.DataFrame(dict(x=[1.,0.,-1.])),fit)
        self.assertTrue(p[0]>0 and p[0]==-p[2] and not p[1])

    def test_swap_only_changes_near_inputs(self):
        for core in [True,False]:
            self.assertEqual(columns(core,'C'),columns(core,'N')[:-3])
            self.assertEqual(columns(core,'C'),columns(core,'Y')[:-3])
            self.assertEqual(['y_'+s for s in columns(core,'N')[-3:]],columns(core,'Y')[-3:])

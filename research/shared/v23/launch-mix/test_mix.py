"""Boundary tests. Synthetic examples are not research observations."""
from lock_mix import np,pd,features,choose,X,Z
import unittest


class Invariants(unittest.TestCase):
    def test_features_stop_at_decision(self):
        b = pd.DataFrame(dict(t=np.arange(72),close=np.arange(1,73.),volume=2.,low=1.,high=73.))
        f = pd.DataFrame(dict(volume=np.ones(72),buy=np.arange(72)/72))
        def compute():
            return features('test',2019,b,{'perp':f,'spot':f},np.array([60]),np.array([1]))
        before = compute()
        f.loc[60:,'buy'] = np.nan
        b.loc[61:,'close'] = 0.
        pd.testing.assert_frame_equal(before,compute())
        f.loc[59,'buy'] = np.nan
        self.assertFalse(compute().usable.item())
        np.testing.assert_allclose(before[Z],compute()[Z])

    def test_causal_gate(self):
        q = pd.DataFrame(0.,index=range(2),columns=sorted(set(X+Z))).assign(t=5000000,usable=[True,False])
        h = dict(active=True,cal_last=1,center=[0]*12,scale=[1]*12,
                 cuts=dict(direct=.5,mix=.5),heads={n:dict(const=p) for n,p in
                     [('launch',.2),('direct_up',.5),('direct_down',.5),('launch_up',1.),
                      ('launch_down',0.),('rest_up',.1),('rest_down',.9)]})
        calls = choose(q,h)
        np.testing.assert_allclose(calls.p_mix_down,.72)
        self.assertEqual(calls.direct.tolist(),[0,0])
        self.assertEqual(calls.strict.tolist(),[-1,0])
        h['heads']['launch']['const'] = .4
        self.assertEqual(choose(q,h).strict.tolist(),[0,0])


if __name__=='__main__':
    unittest.main()

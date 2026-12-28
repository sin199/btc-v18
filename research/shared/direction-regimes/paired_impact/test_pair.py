"""Synthetic edge cases, prefix invariance and chronological split checks."""
import unittest
import pandas as pd
import numpy as np
from .base import M,DAY,CUT,seconds_by_day
from .features import responses,observe,build,MODELS
from .predict import pair,train_one


def history(n):
    return pd.DataFrame(dict(t=(CUT+np.arange(n)*M),close=np.full(n,123),
              before1=122,before15=123,before60=124,minute_ok=True))


def seconds(n=1):
    return np.tile(np.array([100000,100000,100000,100000,2,1,2]),(n,80,2,1))


class PairTests(unittest.TestCase):
    def test_roles(self):
        r = np.array([[[.7,0],[-.4,.6],[0,0]]])
        u = np.array([[[.5,.0],[.0,.0],[.0,.0]]])
        np.testing.assert_allclose(responses(r,u),[[.21,.14,.06,0,0,0]])
        np.testing.assert_allclose(responses(-r,-u),-responses(r,u))
        np.testing.assert_allclose(responses(r[:,:,::-1],u[:,:,::-1]),[[0,0,0,.21,.14,.06]])

    def test_lead_and_saturation(self):
        r = np.array([[[1,-1],[0,1]]])
        u = np.array([[[.75,0],[0,1]]])
        np.testing.assert_allclose(responses(r,u),[[.75,0,0,0,0,0]])

    def test_volume_inside_clock(self):
        v = seconds()
        v[:,0:40,0,5] = 2
        v[:,:,1,5] = 0
        good,f,_ = observe(v,history(1))
        self.assertTrue(good[0])
        self.assertEqual(f.perp_flow[0],.5)
        self.assertEqual(f.spot_flow[0],-1)

    def test_gaps(self):
        v = seconds(5)
        v[0,:4,0] = 0
        v[0,5:75,1] = 0
        v[1,75:,1] = 0
        v[2,:5,0] = 0
        v[3,42,0] = -1
        v[4,45:50,1] = 0
        m,late,early,_ = build(v,history(5))
        self.assertEqual(late.tolist(),[True,False,False,False,True])
        self.assertEqual(early.tolist(),[False,True,False,False,False])
        self.assertTrue(np.isfinite(m["X"][0]).all())
        self.assertEqual(m["X"][0,4],0.)

    def test_no_future(self):
        a = seconds()
        x = build(a,history(1))[0]["E"]
        a[0,50:,:,:] = -1
        y,valid80,valid50,_ = build(a,history(1))
        self.assertFalse(valid80[0])
        self.assertTrue(valid50[0])
        np.testing.assert_array_equal(x,y["E"])

    def test_dates(self):
        clock = seconds_by_day([CUT-M,CUT])
        self.assertEqual(list(map(len,clock.values())),[1,2])
        self.assertEqual(clock["2024-12-01"][0],(0,0,20,60))

    def test_isolation(self):
        h = history(5)
        h["t"] = [CUT-DAY-n*M for n in (45,40,37,36)]+[CUT]
        x = np.arange(5).reshape(5,1).astype(float)
        mat = {k:np.repeat(x,len(names),axis=1) for k,names in MODELS.items()}
        ok = np.ones(len(h),bool)
        events = pd.DataFrame(dict(t=h.t.iloc[:3],active=True,open3=2,open6=2,
                                   open33=[2,3,1],open36=[2,3,1]))
        base = pd.DataFrame(dict(sign=np.ones(5)))
        _,r,_ = train_one(CUT,CUT+M,events,h,mat,ok,ok,base)
        self.assertEqual(r["n"],3)
        self.assertEqual(r["last_label_end"],CUT-DAY)
        bad = events.copy()
        bad.loc[2,"t"] += M
        with self.assertRaises(ValueError):
            train_one(CUT,CUT+M,bad,h,mat,ok,ok,base)

    def test_score_symmetry(self):
        v = np.arange(-6,7).reshape(-1,1).astype(float)
        z = np.column_stack([v,np.ones_like(v)])
        _,a = pair(z,2*np.sign(v.ravel()),z)
        self.assertEqual(a[6],0)
        self.assertTrue((a[7:]>0).all())
        np.testing.assert_array_equal(a,-a[::-1])


if __name__=="__main__":
    unittest.main()

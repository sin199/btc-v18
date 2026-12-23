"""Synthetic checks for causal indexing. None of these rows enter the study."""
import unittest
from freeze_risk import np, pd, first_minute, inputs, train, forecast, LAG, MODELS


class TestGuard(unittest.TestCase):
    def test_cutoff(self):
        m = np.array([[997,999,996,998]]*15)
        m[6,1] = 1009
        def read_minute(u,level):
            return first_minute(m,np.array([0]),np.array([u]),np.array([2*level]))[0]
        self.assertEqual(read_minute(1,1000),'clear')
        self.assertEqual(read_minute(-1,996),'hit')
        m[5,1] = 1000
        self.assertEqual(read_minute(1,1000),'hit')
        m[5,1] = 900
        self.assertEqual(read_minute(1,1000),'bad')

    def test_decision_clock(self):
        p = np.arange(100,180)
        b = pd.DataFrame(dict(t=p,close=p,volume=1.))
        flow = pd.DataFrame(dict(buy=p/200,volume=1.))
        q = pd.DataFrame(dict(j=[60],t=[160],side=[1],u=[1],level2=[3250000]))
        def calc():
            return inputs(q,b,{'spot':flow,'perp':flow})
        first = calc()
        flow.loc[60:,'buy'] = np.nan
        b.loc[61:,'close'] = 0
        pd.testing.assert_frame_equal(first,calc())
        flow.loc[59,'buy'] = np.nan
        self.assertFalse(calc().eligible.item())
        np.testing.assert_allclose(calc()[LAG],first[LAG])

    def test_too_few(self):
        frame = pd.DataFrame(dict(t=[0],right=[True],large=[False],first_minute=['clear']))
        h = train(frame)
        self.assertFalse(h['active'])
        self.assertFalse(forecast(frame,h)[MODELS+['receipt']].values.any())


if __name__=='__main__':
    unittest.main()

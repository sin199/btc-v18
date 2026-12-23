import unittest
from clock_usdc import policy,np,pd,DAY,STEP


class Timing(unittest.TestCase):
    def test_first_qualifier(self):
        # An earlier alert at 96 blocks the 99 later. A day is based on opening time.
        q = pd.DataFrame(dict(period='test',j=np.arange(6),side=[1,-1,1,-1,1,-1],
                t=[DAY-STEP,DAY,DAY+STEP,DAY+2*STEP,DAY+3*STEP,2*DAY+STEP],
                ready=[True,True,False,True,True,True]))
        cuts = pd.DataFrame({'95to99':[.5,.6],'99plus':[.7,.8]},index=[1,-1])
        x = policy(q,cuts,[.56,.81,.85,.8,.72,.58])
        self.assertEqual(list(x[x.target].j),[3])
        self.assertEqual(list(x[x.first99].j),[1,3])
        self.assertEqual(list(x[x.later].j),[1,4])
        for i in range(len(x)):
            y = policy(q.iloc[:i+1],cuts,x.score[:i+1].values)
            pd.testing.assert_frame_equal(y,x[:i+1])


if __name__=='__main__':
    unittest.main()

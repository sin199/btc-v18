import unittest
from frequency import np,STEP,classify,measured,move


class Frequency(unittest.TestCase):
    def test_unknown_history(self):
        times=np.arange(1,8)*STEP
        with self.assertRaises(ValueError):
            classify(times[::-1],[1]*7)
        with self.assertRaises(ValueError):
            classify(times,[1]*6+[2])
        self.assertEqual(classify(times,[1,0,0,0,0,0,-1]).tolist(),
            ['unknown']+['other']*5+['first'])
        self.assertEqual(classify(times[1:],[-1,0,0,0,0,1])[-1],'opposite')
        self.assertEqual(classify(times[1:],[-1,0,0,0,0,-1])[-1],'same')
        self.assertEqual(classify(times[[0,2,3,4,5]],[0,0,0,0,1])[-1],'unknown')
        self.assertEqual(classify(times[[0,2,3,4,5]],[1,0,0,0,1])[-1],'same')

    def test_repeated_and_opposite(self):
        t=np.arange(1,13)*STEP
        y=[0,0,0,0,0,1,0,0,1,-1,0,-1]
        expected=['other']*5+['first','other','other','same','opposite','other','same']
        for end in range(1,13):
            self.assertEqual(classify(t[:end],y[:end]).tolist(),expected[:end])

    def test_costs(self):
        side=np.array([1,1,1,-1,-1,-1])
        start=np.array([100.]*6)
        end=np.array([100.,100.01,102.,100.,99.99,98.])
        hit,net=move(side,start,end)
        for sign in (1,-1):
            r=measured(side==sign,hit,net)
            self.assertEqual((r['hits'],r['n'],r['net_wins'],r['right_but_short']),(2,3,1,1))
        self.assertIsNone(measured(side==0,hit,net)['rate'])
        with self.assertRaises(ValueError):
            measured(side==1,~hit,net)


if __name__=='__main__':
    unittest.main()

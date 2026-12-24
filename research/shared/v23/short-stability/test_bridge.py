import unittest
from itertools import product
from timing_bridge import bridge


class TimingTest(unittest.TestCase):
    def test_all_ties_and_reflections(self):
        for prices in product(range(1,4),repeat=4):
            x = bridge(1,*prices)
            self.assertEqual(x,bridge(-1,*(4-p for p in prices)))
            self.assertEqual(x['start_change']+x['end_change'],x['net'])
            self.assertEqual(x['only15']+x['only89']+x['neither']+x['both'],1)
        self.assertEqual(bridge(-1,2,2,2,2)['neither'],1)

    def test_one_endpoint(self):
        for x,expected in [(bridge(1,3,2,1,2),(1,0)),(bridge(1,2,1,2,3),(0,1)),
                           (bridge(1,2,1,1,2),(.5,.5)),(bridge(-1,2,1,1,2),(-.5,-.5))]:
            self.assertEqual((x['start_change'],x['end_change']),expected)


if __name__=='__main__':
    unittest.main()

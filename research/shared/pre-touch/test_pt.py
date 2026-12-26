import unittest
import numpy as np
from forecast import approaches, ranks, schedule, DAY, MIN, TEST
from prepare import metrics


class Entry(unittest.TestCase):
    def example(self):
        # 100.00 high and 99.00 low, a 15bp approach without touching.
        p=np.zeros((244,9))
        p[:,1:6]=[99.50,99.6,99.4,99.50,1]
        p[0,2]=100
        p[1,3]=99
        p[239,1:5]=[99.7,99.85,99.6,99.8]
        return p

    def test_upper_no_lookahead(self):
        p=self.example()
        before=approaches(p[:241]).iloc[0].to_dict()
        p[240:,1:5]=[100,900,1,2]
        after=approaches(p).iloc[0].to_dict()
        self.assertEqual(before,after)
        self.assertEqual((after['i'],after['a'],after['H']),(240,1,10000))

    def test_mirror(self):
        p=self.example()
        p[239,1:5]=[99.3,99.5,99.10,99.18]
        self.assertEqual(approaches(p[:241]).iloc[0].a,-1)

    def test_previous_approach_touch_and_outage(self):
        for j,col,value in [(239,2,100),(230,2,99.85),(2,5,0),(239,4,99.79),(235,3,99)]:
            p=self.example()
            p[j,col]=value
            self.assertTrue(approaches(p[:241]).empty)

    def test_rank(self):
        t=TEST+np.array([0,1,2,180*1440,180*1440+1])*MIN
        n,ge=ranks(t,np.array([1,1,-1,1,1]),np.array([8,7,7,8,8]))
        self.assertEqual(n.tolist(),[0,1,0,2,2])
        self.assertEqual(ge.tolist(),[0,1,0,1,1])

    def test_cooldown(self):
        t=TEST+np.array([-20,0,1,59,60,75])*MIN
        self.assertEqual(schedule(t,np.ones(6,bool)).tolist(),[0,1,-1,-1,1,-1])

    def test_metrics(self):
        s=b'create_time,symbol,sum_open_interest,count_long_short_ratio\n'
        for tm,v in [('00:10:00',2),('00:05:00',3),('00:00:01',1),('00:05:00',9),('00:15:00',0)]:
            s+=f'2026-01-01 {tm},BTCUSDT,12,{v}\n'.encode()
        a,c=metrics(s,'2026-01-01')
        self.assertEqual(c['usable'],1)
        self.assertEqual(a[2,1],2)
        self.assertEqual(c['unsorted'],1)


if __name__=='__main__':
    unittest.main()

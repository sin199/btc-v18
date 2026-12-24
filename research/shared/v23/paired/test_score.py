"""Adversarial denominator checks. All samples are synthetic."""
import unittest
from pathlib import Path
import numpy as np
import score


def row(i,s1,s2,actual,h=60,when=None,state='verified'):
    t = score.SLOTS[i] + (4000 if when is None else when)
    return dict(slot=i+1, issued=t, due=t+h*60000,horizon=h,trend=1,
                d1=s1,d2=s2,actual=actual,hit_d1=int(s1*actual>0),hit_d2=int(s2*actual>0),
                prob_d1=.5+s1*.1,prob_d2=.5+s2*.2,state=state)


class CountTest(unittest.TestCase):
    def test_missing_and_ties(self):
        records = [row(0,1,1,1),row(1,1,-1,-1),row(2,-1,1,-1),
                   row(3,-1,1,0),row(4,1,1,0),row(5,1,-1,1,state='missing'),
                   row(6,-1,-1,-1,state='pending'),dict(state='missed'),dict(state='upcoming')]
        out = score.summarize(records)
        self.assertEqual([out[k] for k in ['slots','issued','verified','up','down','flat']],
                         [9,7,5,1,2,2])
        self.assertEqual([out[k] for k in ['rescued','broken','same','same_correct','changed_flat']],
                         [1,1,2,1,1])
        self.assertEqual(out['d2']['correct'],2)
        self.assertEqual(out['d2']['accuracy'],2/5)
        self.assertEqual(out['d2']['up_precision'],1/4)
        self.assertEqual(out['d2']['up_recall'],1)
        self.assertEqual(out['d1']['down_recall'],.5)
        self.assertEqual(out['d1']['worst'],2/9)
        self.assertEqual(out['d2']['best'],6/9)
        self.assertEqual(out['d2']['brier_n'],3)
        self.assertAlmostEqual(out['d2']['brier'],(.09+.09+.49)/3)

    def test_no_sample(self):
        s = score.summarize([])
        self.assertIsNone(s['d1']['accuracy'])
        self.assertIsNone(s['same_accuracy'])
        self.assertEqual(score.intervals([]),dict(draws=0))
        with self.assertRaises(ValueError):
            score.collect(Path('/no-such-ledger-for-synthetic-test'))

    def test_spacing_depends_on_first_signature(self):
        data = [row(0,-1,1,0,when=3000,state='missing'),
                row(12,-1,1,1,when=17999),row(13,-1,1,1,when=4000),
                row(25,-1,1,1,when=19000)]
        self.assertEqual([x['slot'] for x in score.subset(data)],[1,14,26])

    def test_constant_single_side_not_upgrade(self):
        records = [row(i,-1,1,1,h) for i in range(len(score.SLOTS)) for h in score.HORIZONS]
        x = score.report(records,True)
        self.assertFalse(x['60']['improvement'])
        self.assertEqual(x['60']['intervals']['lift'],[1.,1.])
        self.assertEqual(x['30']['spaced']['verified'],38)
        self.assertEqual(x['45']['spaced']['verified'],27)
        self.assertEqual(x['60']['spaced']['verified'],21)
        self.assertEqual(x['60']['d2']['up_issued'],264)
        self.assertIsNone(x['60']['d1']['up_precision'])

    def test_balanced_directions(self):
        rows = [row(i,-s,s,s,h) for i in range(len(score.SLOTS))
                for s in (1 if i%2 else -1,) for h in score.HORIZONS]
        x = score.report(rows,True)
        self.assertTrue(x['60']['improvement'])
        self.assertEqual(x['60']['intervals']['vs_best_fixed'],[.5,.5])
        self.assertEqual(x['60']['intervals']['draws'],10000)
        self.assertNotIn('improvement',x['30'])
        rows[2]['state'] = 'pending'
        with self.assertRaises(ValueError):
            score.report(rows,True)

    def test_whole_block_pairing(self):
        rows = [row(i,-1,1,1 if (i//24)%2 else -1) for i in range(264)]
        # 11 constant blocks. Resampling individual forecasts gives a much narrower range.
        z = score.intervals(rows)
        self.assertGreater(z['lift'][1]-z['lift'][0],.8)
        self.assertEqual(z,score.intervals(rows))
        np.testing.assert_allclose(z['lift'],np.array(z['d2'])*2-1)


if __name__=='__main__':
    unittest.main()

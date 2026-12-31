from unittest import TestCase, main
from agreement import masks, entries, cohort, np, pd


class TestAgreement(TestCase):
    def test_no_vote_no_promotion(self):
        votes=np.array([[1,1,1],[-1,-1,-1],[1,1,0],[1,-1,1],[0,1,1],[-1,-1,-1]])
        tags=[['select']*3,['select','aligned','weak'],['select','select','quiet'],
              ['select']*3,['quiet','select','select'],['weak','select','select']]
        parts=masks(votes,tags)
        self.assertEqual(parts['selected'].tolist(),[True,True,True,True,False,False])
        self.assertEqual(parts['agree'].tolist(),[True,True,False,False,False,False])
        self.assertEqual(parts['triple'].tolist(),[True,False,False,False,False,False])
        flip=masks(-votes,tags)
        for k in parts:
            self.assertTrue(np.array_equal(flip[k],parts[k]))
        ok=np.array([False,True,False,True,True,False])
        raw=np.where(ok,1.,-1.)
        report=cohort(parts,votes[:,0],ok,raw,ok,raw,np.zeros(len(ok),int),None)
        self.assertEqual(report['triple']['now']['hits'],0)
        self.assertEqual(report['triple']['dropped_errors'],1)
        self.assertEqual(report['triple']['dropped_hits'],2)
        self.assertAlmostEqual(report['triple']['retained'],.25)
        with self.assertRaises(ValueError):
            masks(votes,[['select']*3 for _ in votes])

    def test_preserve_loss_cancel_and_no_fill(self):
        p=pd.DataFrame({'status':['wait_stop','deviation','filled','filled'],
                        'opening':[100.,100.,100.,100.], 'exit':[None,None,100.,99.],
                        'side':[1,-1,1,-1], 'net':[None,None,-14.,86.07]})
        r=entries(p,[True,False,True,True])
        self.assertEqual((r['issues'],r['cancelled'],r['n'],r['wins']),(3,1,2,1))
        self.assertAlmostEqual(r['pf'],86.07/14)
        r=entries(p,[True,True,False,False])
        self.assertEqual((r['n'],r['mean'],r['pf']),(0,None,None))
        p.loc[0,'net']=0.
        with self.assertRaises(ValueError):
            entries(p,[True,True,True,True])


if __name__=='__main__':
    main()

"""Independent small examples, including ties, withdrawals, delays, missingness and costs."""
import unittest
from copy import deepcopy

import score as s


def example(i=0, side=1):
    b=s.SLOTS[i]
    t=b+9000
    issue={'issued':t, 'slot':i+1, 'quote':{'trade_id':700,'t':t-1000,'price':50000}, 'g3':{'version':'V23-G3'},
           'calls':[dict(d1=-side,g2=-side,d7=side,g3=side,trend=-side,
                         g2Reason='agree',g3Reason='agree') for _ in s.HORIZONS]}
    pts={k:dict(id=800+k,t=t+k*60000+200,price=50000) for k in (0,2,5,10,15,20,25,30,32,35,40,45,47,50,55,60,62,65)}
    pts[0]['price']=50300
    pts[2]['price']=50100
    pts[5]['price']=49900
    pts[15]['price']=50150
    pts[30]['price']=50200
    pts[32]['price']=50100
    pts[35]['price']=50200
    return s.Observation(b,issue,'example-only',pts)


class Scoring(unittest.TestCase):
    def test_clock(self):
        box=example()
        for k,actual in zip(s.CLOCKS,[1,-1,0,1]):
            row=s.row_for(box,30,k,{},s.CUTOFF)
            self.assertEqual(row['actual'],actual)
            self.assertEqual(s.hit(row,'g3'),actual==1)
            self.assertEqual(s.hit(row,'g2'),actual==-1)
            self.assertEqual(row['due'],box.issue['issued']+(30+s.CLOCKS[k])*60000)
        a=s.row_for(box,30,'display',{},s.CUTOFF)
        self.assertEqual(a['start']['id'],700)
        self.assertEqual(a['end']['id'],830)
        e=s.economics([a],'g3')
        self.assertAlmostEqual(e['path']['favourable'],40.)
        self.assertAlmostEqual(e['path']['adverse'],20.)
        self.assertAlmostEqual(e['expiry']['net14'],26.)
        self.assertAlmostEqual(e['fixed15']['net30'],0.)
        self.assertEqual(e['path']['reach30'],1)

    def test_outage(self):
        box=example()
        del box.points[35]
        del box.points[20]
        now=box.issue['issued']
        early=s.row_for(box,30,'delay5',{},now+50000)
        late=s.row_for(box,30,'delay5',{},s.CUTOFF)
        self.assertEqual(early['state'],'pending')
        self.assertEqual(late['state'],'missing')
        r=s.direction([late],'g3')
        self.assertEqual(r['missing'],1)
        self.assertEqual(r['checked'],0)
        self.assertIsNone(r['accuracy'])
        direct=s.row_for(box,30,'display',{},s.CUTOFF)
        self.assertEqual(direct['actual'],1)
        self.assertIsNone(direct['path'])
        self.assertIsNotNone(direct['exit15'])

    def test_abstentions(self):
        item=example()
        r=s.row_for(item,30,'display',{},s.CUTOFF)
        samples=[]
        for side,actual in [(1,1),(-1,1),(0,1),(0,-1),(None,-1)]:
            candidate=deepcopy(r)
            candidate['votes']['g3']=side
            candidate['actual']=actual
            samples.append(candidate)
        summary=s.direction(samples,'g3')
        self.assertEqual([summary[k] for k in ('absent','watch','correct','checked','skippedD1Right','skippedD1Wrong')],[1,2,1,2,1,1])
        self.assertEqual(summary['paired']['g2']['n'],2)
        self.assertEqual(summary['same']['up'],2)
        self.assertEqual(summary['same']['down'],0)

    def test_separate(self):
        obs={s.SLOTS[i]:example(i) for i in range(12)}
        obs[s.FIRST].issue['calls'][0]['g3']=0
        self.assertEqual(s.eligible(obs,30),{s.FIRST,s.SLOTS[7]})
        obs[s.SLOTS[6]].issue['issued']+=15000
        self.assertEqual(s.eligible(obs,30),{s.FIRST,s.SLOTS[6]})

    def test_rate(self):
        t=s.FUNDING_MS
        fees={t:{'rate':0.0002,'mark':51000}}
        self.assertAlmostEqual(s.charge(fees,t-1,t,50000),2.04)
        self.assertEqual(s.charge(fees,t,t+1,50000),0)
        self.assertIsNone(s.charge({},t-1,t,50000))
        a=s.row_for(example(),30,'display',{},s.CUTOFF)
        a['funding']=2.
        self.assertAlmostEqual(s.economics([a],'g3')['expiry']['net30'],8.)
        self.assertAlmostEqual(s.economics([a],'g2')['expiry']['net30'],-68.)

    def test_no_completion_score(self):
        a=example()
        stats,_=s.statistics({s.FIRST:a},{},{},s.FIRST+80000)
        self.assertIsNone(stats['outcome']['passed'])
        self.assertEqual(stats['summary']['elapsed'],1)
        with self.assertRaises(ValueError):
            s.statistics({s.FIRST:a},{},{},s.FIRST+80000,True)
        weights=s.resample(47)
        self.assertTrue((weights.sum(axis=1)==47).all())
        self.assertEqual(s.intervals([],weights)['g3']['usable'],0)


if __name__=='__main__':
    unittest.main()

"""Exercise field accounting in isolation, including adverse and inconclusive outcomes."""
from copy import deepcopy
import unittest

from field_audit import (FIRST,T,guard,bar_set,eq,path_result,fee,costs,
                         binding,linked,direction_report,plan_report)


def fake(side):
    bars=[[FIRST-i*T,100,100.01,99.99,100,1] for i in range(12,-1,-1)]
    limit=15
    plan=dict(side=side,reference=100,lower=99.85,upper=100.15,stop=100-side*.15,
              entry_open_ms=FIRST+T,deadline_ms=FIRST+12*T)
    decision=dict(d1=[side]*3,c1=dict(side=side,scores=[.1*side,.02*side,-.03*side],
                  groups=['select','weak','split'],levels=[4,0,2],plan=plan,used=1,reason='admitted'),
                  guard=dict(d6=dict(scores=[-side]*3),local=dict(scores=[side]*3),
                             limitBp=limit,shown=[side]*3,reasons=['agree']*3))
    q=dict(t=FIRST+5000,trade_id=100,price=100)
    return dict(t=FIRST,bars=bars,decision=decision,q=q)


def future():
    return [[FIRST+i*T,100,100.05,99.95,100,1] for i in range(1,13)]


class FieldReview(unittest.TestCase):
    def test_clock_and_trade(self):
        r=fake(1)
        due=FIRST+1808000
        result=dict(t=FIRST,kind='30',due=due,verified=due+18000,
                    trade=dict(trade_id=152,previous_trade_id=151,t=due,previous_t=due-1,
                               price=100,received=due+13000))
        tape={}
        self.assertEqual(linked(r,result,due,tape)['price'],100)
        for change in (dict(t=due-1),dict(t=due+15001),dict(previous_t=due),
                       dict(previous_trade_id=150),dict(previous_t=due-2),dict(price=0)):
            bad=deepcopy(result)
            bad['trade'].update(change)
            with self.assertRaises(ValueError):
                linked(r,bad,due,tape)

    def test_alignment_and_clock(self):
        for side in (1,-1):
            r=fake(side)
            limit,calls=guard(r)
            self.assertEqual(limit,15)
            self.assertEqual([x['group'] for x in calls],['select','weak','split'])
            r['q']['price']=100-side*.15
            with self.assertRaises(ValueError):
                guard(r)
            r=fake(side)
            r['decision']['c1']['plan']['stop']=100-side*.16
            with self.assertRaises(ValueError):
                binding(r,'c1')
            tape={}
            seq=future()
            bar_set(tape,seq,FIRST+T)
            bar_set(tape,seq[-1:],FIRST+12*T)
            seq[-1][-1]+=1
            with self.assertRaises(ValueError):
                bar_set(tape,seq[-1:],FIRST+12*T)

    def test_tie_and_unknown(self):
        rows=[]
        for s,y,group in [(1,1,'select'),(-1,-1,'select'),(0,1,'quiet'),(1,None,'weak'),
                          (1,0,'select'),(-1,1,'aligned')]:
            rows.append(dict(h=30,truth=y,g2=s,d1=1,c1=-1,reverse=1,group=group))
        result=direction_report(rows)
        self.assertEqual(result['g2']['calls'],5)
        self.assertEqual(result['g2']['n'],4)
        self.assertEqual(result['select']['n'],3)
        self.assertEqual(result['select']['hits'],2)
        self.assertEqual(result['select']['up_hits'],1)
        self.assertEqual(result['select']['down_hits'],1)
        self.assertEqual(result['d1']['n'],5)
        self.assertIsNone(result['quiet']['hits'])
        eq(dict(seen=False,price=0.),dict(seen='False',price='0'))
        for a,b in [(0,''),(False,None),(None,'0')]:
            with self.assertRaises(ValueError):
                eq({'k':a},{'k':b})

    def test_paths(self):
        for side,low,high in [(1,3,2),(-1,2,3)]:
            line=binding(fake(side),'c1')
            def play(bars,price=100):
                return path_result(line,15,price,bars)
            cue=future()
            closed=play(cue)
            self.assertEqual(closed['reason'],'expiry')
            self.assertAlmostEqual(closed['net'],-14)
            self.assertFalse(closed['hit30'])
            self.assertEqual(play(cue,101)['status'],'opening_mismatch')
            cue[1][1]=100+side*.16
            self.assertEqual(play(cue,cue[1][1])['status'],'deviation')
            cue[1][1]=100-side*.15
            self.assertEqual(play(cue,cue[1][1])['status'],'open_stop')
            cue=future()
            cue[0][low]=line['stop']
            self.assertEqual(play(cue)['status'],'wait_stop')
            cue[0][low]=100-side*.1
            line['price']=100+side*.1
            self.assertEqual(play(cue)['status'],'guard_touch')
            self.assertEqual(path_result({**line,'model':'original'},15,100,cue)['status'],'filled')
            cue=future()
            line['price']=100
            cue[1][high]=100+side*.45
            win=play(cue)
            self.assertEqual(win['reason'],'target')
            self.assertAlmostEqual(win['net'],45-7*(2+side*.0045))
            self.assertAlmostEqual(win['stress'],45-15*(2+side*.0045))
            cue[1][low]=line['stop']
            self.assertEqual(play(cue)['reason'],'stop')
            cue=future()
            cue[2][1]=100-side*.3
            loss=play(cue)
            self.assertEqual(loss['reason'],'gap_stop')
            self.assertEqual(loss['exit'],cue[2][1])
            cue[2][1]=100+side*.5
            self.assertEqual(play(cue)['reason'],'gap_target')
            reports=plan_report([{**line,**win},{**line,**loss}])
            self.assertEqual(reports['c1']['net']['wins'],1)
            self.assertAlmostEqual(reports['c1']['net']['pf'],-win['net']/loss['net'])
            self.assertIsNone(reports['q1']['net']['mean'])
            self.assertIsNone(costs([win['net']])['pf'])
            self.assertAlmostEqual(fee(side,100,100,15),-30)


if __name__=='__main__':
    unittest.main()

"""Sensitivity checks on made-up data. They have no effect on the paper ledger."""
from unittest.mock import patch
import unittest

import study as s
import d4score as e
import test_d4 as mock_data
from study import observe, market, ledger, H, SLOTS

T=s.START


def toy(i,h,actual,side,strong=False,trend=1,early=True):
    t=SLOTS[i]
    row=dict(slot=i+1,day=i//288+1,bar=t,horizon=h,issued=t+4500,due=t+4500+h*60000,
             d1=1,d2=-1,d3=1,d4=side,trend=trend,fade=-trend,up=1,down=-1,strong=strong,
             published=True,before_30=early)
    e.outcome(row,actual)
    return row


class Results(unittest.TestCase):
    def test_flat_and_reversals(self):
        a=[toy(0,30,0,1),toy(1,30,1,1,True,0),toy(2,30,-1,-1,True),toy(3,30,1,-1)]
        q=e.group(a)
        self.assertEqual((q['flat'],q['flat_reference'],q['trend']['correct'],q['fade']['correct']),
                         (1,1,1,1))
        self.assertEqual((q['up']['correct'],q['down']['correct'],q['d4']['correct']),(2,1,2))
        self.assertEqual((q['up_recall']['accuracy'],q['down_recall']['accuracy']),(.5,1))
        self.assertEqual((q['strong']['accuracy'],q['strong_verified_share']),(1,.5))
        self.assertEqual(q['changes']['d3'],dict(switched=2,rescued=1,broken=1))
        self.assertEqual(q['disagreement']['d4']['correct'],2)
        self.assertEqual(q['regime']['reversal']['d4']['correct'],1)

    def test_clocks_and_subset(self):
        case=mock_data.Signals()
        case.setUp()
        self.addCleanup(case.doCleanups)
        r=case.issue()
        with patch.object(observe,'now',return_value=s.END):
            with patch.object(market,'first',return_value=mock_data.pair(r,30)):
                ledger.settle(case.folder,r,30)
            data=e.collect(case.folder,T+4599)
            first=e.report(data)['30']
            self.assertEqual(first['upcoming'],len(SLOTS))
            self.assertIsNone(first['d4']['accuracy'])
            self.assertNotIn('worthy_of_replication',first)
            with self.assertRaises(ValueError):
                e.report(data,True)
            data=e.collect(case.folder,T+1804600)
            q=e.report(data)['30']
            self.assertEqual((q['pending'],q['missing'],q['verified'],q['missed'],q['upcoming']),
                             (1,0,0,5,4026))
            self.assertEqual(q['spaced']['pending'],1)
            proof=dict(status='issued',issued=r['issued'],sha256=s.d1.digest(s.source_path(case.folder,T)),
                       committed=T+9000,confirmed=T+11000,http_date=T+10000,lead_ms=1793600,
                       batch=1,commit='0'*40,before_http=1,before_readback=1,before_git=1)
            for date,expected in [(T+10000,1),(None,0)]:
                pins={T:{**proof,'http_date':date}}
                data=e.collect(case.folder,s.END,pins,replay=True)
                result=e.report(data,True)
                self.assertEqual(result['30']['strict']['verified'],expected)
                self.assertEqual(result['30']['verified'],1)
                self.assertEqual(result['60']['missing'],1)
                self.assertEqual(result['60']['missed'],4031)
                self.assertFalse(result['30']['worthy_of_replication'])
                self.assertFalse(result['60']['strong_reaches_target'])
            with self.assertRaises(ValueError):
                e.collect(case.folder,s.END,{T:{**proof,'sha256':'bad'}})

    def test_nonoverlap_chosen_before_observing(self):
        rows=[toy(i,h,1,1) for i in range(len(SLOTS)) for h in H]
        for r in rows[:3]:
            r['state']='missing'
        q=e.report(rows)
        for h in H:
            n=h//5+1
            a=[r for r in rows if r['horizon']==h and r['spaced']]
            self.assertEqual([r['slot'] for r in a[:3]],[1,1+n,1+2*n])
            self.assertEqual(q[str(h)]['spaced']['missing'],1)
            self.assertEqual(q[str(h)]['gain'],0)
        for r in rows:
            if r['slot']==7 and r['horizon']==30:
                r['issued']+=15000
                r['due']+=15000
        e.report(rows)
        self.assertTrue(rows[6*3]['spaced'])

    def test_day_block_decision(self):
        rows=[toy(i,h,(-1)**(i//2),(-1)**(i//2),i%17==0) for i in range(len(SLOTS)) for h in H]
        q=e.report(rows,True)
        for h in H:
            a=q[str(h)]
            self.assertTrue(a['worthy_of_replication'] and a['strong_reaches_target'])
            self.assertEqual(a['interval'],[.5,.5])
        # A 10-slot step always sees the same class on this alternating path.
        alternating=[toy(i,h,(-1)**i,(-1)**i) for i in range(len(SLOTS)) for h in H]
        q45=e.report(alternating,True)['45']
        self.assertFalse(q45['worthy_of_replication'])
        self.assertEqual(q45['spaced']['gain'],0)
        # Correct on every row is insufficient if there is no early publication.
        for r in rows:
            r['before_30']=False
        self.assertFalse(e.report(rows,True)['60']['worthy_of_replication'])
        # One-sided calls must not receive credit for guessing the most common class.
        q=e.report([toy(i,h,1 if i%5 else -1,1) for i in range(len(SLOTS)) for h in H],True)['60']
        self.assertGreater(q['d4']['accuracy'],.79)
        self.assertFalse(q['criteria']['down'])
        self.assertEqual(q['interval'],[0.,0.])
        self.assertFalse(q['worthy_of_replication'])
        self.assertFalse(q['strong_reaches_target'])

    def test_best_baseline_is_reselected_in_each_draw(self):
        days=[e.group([toy(d*288,60,(-1)**d,(-1)**d)]) for d in range(14)]
        a=e.block_interval(days)
        self.assertEqual(a,e.block_interval(days))
        self.assertLess(a[0],.4)
        self.assertEqual(a[1],.5)


if __name__=='__main__':
    unittest.main()

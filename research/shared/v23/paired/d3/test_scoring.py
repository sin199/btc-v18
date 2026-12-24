from unittest import TestCase
import scoring
from scoring import SLOTS, HORIZONS, MODELS


def example(actual=1, state='verified'):
    data = []
    for i,t in enumerate(SLOTS):
        for h in HORIZONS:
            r = dict(slot=i+1, block=i//24+1, horizon=h, issued=t+5000, due=t+5000+h*60000,
                     state=state, trend=1, d1=-1, d2=-1, d3=1)
            if state=='verified':
                r['actual'] = actual
                for k in MODELS:
                    r['hit_'+k] = int(r[k]==actual)
            data.append(r)
    return data


class ScoreTest(TestCase):
    def test_no_win_by_always_long(self):
        r = scoring.report(example(), True)['60']
        self.assertEqual(r['d3']['correct'],214)
        self.assertFalse(r['improvement'])
        self.assertEqual(r['intervals']['lift'],[1.,1.])
        self.assertEqual(r['broken'],0)
        self.assertEqual(r['spaced']['verified'],17)
        self.assertEqual(r['by_hour']['up']['d3']['up_issued'],214)
        self.assertIsNone(r['d3']['down_recall'])

    def test_ties_and_gaps(self):
        s = scoring.report(example(actual=0),True)['30']
        self.assertEqual(s['changed_flat'],214)
        self.assertEqual(s['d3']['correct'],0)
        self.assertEqual(s['d2']['correct'],0)
        s = scoring.report(example(state='missing'),True)['60']
        self.assertEqual(s['spaced']['missing'],17)
        self.assertIsNone(s['d3']['accuracy'])
        self.assertFalse(s['improvement'])
        self.assertEqual(s['intervals']['draws'],0)
        with self.assertRaises(ValueError):
            scoring.report(example(state='pending'),True)

    def test_switch_and_final_short_block(self):
        data = example()
        self.assertEqual(sum(r['horizon']==60 and r['block']==9 for r in data),22)
        for r in data:
            if r['slot']%2==0:
                r.update(actual=-1,d3=-1,hit_d3=1,hit_d2=1,hit_d1=1)
        s = scoring.report(data,True)['60']
        self.assertTrue(s['improvement'])
        self.assertEqual(s['rescued'],107)
        self.assertEqual(s['d3']['down_recall'],1.)
        self.assertEqual(s['d2']['up_recall'],0.)
        self.assertEqual(s['intervals']['lift'],[.5,.5])

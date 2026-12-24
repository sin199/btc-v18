import unittest

from short_check import TAIL, COMMON, summary, assess, bj


class ShortCheckTest(unittest.TestCase):
    def test_registration(self):
        self.assertEqual((len(TAIL),len(COMMON)),(56,48))
        self.assertEqual(bj(TAIL[0]),'2026-12-25 03:30:00.000')
        self.assertEqual(bj(TAIL[-1]),'2026-12-25 08:05:00.000')
        self.assertLess(TAIL[-1]+90_000+3600_000+15_000,COMMON[0])

    def test_tie_flat_and_empty(self):
        row = dict(early=True,state='verified',sides=[-1,-1,1],trend=1,actual=1)
        self.assertEqual(summary([row])['严格领先'],'否')
        self.assertEqual(summary([row])['跌识别率 %'],'')
        self.assertEqual(summary([])['严格领先'],'无结果')
        z = summary([row,dict(row,actual=-1,sides=[1,1,-1]),dict(row,actual=0)])
        self.assertEqual((z['严格领先'],z['D3 准确率 %'],z['平价']),('是',66.67,1))

    def test_spacing_starts_with_first_issue_even_if_unverified(self):
        slots = TAIL[:10]
        rows = [dict(bar=slots[0],state='missed')]
        for t in slots[1:]:
            end = dict(due=t+1_801_000,trend=-1,sides=[1,-1,-1],actual=1,state='verified')
            rows.append(dict(bar=t,issued=t+1000,early=True,ends=[end]))
        rows[1]['ends'][0]['state']='missing'
        del rows[1]['ends'][0]['actual']
        stats,audit = assess(dict(label='test',rows=rows),slots)
        self.assertEqual([i for i,z in enumerate(audit) if z['非重叠入选']],[1,8])
        self.assertEqual([x['已核验'] for x in stats],[8,1])
        self.assertEqual(stats[1]['到期缺测'],1)
        rows[2]['ends'][0]['state']='pending'
        with self.assertRaises(ValueError):
            assess(dict(label='test',rows=rows),slots)

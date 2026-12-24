import unittest

from publication_windows import early, summarize


class Publication(unittest.TestCase):
    def setUp(self):
        self.p = dict(bar='1', status='issued', issued='100000',sha256='xyz',
                      committed='1899000', confirmed='1899999', http_date='1899000')

    def test_boundaries(self):
        self.assertTrue(early(self.p,30))
        self.assertFalse(early(dict(self.p,http_date=''),60))
        self.assertFalse(early(None,60))
        self.assertFalse(early(dict(self.p,confirmed='1900000'),30))
        self.assertFalse(early(dict(self.p,http_date='1900000'),30))
        self.assertTrue(early(dict(self.p,http_date='1900000'),45))

    def test_late_receipt_does_not_shift_primary(self):
        rows = [dict(bar='1', state='verified', horizon=str(h),issued='100000', sha256='xyz',
                     due=str(100000+h*60000),d1='1',d2='-1',actual='1',hit_d1='1',hit_d2='0')
                for h in (30,45,60)]
        late = dict(self.p,confirmed='1900500')
        result = {(r['horizon'],r['rule']):r for r in summarize(rows,[late],('d1','d2'))}
        self.assertEqual(result[30,'all_signed']['verified'],1)
        self.assertEqual(result[30,'outside_before_30']['d1_correct'],1)
        self.assertEqual(result[60,'before_30']['verified'],0)
        self.assertEqual(result[60,'before_own']['d2_accuracy'],0)
        with self.assertRaises(ValueError):
            summarize(rows,[dict(late,sha256='err')],('d1','d2'))

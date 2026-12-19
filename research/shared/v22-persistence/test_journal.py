"""Cutoff and failure-path tests independent of network access."""
import unittest
from journal import M,score,unchanged


class Clock(unittest.TestCase):
    def test_cutoffs(self):
        clock = 1797638100000
        bars = {clock+i*M:[float(i),1000,0,float(i+1)] for i in range(66)}
        for stop in range(67):
            price = {k:v for k,v in bars.items() if k<clock+stop*M}
            for side in [1,-1,0]:
                row = {'t':clock,'side':side}
                score(row,price,clock+stop*M)
                for key,w,holds in [('d',1,[30,45,60]),('fresh',6,[30,45,60]),('later',31,[30])]:
                    self.assertEqual(key+'_entry' in row,bool(side) and stop>w)
                    for h in holds:
                        field = key+str(h)
                        self.assertEqual(field in row,bool(side) and stop>=w+h)
                        if field in row:
                            self.assertEqual(row[field],int(side==1))
                            self.assertEqual(row[key+'_entry'],w)
                            self.assertEqual(row[field+'_close'],w+h)

    def test_no_flat_wins(self):
        for s in (-1,1):
            r = dict(t=0,side=s)
            score(r,{i*M:[10]*4 for i in range(66)},66*M)
            self.assertFalse(any(r[k] for k in ('d30','d45','d60','later30','fresh30','fresh45','fresh60')))

    def test_update(self):
        v = dict(venue='bn',t='1',side='-1',d30='',price='10')
        mature = dict(v,d30='0')
        unchanged([v],[mature])
        for changed in ([],[dict(mature,side='1')],[dict(mature,d30='1')],
                        [dict(mature,price='11')],[mature,mature]):
            with self.assertRaises((AssertionError,KeyError)):
                unchanged([mature],changed)


if __name__=='__main__':
    unittest.main()

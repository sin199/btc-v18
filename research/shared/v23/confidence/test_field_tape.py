"""Do not expose unconfirmed candles as original signals or missing slots as observations."""
from copy import deepcopy
from unittest import TestCase, main
from build_study import STEP, field_tape


class TestTape(TestCase):
    def setUp(self):
        self.t = t = 1798721700000
        self.bars = [[t+i*STEP, 100., 105., 96., 101., 7.] for i in range(-18,14)]
        self.rows = [{'t':t-STEP, 'missing':True}, dict(
            t=t, price=99., quoted=t+7200, ref=101.,
            calls=[dict(end=t+60000*h+8600, end_price=98.) for h in (30,45,60)])]

    def test_bounded_display(self):
        tape = field_tape({'bars':self.bars},self.rows)
        self.assertEqual(len(tape),24)
        self.assertEqual(tape[0],[self.t-11*STEP,100.,105.,96.,101.])
        self.assertEqual(tape[-1][0],self.t+12*STEP)
        self.assertTrue(all(len(r)==5 for r in tape))

    def test_invalid_bars(self):
        for x in (self.bars[8:],self.bars[:-1],self.bars[:12]+self.bars[13:]):
            with self.assertRaises(ValueError):
                field_tape({'bars':x}, self.rows)
        for i,k,v in ((-1,3,98.5),(18,4,100.),(19,3,99.5),(10,2,float('nan'))):
            other=deepcopy(self.bars)
            other[i][k]=v
            with self.assertRaises(ValueError):
                field_tape({'bars':other}, self.rows)


if __name__ == '__main__':
    main()

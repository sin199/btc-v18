import unittest
from fractions import Fraction
from delivery.select import decide, alignment
from inputs import DAY


def example(i,ge=1):
    row = {'t':int((i+1)*DAY)}
    for key in ['D','G','Y','B0']:
        row.update({key:1,key+'_n':100,key+'_ge':ge})
    return row


class Prior(unittest.TestCase):
    def test_orientation(self):
        item = example(0,37)
        item['Y'] = -1
        self.assertEqual(alignment(item,'Y'),Fraction(-63,100))
        item['Y_n'] = item['Y_ge'] = 0
        self.assertEqual(alignment(item,'Y'),0)

    def test_rejected_are_kept_in_reference(self):
        rows = [example(i,20 if i<8 else 1) for i in range(40)]
        rows.extend([example(40,20),example(41,20),example(161,20)])
        out = decide(rows)
        self.assertEqual(out.screen.tolist(),[1]*40+[0,1,1])
        self.assertEqual(out.n.tolist()[-3:],[40,41,1])
        self.assertTrue(out.iloc[:41].equals(decide(rows[:41])))

    def test_unanimity_vs_warmup(self):
        row = example(5)
        row['G'] = -1
        out = decide([row])
        self.assertEqual(out.unanimous.tolist(),[0])
        self.assertEqual(out.screen.tolist(),[1])


if __name__=='__main__':
    unittest.main()

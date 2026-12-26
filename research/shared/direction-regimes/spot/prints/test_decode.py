"""Synthetic raw trades, including a disordered millisecond and an ID jump."""
from io import BytesIO
import os
from pathlib import Path
import unittest
import numpy as np
from spot.prints.collect import run_decoder
from spot.prints.source import partitions


class Decode(unittest.TestCase):
    def test_dates(self):
        p = partitions()
        self.assertEqual(len([x for x in p if x[0] == 'perp']), 592)
        self.assertEqual(sum(v-u for (k, d), xs in p.items() if k == 'perp'
                             for _, u, v, _ in xs), 2170*980)

    def parse(self, lines, market='perp', day='2023-12-02'):
        return run_decoder(BytesIO(lines.encode()), Path(os.environ['DECODER']), market, day,
                           [(0, 0, 2, 0), (0, 4, 5, 0)])

    def test_order_ties_and_gaps(self):
        lines = ('id,price,qty,quote_qty,time,is_buyer_maker\n'
                 '11,2.03,0.003,0.1,1701475200010,true\n'
                 '12,2.05,0.001,0.1,1701475200008,false\n'
                 '14,2.02,0.006,0.1,1701475200010,false\n'
                 '15,2.04,1,2,1701475202000,true\n'
                 '16,2.00,1.1000,2,1701475204000,false\n')
        a, m = self.parse(lines)
        self.assertEqual(m, [5, 4, 1, 1, 1])
        self.assertEqual(a[0].tolist(), [1701475200008, 205, 205, 202, 202, 7, 3, 3, 2,
                                        1701475200008, 205, 1701475200010, 203, 1])
        self.assertTrue(np.all(a[1] == 0))
        self.assertEqual(a[2, 5], 1100)

    def test_reject(self):
        row = '10,1,0.01,1,1701475200010,true\n'
        for x in [row+row, row.replace('true', 'oops'), row.replace('0.01', '0.0001'),
                  row.replace('1701475200010', '1701475199999')]:
            with self.assertRaises(ValueError):
                self.parse(x)

    def test_microseconds(self):
        a, _ = self.parse('3,1.00,0.00002000,4,7,1735689600999999,False,True\n',
                          'spot', '2025-01-01')
        self.assertEqual((a[0, 0], a[0, 5]), (1735689600999999, 2000))


if __name__ == '__main__':
    unittest.main()

from tempfile import TemporaryFile
import unittest

import numpy as np
from .extract import two_reads


class TestIndependentFiles(unittest.TestCase):
    def test_header_or_no_header_and_reverse_order(self):
        for head in (b"id,price,qty,quote_qty,time,is_buyer_maker\n", b""):
            with self.subTest(header=bool(head)), TemporaryFile() as f:
                f.write(head+b"239,76791.3,0.041,3148.4433,30001,false\n"
                            b"240,76791.3,0.041,3148.4433,60000,false\n"
                            b"241,76791.32,0.041,3148.4433,60000,false\n"
                            b"242,76791,0.041,3148.4433,120000,false")
                f.flush()
                result = two_reads(f, [(120000, 242, 1), (60000, 240, 2), (0, 239, 1)])
                self.assertTrue(np.array_equal(result, [[242, 120000, 7679100], [240, 60000, 7679130],
                                                        [241, 60000, 7679132], [239, 30001, 7679130]]))

    def test_wrong_counts_stop(self):
        with TemporaryFile() as f:
            f.write(b"200,2,1,2,59999,false\n201,3,1,3,60000,true\n")
            f.flush()
            with self.assertRaises(ValueError):
                two_reads(f, [(0, 200, 2)])

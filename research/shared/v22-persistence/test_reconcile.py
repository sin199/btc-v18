"""Use real archived raw returns to exercise rejection and acceptance paths offline."""
import gzip
import json
import unittest
from reconcile import A,HERE,FIRST,validate_overlap,data,OLD
import checked_snapshot


class Recheck(unittest.TestCase):
    def test_early_bars_conflict(self):
        d = HERE/'revisions/early0100'
        prior = sorted((HERE/'snapshots').iterdir())
        with self.assertRaises(AssertionError):
            data([OLD/'inputs',*prior,d])
        with self.assertRaises(ValueError):
            validate_overlap(prior,d,HERE/'revisions/overlap')

    def test_rejected_revision_of_prior_bars(self):
        # Latest bars are self-consistent here, but the earlier snapshot contains revisions.
        d = HERE/'revisions/second0100'
        prior = sorted((HERE/'snapshots').iterdir())
        data([OLD/'inputs',*prior,d])
        with self.assertRaises(ValueError):
            validate_overlap(prior,d,HERE/'revisions/overlap')

    def test_rechecked_series(self):
        validate_overlap([],A/'snapshots'/FIRST,HERE/'revisions/overlap')
        decode = lambda p: json.loads(gzip.decompress(p.read_bytes()))
        x = decode(A/'due/bn0901.json.gz')
        y = decode(A/'due/repeat0901.json.gz')
        z = decode(next((A/'snapshots'/FIRST).glob('bn-swap-1*')))
        self.assertEqual(x,y[-1:])
        self.assertEqual(z[-5:],y[:-1])


if __name__=='__main__':
    unittest.main()

"""Exercise the independent, no-third-party verifier with isolated synthetic records."""
import json
import unittest
from unittest.mock import patch

import study as s
import d4score
import test_d4 as fixtures
import verify_d4 as v


class Offline(unittest.TestCase):
    def test_constants(self):
        self.assertEqual(v.LOCK,s.frozen())
        self.assertEqual(v.SLOTS,s.SLOTS)
        self.assertEqual(v.ROOT,d4score.ROOT)
        self.assertEqual(v.CUTS,tuple(x['threshold'] for x in s.model.load()['heads']))

    def test_corruption(self):
        c=fixtures.Signals()
        c.setUp()
        self.addCleanup(c.doCleanups)
        r=c.issue()
        folder=c.folder
        at=r['issued']+2700000+30000
        with patch.object(v.time,'time_ns',return_value=at*10**6):
            with patch.object(s.market,'first',return_value=fixtures.pair(r,30)):
                s.ledger.settle(folder,r,30)
            with patch('builtins.print'):
                d4score.run(folder,out=folder/'out',asof=at)
            for name in ('comparison.csv','summary.json'):
                (folder/'out'/name).rename(folder/name)
            (folder/'receipts.json').write_text('[]')
            self.assertEqual(v.verify(folder)['verified'],1)
            p=s.ledger.answer_path(folder,r,30)
            item=json.loads(p.read_text())
            item['trade']['trade_id']+=1
            p.write_text(json.dumps(item))
            with self.assertRaisesRegex(ValueError,'trade pair'):
                v.verify(folder)
            item['trade']['trade_id']-=1
            item['trade']['price']=r['price']
            p.write_text(json.dumps(item))
            with self.assertRaisesRegex(ValueError,'outcome mismatch'):
                v.verify(folder)
            p.unlink()
            with self.assertRaisesRegex(ValueError,'outcome without trade'):
                v.verify(folder)


if __name__=='__main__':
    unittest.main()

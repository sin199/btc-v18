"""Check the Decimal audit, including rejection of an altered summary or raw tick."""
from contextlib import ExitStack
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import audit
import score
import ledger
from test_paired import T, sample, mock_meta, synthetic, market, observe, d2, d1, VENUE, pair


class Offline(unittest.TestCase):
    def test_distinct_clocks(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            folder=Path(tmp)
            stack.enter_context(patch.object(market,'snapshot',return_value=(sample(),mock_meta())))
            stack.enter_context(patch.object(market,'quote',return_value=synthetic()))
            with patch.object(observe,'now',return_value=T+4100):
                r=ledger.issue(folder,(d1.load(VENUE),d2.load()),ledger.frozen())
            later=ledger.LAST+7200000
            stack.enter_context(patch.object(observe,'now',return_value=later))
            stack.enter_context(patch.object(score,'now',return_value=later))
            stack.enter_context(patch.object(audit.time,'time_ns',return_value=later*1000000))
            for h,y in zip(ledger.HORIZONS,(1,-1,0)):
                trade=pair(r,h)
                trade['price']=r['price']+y
                with patch.object(market,'first',return_value=trade):
                    ledger.settle(folder,r,h)
            data=score.collect(folder,True)
            report=folder/'summary'
            stats=score.report(data,True)
            score.save(report,data,stats)
            result=audit.audit(folder,report)
            self.assertEqual(result['answers'],3)
            self.assertEqual(result['issues'],1)
            self.assertEqual(stats['60']['flat'],1)
            self.assertEqual(stats['60']['d2']['accuracy'],0.)
            path=report/'summary.json'
            original=path.read_bytes()
            altered=json.loads(original)
            altered['30']['d2']['correct']+=1
            path.write_text(json.dumps(altered))
            with self.assertRaises(ValueError):
                audit.audit(folder,report)
            path.write_bytes(original)
            q=ledger.answer_path(folder,r,30)
            record=json.loads(q.read_text())
            record['trade']['previous_trade_id']-=1
            q.write_text(json.dumps(record))
            with self.assertRaises(ValueError):
                audit.audit(folder,report)


if __name__=='__main__':
    unittest.main()

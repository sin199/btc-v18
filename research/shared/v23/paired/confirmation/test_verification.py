"""Exercise the independent Decimal check on a temporary synthetic record only."""
import json
from unittest import TestCase
from unittest.mock import patch
from pathlib import Path
import tempfile
import capture as c
import result
import audit_common
from test_paired import sample, pair


class Verify(TestCase):
    def test_inconsistent_export(self):
        t = c.START
        frame = sample()
        frame.t += t-frame.t.iat[-1]
        origin = dict(clock=t+2500,received={k:t+3400 for k in c.market.SOURCES})
        quote = dict(price=10000.,trade_id=200,t=t+3900,received=t+4100)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(c.market,'snapshot',return_value=(frame,origin)), \
                 patch.object(c.market,'quote',return_value=quote), \
                 patch.object(c.observe,'now',side_effect=[t+3000,t+4000,t+4300]):
                r = c.issue(root,t,c.frozen(),c.follow.models())
            with patch('time.time_ns',return_value=c.END*1000000):
                for h in c.H:
                    with patch.object(c.market,'first',return_value=pair(r,h)):
                        c.ledger.settle(root,r,h)
                pins = [dict(bar=x,status='missed') for x in c.SLOTS]
                pins[0].update(status='issued',issued=r['issued'],sha256=c.d1.digest(c.source_path(root,t)),
                               committed=t+5000,confirmed=t+7300,http_date=t+7000)
                out, pub = root/'results',root/'publication.csv'
                result.csv_save(pub,pins)
                with patch('builtins.print'):
                    result.run(root,pub,out,True)
                self.assertEqual(audit_common.audit(root,pub,out),dict(signed=1,before_30=1,verified=3))
                path = out/'summary.json'
                data = json.loads(path.read_text())
                data['60']['d3']['correct'] += 1
                path.write_text(json.dumps(data))
                with self.assertRaises(ValueError):
                    audit_common.audit(root,pub,out)

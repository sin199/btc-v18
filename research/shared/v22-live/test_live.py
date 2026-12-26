"""Artificial prices and a disposable Git repository only. No live network access."""
from contextlib import ExitStack, redirect_stdout
from io import StringIO
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import audit
import live as l
from live import BEGIN, END, EXIT, H, M, F, DAY
import report
import runner


def response(t, closing=False):
    start = t+F if closing else t-DAY
    rows = []
    for i in range(6 if closing else 288):
        price = 10000+3*i
        rows.append(list(map(str, (start+F*i, price, price+3, price-2, price+1,
                                   1, 1+i, 1, 1))))
    body = json.dumps(dict(code="0", data=rows[::-1]))
    at = t+(EXIT if closing else 0)+11000
    return dict(url=l.url(t,closing), start_ns=at*10**6, end_ns=(at+1)*10**6,
                exit=0,status=200,body=body,sha256=sha256(body.encode()).hexdigest())


class TestLive(unittest.TestCase):
    def test_calendar(self):
        self.assertEqual(len(l.SLOTS),672)
        self.assertEqual(len({l.block(t) for t in l.SLOTS}-{None}),167)
        self.assertEqual(sum(l.block(t) is None for t in l.SLOTS),4)
        self.assertEqual(l.stamp(l.SLOTS[-1]),"2027-01-16T16:00:00Z")

    def test_asof(self):
        raw = response(BEGIN)
        bars = l.parse(BEGIN,raw)
        self.assertEqual(len(bars),288)
        late = raw | {"end_ns":(BEGIN+3*M)*10**6}
        self.assertFalse(l.parse(BEGIN,late))
        for ts in (BEGIN, BEGIN-F, BEGIN-DAY-F):
            value = json.loads(raw["body"])
            value["data"][-1][0] = str(ts)
            body = json.dumps(value)
            bad = raw | dict(body=body,sha256=sha256(body.encode()).hexdigest())
            self.assertFalse(l.parse(BEGIN,bad))
        bars.pop(BEGIN-F)
        self.assertIsNone(l.features(BEGIN,bars))

    def test_input_threshold_and_utc(self):
        for t in range(BEGIN,BEGIN+DAY,H):
            bars = l.parse(t,response(t))
            for i in range(14):
                del bars[t-DAY+F*i]
            x,v = l.features(t,bars)
            np.testing.assert_allclose([v,*x],audit.features(t,audit.numeric(bars)),atol=1e-10)
            del bars[t-DAY+F*14]
            self.assertIsNone(l.features(t,bars))

    def test_proof(self):
        e = dict(ref=l.REF,activity_type="push",id=1,after="sha",timestamp=l.stamp(BEGIN+F-1000))
        self.assertTrue(l.timely(BEGIN,e,"sha"))
        self.assertFalse(l.timely(BEGIN,e,"other"))
        for changes in (dict(timestamp=l.stamp(BEGIN-1000)),dict(timestamp=l.stamp(BEGIN+F)),
                        dict(ref="refs/heads/main"),dict(activity_type="branch_creation")):
            self.assertFalse(l.timely(BEGIN,e|changes,"sha"))

    def test_gate(self):
        b = BEGIN+3*H
        self.assertEqual(l.gate(BEGIN,30,14,{}),"BOUNDARY")
        self.assertEqual(l.gate(b,14,14,{}),"ABSTAIN")
        self.assertEqual(l.gate(b,20,14,{}),"SIGNAL")
        self.assertEqual(l.gate(b+H,20,14,{b:"ABSTAIN"}),"USED")
        self.assertEqual(l.gate(b+H,20,14,{}),"GAP")
        self.assertEqual(l.gate(b+H,20,14,{b:"GAP"}),"GAP")
        self.assertEqual(l.gate(b+3*H,0,14,{b+i*H:"WAIT" for i in range(3)}),"ABSTAIN")

    def test_close(self):
        req = response(BEGIN,True)
        rows = l.parse(BEGIN,req,True)
        self.assertEqual(l.prices(BEGIN,rows),(Decimal(10000), Decimal(10016)))
        for key, ms in [("start_ns",BEGIN+EXIT-1),("end_ns",BEGIN+EXIT+DAY)]:
            self.assertFalse(l.parse(BEGIN,req|{key: ms*10**6},True))
        self.assertEqual(l.score(-1,(Decimal(20),Decimal(20)))["hit"],0)
        self.assertEqual(l.score(1,(Decimal(10000),Decimal(10001)))["win"],0)
        self.assertEqual(l.score(1,(Decimal(9993),Decimal(10007)))["win"],0)
        self.assertEqual(l.score(-1,(Decimal(10000),Decimal(9800)))["win"],1)

    def test_trial(self):
        rows = [dict(T=t,state="SCORED",gate="ABSTAIN",hit=1,win=0,up=i%2,
                     down=1-i%2,flat=0,bp=-10.) for i,t in enumerate(l.SLOTS)]
        full = report.trial(rows)
        self.assertEqual(full["direction"],"PASS")
        self.assertIsNone(full["Jplus"]["hit_win_intervals"])
        self.assertEqual(full["hourly"]["hit_win_intervals"],[[1,1],[0,0]])
        self.assertEqual(report.trial(rows[:638])["direction"],"INSUFFICIENT")
        self.assertEqual(report.trial([r|dict(up=1,down=0) for r in rows])["direction"],"FAIL")

    def test_local_publish_restart_and_settle(self):
        # All pushes, including the forecast, go exclusively to a disposable local bare repo.
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            stack.enter_context(redirect_stdout(StringIO()))
            here = Path(tmp)/"fixture"
            bare = Path(tmp)/"bare"
            here.mkdir()
            subprocess.run(["git","init","--bare","-q",str(bare)],check=True)
            for mod,field in [(runner,"DIR"),(l,"DIR"),(report,"DIR"),(audit,"D")]:
                stack.enter_context(patch.object(mod,field,here))
            for name in ("model.json","train.jsonl.gz"):
                shutil.copyfile(Path(__file__).parent/name, here/name)
            git = runner.git
            git("init","-q","-b",l.BRANCH)
            git("config","user.email","fixture@example.invalid")
            git("config","user.name","Test fixture")
            git("remote","add","origin",str(bare))
            for name, data in report.files(BEGIN-H).items():
                (here/name).write_text(data)
            git("add",".")
            git("commit","-m","test only")
            git("push","origin","HEAD:"+l.REF)
            state = runner.state_dir()
            wall = stack.enter_context(patch.object(runner,"now"))
            binary = stack.enter_context(patch.object(runner,"fetch",
                side_effect=lambda state,t,closing: response(t,closing)))
            table = {}
            def simulate_event(*args):
                sha = git("rev-parse","HEAD")
                if sha not in table:
                    table[sha] = dict(after=sha,before=git("rev-parse","HEAD^"),ref=l.REF,
                                      timestamp=l.stamp(wall.return_value),id=len(table)+1,
                                      activity_type="push")
                return table
            stack.enter_context(patch.object(runner,"events",side_effect=simulate_event))
            for t in (BEGIN,BEGIN+3*H,BEGIN+4*H):
                wall.return_value = t+15000
                runner.tick(state)
                commit = runner.remote()
                runner.tick(state)
                self.assertEqual(runner.remote(),commit)
                self.assertFalse((l.folder(t)/"close.json").exists())
                wall.return_value = t+36*M
                runner.tick(state)
                self.assertNotEqual(runner.remote(),commit)
                self.assertEqual(l.ledger(wall.return_value)[(t-BEGIN)//H]["state"],"SCORED")
            self.assertEqual(binary.call_count,6)
            self.assertEqual(report.rollup(l.ledger(wall.return_value))["n"],3)
            self.assertEqual(sum(r["state"]=="MISSING" for r in l.ledger(wall.return_value)),2)
            audit.audit(False)
            self.assertEqual(git("status","--porcelain"),"")


if __name__=="__main__":
    unittest.main()

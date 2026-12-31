"""Exercise the offline archive verifier. All mutations are memory-only or in a disposable directory."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch

import verify_window as v
from field_audit import GRID, LOCK, ROOT, REF, T, TERMS, costs, plan_report


class TestArchive(TestCase):
    def test_inventory(self):
        with TemporaryDirectory() as tmp:
            q = Path(tmp)
            for name in v.FILES:
                (q/name).write_bytes(name.encode())
            (q/'SHA256SUMS').write_bytes(''.join(
                sha256(name.encode()).hexdigest()+'  '+name+'\n' for name in v.FILES).encode())
            v.manifest(q)
            (q/'field.json').write_bytes(b'changed')
            with self.assertRaises(ValueError):
                v.manifest(q)
            (q/'field.json').unlink()
            with self.assertRaises(ValueError):
                v.manifest(q)

    def test_linked_server_events(self):
        x = {'tip':'e'*40, 'batches':[dict(batch=1, commit='a'*40, push=2000, event=101)]}
        receipt = dict(ref='refs/heads/'+REF, date_ms=7000, changes=[
            dict(before=ROOT, after='a'*40, id=101, timestamp_ms=2000),
            dict(before='a'*40, after='e'*40, id=102, timestamp_ms=6000)])
        end = dict(batches=1, closed=6890)
        v.pushes(x, end, receipt)
        for k, change in ((1,dict(before=ROOT)),(0,dict(after='e'*40)),(1,dict(id=101)),
                          (1,dict(timestamp_ms=5000)),(1,dict(timestamp_ms=8000)),
                          (0,dict(timestamp_ms=3000)),(0,dict(id=100))):
            changed = deepcopy(receipt)
            changed['changes'][k].update(change)
            with self.assertRaises(ValueError):
                v.pushes(x, end, changed)

    @patch.object(v,'GRID',GRID[:2])
    def test_zero_hits_and_denominators(self):
        t = GRID[1]
        issue = t+8000
        calls = [dict(h=h, c1=-1, g2=-1, group='select', level=3, truth=0,
                      due=issue+60000*h, end=issue+60000*h+13, end_price=100.) for h in TERMS]
        rows = [dict(t=GRID[0],missing=True,batch=1),dict(
            t=t,issued=issue,price=100.,before=True,quoted=issue-1,timely=True,calls=calls,batch=1)]
        meta = dict(root=ROOT,lock=LOCK,first=GRID[0],last=t,slots=2)
        closed = dict(**meta,issued=1,missing_issues=[GRID[0]])
        def counts(n):
            group = dict(n=n,calls=n,hits=0)
            return dict(observations=n,settled=n,select=group,g2=group)
        def compare(n):
            group = dict(**costs([-14.]*n),flat=n,same_g2=0)
            return dict(select=group,g2=group)
        summary = dict(**meta,tip='e'*40,timely=1,before_open=1,published=1,observed=1,
                       directions={str(h):dict(all=counts(1),grid=counts(0),nonoverlap=counts(1))
                                   for h in TERMS})
        field = dict(root=ROOT,partial=False,tip='e'*40,observations=rows,plans=[],entries=plan_report([]),
                     time=dict(missing=1,observed=1,timely=1,before_open=1),
                     batches=[dict(push=t+10000,n=2,first=GRID[0],last=t)],
                     directions={str(h):dict(all=compare(1),grid=compare(0),nonoverlap=compare(1))
                                 for h in TERMS})
        v.accounting(field,summary,closed)
        for change in (dict(truth=-1),dict(group='weak'),dict(end_price=101.),
                       dict(end=calls[0]['due']+15001)):
            other = deepcopy(field)
            other['observations'][1]['calls'][0].update(change)
            with self.assertRaises(ValueError):
                v.accounting(other,summary,closed)
        for change in (dict(before=False),dict(timely=False),dict(batch=0)):
            other = deepcopy(field)
            other['observations'][1].update(change)
            with self.assertRaises(ValueError):
                v.accounting(other,summary,closed)
        with self.assertRaises(ValueError):
            v.accounting({**field,'partial':True},summary,closed)
        changed = deepcopy(summary)
        changed['directions']['30']['grid']['observations'] = 1
        with self.assertRaises(ValueError):
            v.accounting(field,changed,closed)


if __name__ == '__main__':
    main()

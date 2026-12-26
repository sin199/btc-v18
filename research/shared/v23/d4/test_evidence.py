"""Offline export/recovery with a temporary, explicitly synthetic receipt chain."""
import unittest
from unittest.mock import patch
import zipfile

import study as s
import d4score
import evidence as e
import test_d4
import verify_d4

T=s.START


def snapshot_fixture(case):
    c=test_d4.Signals()
    c.setUp()
    case.addCleanup(c.doCleanups)
    folder=c.folder
    src=c.issue()
    when=T+48*60000
    filepath=s.source_path(folder,T)
    sha=s.d1.digest(filepath)
    events=[f"{T+4800} issued {T} {src['issued']}"]
    acks=[]
    previous=dict(commit=e.d4score.ROOT)
    (folder/'batches').mkdir()
    for i in (1,2):
        records=[dict(bar=t,missing=True) for t in s.SLOTS[(i-1)*5:i*5]]
        if i==1:
            rec=dict(bar=T,issued=src['issued'],price=src['price'],sha256=sha,strong=src['d4']['strong'])
            rec.update({k:src[k]['directions'] for k in s.MODELS})
            records[0]=rec
        f=dict(batch=i,previous=previous,forecasts=records,lock=src['lock'])
        e.put(folder/'batches'/f'{i:03}.json',f)
        t=T+(22 if i==1 else 47)*60000
        previous=dict(batch=i,count=int(i==1),commit=str(i)*40,confirmed_ms=t+900,
                      git_ms=t,http_date_ms=t)
        acks.append(previous)
    e.put(folder/'acks.json',acks)
    stamp=acks[0]['git_ms']
    pins={T:dict(status='issued',sha256=sha,issued=src['issued'],batch=1,commit='1'*40,
                 confirmed=stamp+900,committed=stamp,http_date=stamp,lead_ms=src['issued']+1800000-stamp-900,
                 before_git=1,before_readback=1,before_http=1)}
    case.enterContext(patch.object(verify_d4.time,'time_ns',return_value=when*10**6))
    for h in (30,45):
        with patch.object(s.market,'first',return_value=test_d4.pair(src,h)):
            trade=s.ledger.settle(folder,src,h)
            events.append(f"{trade['cross_received']+1} verified {T} {h} {trade['trade_id']}")
    log=folder/'test.log'
    log.write_text('\n'.join(events)+'\n')
    dest=folder/'snap'
    with patch.object(d4score,'published',return_value=pins), patch('builtins.print'):
        report=e.snapshot(folder,folder/'acks.json',log,folder/'cache',dest)
    case.assertEqual((report['verified'],report['early'],report['missed']),(2,1,9))
    return dest


class RoundTrip(unittest.TestCase):
    def test_feed_classification(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            f=Path(tmp)/'collector.log'
            f.write_text(f'{T+5} issue error {T} taker total does not match fixed BTC volume\n'
                         f'{T+6} issue error {T} private text\n'
                         f'{T+7} issue error {T} duplicate flow\n')
            events=list(e.public_events(f,T+6))
            self.assertEqual([r[4] for r in events],['taker_volume_mismatch','other_rejected'])
            self.assertNotIn('private',str(events))

    def test_description(self):
        from describe_d4 import describe
        folder=snapshot_fixture(self)
        text=describe(folder)
        self.assertIn('无签发原件，未记录取数尝试',text)
        self.assertNotIn('只看提前存证原件',text)
        self.assertIn('强信号已发',text)
        self.assertIn('提前存证子集的远端回读',text)
        self.assertNotIn('已全部到期的 24 小时段',text)

    def test_day_cutoff_and_missing_records(self):
        from describe_d4 import closed_days
        deadline=T+287*300000+90000+3600000+15000
        self.assertEqual(closed_days(deadline-1,[],{}),[])
        rows=[dict(bar=str(t),horizon=str(h),state='missed') for t in s.SLOTS[:288] for h in s.H]
        day=d4score.group([dict(state='missed')]*288)
        stats={str(h):dict(days=[day]) for h in s.H}
        detail=closed_days(deadline,rows,stats)
        self.assertEqual(len(detail),3)
        self.assertEqual(detail[-1],['2026-12-25',60]+['—']*6+[288,0])
        with self.assertRaisesRegex(ValueError,'day grid'):
            closed_days(deadline,rows[1:],stats)

    def test_restore(self):
        dest=snapshot_fixture(self)
        folder=dest.parent
        e.compact(dest,folder/'supplement')
        e.archive(dest,folder/'pack.zip')
        with zipfile.ZipFile(folder/'pack.zip') as archive:
            self.assertIn('verify_d4.py',archive.namelist())
        restored=e.restore(folder,folder/'supplement',folder/'roundtrip')
        self.assertEqual(restored['verified'],2)
        with self.assertRaises(ValueError):
            e.restore(folder,folder/'supplement',dest)
        with (folder/'supplement/receipts.json').open('a') as f:
            f.write(' ')
        with self.assertRaisesRegex(ValueError,'changed supplement'):
            e.restore(folder,folder/'supplement',folder/'mutated')


if __name__=='__main__':
    unittest.main()

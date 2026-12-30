"""Simulated, temporary fixtures only. Never access an API, an actual stream or a Git ref."""
import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import test_prospect as fixture
import audit_overlap
import review_session
import session_table

study = fixture.s
verify = fixture.audit
_spec = importlib.util.spec_from_file_location('d5_report', study.HERE/'report.py')
report = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(report)


class Session(unittest.TestCase):
    def setUp(self):
        # Reuse the synthetic millisecond clock, in-memory market and historical test prices.
        mock = fixture.Example()
        mock.setUpClass()
        mock.setUp()
        self.addCleanup(mock.doCleanups)
        self.mock = mock
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.packet = Path(self.temp.name) / 'mock-only'
        self.packet.mkdir()
        self.folder = mock.folder

    def example(self):
        row = self.mock.call()
        self.mock.now = study.STOP
        for h,price in zip(study.HORIZONS,[50000.,49000.,51000.]):
            due = row['issued'] + h*60_000
            tick = dict(previous_t=due-1,t=due+5,previous_price=50000.,price=price,
                        previous_trade_id=h*1000,trade_id=h*1000+1,
                        received=due+9000,cross_received=due+9500)
            with patch.object(study.market, 'first', return_value=tick):
                study.ledger.settle(self.folder,row,h)
        # All but one scheduled slot are absent, to exercise 239 locked gaps and empty filters.
        journal = []
        prior = dict(commit=review_session.BASE)
        fake_events = {}
        for k in range(1,49):
            bars = study.SLOTS[5*k-5:5*k]
            now = bars[-1]+100000
            fixture.proof.manifest(self.folder,{row['bar']:row},k,prior)
            ack = dict(batch=k, commit='test-only-'+str(k), count=int(k==1), git_ms=now,
                       confirmed_ms=now+1000, activity_ms=now+2000, activity_id='mock'+str(k))
            study.observe.create(self.folder/'acks'/f'{k:03}.json',ack)
            fake_events[prior['commit'],ack['commit']] = (now+2000,ack['activity_id'])
            for bar in bars:
                record = dict(batch=k,bar=bar,commit=ack['commit'],previous=prior['commit'],
                              activity_id=ack['activity_id'],activity_ms=ack['activity_ms'])
                if bar == row['bar']:
                    record.update(verify.certify.check_time(row,ack))
                    record.update(status='issued',published_early=1,
                                  sha256=review_session.digest(study.source_path(self.folder,bar)),
                                  server_lead_ms=record['due30'] - (ack['activity_ms']+999))
                else:
                    record.update(status='missed')
                journal.append(record)
            prior = ack
        records = verify.table(self.folder,self.mock.now,journal,{})
        results = verify.summary(records)
        verify.csv_out(self.packet/'publication.csv', journal)
        verify.csv_out(self.packet/'comparison.csv', records)
        study.d1.save(self.packet/'summary.json', results)
        verify.crosscheck.pack({}, self.packet/'trade-pages.jsonl.gz')
        return fake_events

    def test_isolated_check_and_ui(self):
        events = self.example()
        with patch.object(fixture.proof,'activity',return_value=(study.STOP,events)), \
                patch.object(review_session.time,'time',return_value=study.STOP/1000):
            result = review_session.audit(self.folder,self.packet,True,True)
        self.assertEqual(result['early'],1)
        self.assertEqual(result['github']['confirmed_batches'],48)
        overlap = audit_overlap.audit(self.folder,self.packet)
        self.assertEqual(overlap['distinct_bars'],289)
        self.assertEqual(overlap['no_closed_bar'],7)
        self.assertEqual(overlap['end_ids_by_reuse'],{1:3})
        # Accepted by the verifier only for this fixture. Never manufacture a publishable study file.
        self.assertTrue(result['last_commit'].startswith('test-only-'))
        with patch.object(session_table,'packet',return_value=(
                result,review_session.read(self.packet/'summary.json'),
                review_session.table(self.packet/'comparison.csv'))):
            path = Path(self.temp.name)/'fixture.html'
            report.build(path,self.packet)
            subprocess.run(['node',str(study.HERE/'test_report.mjs'),str(path),str(self.packet)],check=True)
        records = review_session.table(self.packet/'comparison.csv')
        records[0]['due']=str(int(records[0]['due'])+1)
        (self.packet/'comparison.csv').unlink()
        verify.csv_out(self.packet/'comparison.csv',records)
        with self.assertRaisesRegex(ValueError,'wrong due'):
            review_session.audit(self.folder,self.packet,False)


class TickHistory(unittest.TestCase):
    def test_boundary_and_contradictions(self):
        bars = {300000: [300000,10,15,8,12,20], 600000: [600000,16,18,16,17,25]}
        ticks = {1: (299999,15), 2: (300000,16), 3: (610000,30)}
        audit_overlap.remember(ticks, 1, (299999,15))
        self.assertEqual(audit_overlap.check_ticks(ticks, bars), 2)
        with self.assertRaisesRegex(ValueError, 'inconsistent'):
            audit_overlap.remember(ticks, 1, (299999,16))
        with self.assertRaisesRegex(ValueError, 'outside'):
            audit_overlap.check_ticks({4: (302000,8)}, bars)
        with self.assertRaisesRegex(ValueError, 'order'):
            audit_overlap.check_ticks({4: (302000,18), 5: (300000,18)}, bars)


if __name__ == '__main__':
    unittest.main()

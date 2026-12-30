"""Network-free tests on synthetic observations and disposable local Git repositories."""
import tempfile
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
import unittest
import subprocess

import capture as c
import publication as pub
import c1_watch as watch
import stream_check as check


def record(t,lock):
    fake=[[t-(1151-i)*c.STEP,100.,101.,99.,100.,1.] for i in range(1152)]
    made=dict(version='V23-C1',venue='okx',t=t,side=0,plan=None,groups=['weak']*3,
              scores=[.01]*3,levels=[1]*3)
    return dict(schema=1,lock=lock,symbol=c.SYMBOL,venue='okx',t=t,started=t+1,
                clock_before=t+50,clock=t+500,before_quote=t+510,
                pages=[t+100,t+200,t+300,t+400],bars=fake,
                q=dict(t=t+600,trade_id=100,price=100.,venue='okx',receivedAt=t+700),
                issued=t+800,decision=dict(guard=dict(version='V23-G2',shown=[1,1,1],
                reasons=['agree']*3,limitBp=20),context=dict(close=100.,t=t,hour=5),c1=made,
                d1=[1,1,-1],q1=dict(version='V23-Q1',t=t,venue='okx',side=0,plan=None),original=dict(side=0,plan=None)))


def sample_answer(t,key,when):
    return dict(t=t,kind=key,due=when,verified=when+13000,
                trade=dict(t=when+250,received=when+12500,
                           price=101.,trade_id=102,previous_t=when-1,previous_trade_id=101))


class Protocol(unittest.TestCase):
    def test_snapshot_times(self):
        t=c.SLOTS[0]
        obj=record(t,'dummy')
        c.validate(obj,t,'dummy')
        for k,x in (('issued',t+c.WINDOW),('issued',t+5601),('venue','bn'),
                    ('clock_before',t-1),('started',t-100),('symbol','BTC')):
            with self.assertRaises(ValueError):
                c.validate(dict(obj,**{k:x}),t,'dummy')
        obj['bars'][0][0]+=c.STEP
        with self.assertRaises(ValueError):
            c.validate(obj,t,'dummy')

    def test_trade_clocks(self):
        t=(c.now()//c.STEP-24)*c.STEP
        r=record(t,'dummy')
        when=r['issued']+1800000
        doc=sample_answer(t,'30',when)
        check.check_settlement(r,'30',when,doc)
        for k,x in (('previous_t',when),('trade_id',104),('price',0),
                    ('t',when-1),('t',when+15001)):
            with self.assertRaises(ValueError):
                check.check_settlement(r,'30',when,dict(doc,trade={**doc['trade'],k:x}))

    def test_admission_and_missing(self):
        slots=c.SLOTS[:6]
        rows={t:record(t,'dummy') for t in slots}
        self.assertEqual(list(pub.groups(rows,slots[-1]+1000)),[list(slots[:5])])
        rows[slots[1]]['decision']['c1']['side']=1
        self.assertEqual(list(pub.groups(rows,slots[-1]+1000)),[list(slots[:2])])
        rows.pop(slots[0])
        self.assertEqual(list(pub.groups(rows,slots[0]+c.WINDOW-1)),[])
        self.assertEqual(list(pub.groups(rows,slots[-1]+1000)),[list(slots[:2])])

    def test_conservative_veto(self):
        t=c.SLOTS[0]
        r=record(t,'dummy')
        r['decision']['c1'].update(side=1,plan=dict(reference=100.,stop=99.6,lower=99.85,upper=100.15,
                                  entry_open_ms=t+c.STEP,deadline_ms=t+12*c.STEP))
        trail=[[t+(i+1)*c.STEP,100.,100.12,99.9,100.,10.] for i in range(12)]
        results={'path':{'bars':trail},'open':{'trade':{'price':100.},'bars':trail[:1]}}
        score=lambda:check.costed_plan(r,'c1',{'before_open':True},results)
        self.assertEqual(score()['status'],'filled')
        self.assertEqual(check.costed_plan(r,'c1',{},results)['status'],'unproven')
        trail[0][3]=99.8
        self.assertEqual(score()['status'],'guard_touch')
        trail[0][3]=99.6
        self.assertEqual(score()['status'],'wait_stop')
        results['open']['trade']['price']=101.
        self.assertEqual(score()['status'],'opening_mismatch')

    def test_git_round_trip(self):
        """Use a loopback file transport and a fake event reader only inside this test."""
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            parent=Path(tmp)
            origin=parent/'bare.git'
            work=parent/'working'
            hookless=['git','-c','core.hooksPath=/dev/null','init','--quiet']
            subprocess.run([*hookless,'--bare',str(origin)],check=True)
            subprocess.run([*hookless,'--initial-branch',pub.BRANCH,str(work)],check=True)
            path=work/pub.PREFIX
            path.mkdir(parents=True)
            lock=path/'OBSERVE.sha256'
            (path/'test.txt').write_text('test only')
            lock.write_text(c.digest(path/'test.txt')+'  test.txt\n')
            first=(c.now()//c.STEP-30)*c.STEP
            slots=[first+i*c.STEP for i in range(7)]
            events={}
            for mod in (pub,watch,check):
                for key,x in dict(HERE=path,STORE=path/'stream',SLOTS=slots,
                                  LOCK=lock,ORIGIN=str(origin)).items():
                    if hasattr(mod,key):
                        stack.enter_context(patch.object(mod,key,x))
            for k,v in (('user.email','offline@example.invalid'),('user.name','Offline Test'),
                        ('commit.gpgsign','false'),('core.hooksPath','/dev/null')):
                pub.git('config','--local',k,v)
            pub.git('remote','add','origin',str(origin))
            pub.git('add','--','test.txt',lock.name)
            pub.git('commit','--quiet','-m','Synthetic root')
            root=pub.git('rev-parse','HEAD')
            pub.git('push','--quiet','origin',root+':'+pub.REF)
            def local_events():
                tip=pub.remote()
                prev=pub.git('show','-s','--format=%P',tip)
                event=(int(pub.git('show','-s','--format=%ct',tip))*1000,100+len(events))
                events.setdefault((prev,tip),event)
                return c.now(),events
            for mod in (pub,check):
                stack.enter_context(patch.object(mod,'activity',local_events))
            rows={t:record(t,pub.frozen()) for t in slots}
            for t,r in rows.items():
                c.save_once(pub.issue_path(t),r)
                with self.assertRaises(FileExistsError):
                    c.save_once(pub.issue_path(t),r)
                for k,due in watch.needed(r):
                    c.save_once(watch.outcome_path(t,k),sample_answer(t,k,due))
            self.assertEqual(watch.validate_published(root,rows),0)
            for i,bunch in enumerate(pub.groups(rows,c.now()),1):
                pub.publish(root,rows,i,bunch)
            self.assertEqual(watch.validate_published(root,rows),2)
            watch.finish(root,rows,2)
            res=check.verify(root,github=True,complete=True)
            self.assertEqual(res['observed'],7)
            self.assertEqual(res['timely'],0)  # knowingly late synthetic push
            pub.issue_path(slots[0]).write_bytes(b'corrupt')
            with self.assertRaises(ValueError):
                pub.guard(root)


if __name__=='__main__':
    unittest.main()

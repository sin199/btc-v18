import unittest,tempfile,sys,random,copy,csv
from pathlib import Path
from core import *
import data,registry,runner,evaluate,leaderboard,baseline,collect
HERE=Path(__file__).resolve().parent
def fixtures(start,days=2,kind='fixture'):
    out=[]
    for k in VENUES:
        p=100.
        for i in range(days*288):
            t=start+i*F;old=p;p*=1+(0.001 if i%80<20 else -0.001 if i%80<40 else 0)
            out.append(dict(venue=k,t=t,o=old,h=max(old,p),l=min(old,p),c=p,v=10.,q=10*(p+old)/2,index=p,mark=p,available_ms=t+F,kind=kind,source_sha='a'*64))
    return out
def spec(start,end,ds=None,mode='historical',name='test'):
    return dict(experiment_id=name,participant='reviewer',model_id='momentum',mode=mode,start=start,end=end,venues=list(VENUES),lookback=13,cooldown=6,command=['python','model.py'],hypothesis='test only',training_last_label_ms=start-1,training_sources=['fixture declaration'],dataset_id=ds,valid_until=end)
class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.d=Path(self.tmp.name);self.start=ARCHIVE_END+DAY*4
    def tearDown(self):self.tmp.cleanup()
    def test_data(self):
        rows=fixtures(self.start);m=data.snapshot(self.d/'d',rows)
        self.assertEqual(data.load(self.d/'d')[0],m)
        with self.assertRaises(FileExistsError):data.snapshot(self.d/'d',rows)
        bad=copy.deepcopy(rows[0]);bad['c']+=99
        with self.assertRaises(ValueError):data.snapshot(self.d/'bad',[bad])
        with (self.d/'d/bars.jsonl').open('ab') as f:f.write(b' ')
        with self.assertRaises(ValueError):data.load(self.d/'d')
    def test_duplicate_conflict(self):
        r=fixtures(self.start)[0];q=dict(r,c=r['c']*.999,l=r['l']*.99)
        # independently valid conflicting bar
        with self.assertRaises(ValueError):data.snapshot(self.d/'conflict',[r,q])
    def test_asof(self):
        r=fixtures(self.start)[:15];r[-1]['features']={'x':dict(value=42,available_ms=r[-1]['t']+F+60001,source_sha='b'*64)}
        r[-2]['available_ms']=r[-1]['t']+2*F
        feed=runner.Feed(r);t=r[-1]['t'];h=feed.context('bn',t,15,t+F+60000)
        self.assertNotIn('x',h[-1]['features']);self.assertNotIn(r[-2]['t'],[x['t'] for x in h])
        self.assertTrue(all(x['t']<=t for x in h))
    def test_replay_evaluate(self):
        ds=self.d/'d';m=data.snapshot(ds,fixtures(self.start))
        s=spec(self.start,self.start+DAY*2,m['dataset_id']);root=registry.register(self.d/'lab',s,HERE/'models/momentum')
        self.assertEqual(runner.replay(root,ds,self.d/'one'),1152)
        runner.replay(root,ds,self.d/'two');self.assertEqual((self.d/'one').read_bytes(),(self.d/'two').read_bytes())
        r=evaluate.evaluate(root,ds,self.d/'one',self.d/'result')
        self.assertEqual(leaderboard.eligible(r),'HISTORICAL_ONLY')
        self.assertIsNone(next(iter(leaderboard.board([r]).values()))[0]['rank'])
        self.assertEqual(len(r['venues']['bn']['costs']),27)
        self.assertGreater(r['venues']['bn']['metrics']['alerts'],0)
        self.assertEqual(leaderboard.paired(r,r)['bn']['f1']['ci'],[0.,0.])
        # unauthorized alterations fail
        (root/'model/model.py').write_text('tamper')
        with self.assertRaises(ValueError):registry.open_registration(root)
    def test_prospective_guards(self):
        s=spec(self.start,self.start+DAY,mode='prospective')
        with self.assertRaises(ValueError):registry.register(self.d/'lab',s,HERE/'models/momentum',clock=lambda:self.start)
        root=registry.register(self.d/'lab',s,HERE/'models/momentum',clock=lambda:self.start-1000)
        ds=self.d/'d';data.snapshot(ds,fixtures(self.start,1))
        with self.assertRaises(ValueError):runner.record(root,ds,clock=lambda:self.start+F+1000)
        with self.assertRaises(ValueError):runner.seal(root,self.d/'sealed',clock=lambda:self.start)
        # genuine observed-labelled test fixture only on isolated test clock
        rows=fixtures(self.start,1,'observed');ds2=self.d/'obs';data.snapshot(ds2,[x for x in rows if x['t']<=self.start])
        runner.record(root,ds2,clock=lambda:self.start+F+1000)
        self.assertEqual(len(list((root/'sealed').glob('*.json'))),2)
        with self.assertRaises(ValueError):runner.record(root,ds2,clock=lambda:self.start+F+1000)
        runner.seal(root,self.d/'sealed',clock=lambda:self.start+DAY)
        with self.assertRaises(ValueError):evaluate.evaluate(root,ds2,self.d/'sealed',self.d/'early',clock=lambda:self.start)
        r=evaluate.evaluate(root,ds2,self.d/'sealed',self.d/'result',clock=lambda:self.start+DAY)
        self.assertEqual(leaderboard.eligible(r),'INSUFFICIENT')
    def test_events_costs(self):
        b={i*F:dict(c=100.,o=100.) for i in range(48)}
        for i in range(34,48):b[i*F]['c']=101.1
        e=evaluate.events(b,24*F,48*F);self.assertEqual([x['t'] for x in e],[34*F])
        a=[dict(t=24*F,side=1,hit=None),dict(t=25*F,side=1,hit=None)];evaluate.pair(b,a,e)
        self.assertEqual(e[0]['hit'],24*F);self.assertIsNone(a[1]['hit'])
        for s in [-1,1]:self.assertAlmostEqual(evaluate.net(100,100,s),-14)
    def test_baseline_package(self):
        p=self.d/'v18';baseline.deploy_package(p);self.assertEqual(len(read(p/'bn.json')['bank']),1024)
        self.assertFalse(read(p/'settings.json')['neutral'])
        self.assertTrue(read(HERE/'neutral_cuts.json')['bn']['cut']>0)
    def test_public_packet_fixture(self):
        t=self.start;end=t+F
        def packet(body):return dict(sent_ms=end+1,received_ms=end+3,body=body)
        swap=[t,'100','101','99','100','10',t+F-1,'1000',1,'5']
        idx=[t,'100','101','99','100','0',t+F-1]
        p=dict(venue='bn',responses=dict(clock=packet({'serverTime':end+2}),swap=packet([swap]),index=packet([idx]),mark=packet([idx]),funding=packet([])))
        rows,f=collect.normalize(p,'a'*64);self.assertEqual(len(rows),1);self.assertEqual(rows[0]['available_ms'],end+3);self.assertEqual(rows[0]['kind'],'observed');data.validate_bar(rows[0])
        # No partial candles admitted.
        p['responses']['clock']['body']['serverTime']=end-1
        self.assertFalse(collect.normalize(p,'a'*64)[0])
    def test_js_baseline_inference(self):
        import subprocess
        for neutral in (False,True):
            p=self.d/('neutral' if neutral else 'weighted');baseline.deploy_package(p,neutral)
            m=read(p/'bn.json');start=m['start']
            h=[]
            for j in range(289):
                t=start+(j-288)*F;p0=10000+j*.1
                h.append(dict(t=t,o=p0,h=p0+.1,l=p0-.1,c=p0,v=1.,q=p0,index=p0,mark=p0))
            req=dict(venue='bn',close_ms=start+F,history={'bn':h,'okx':[]})
            late=dict(req,close_ms=m['expires']+F)
            raw=subprocess.check_output(['node','model.mjs'],cwd=p,input=canonical(req)+canonical(late))
            r=[json.loads(x) for x in raw.splitlines()]
            self.assertEqual(r[0]['status'],'ready');self.assertIn(r[0]['side'],(-1,0,1));self.assertEqual(r[1]['status'],'missing')
    def test_failure(self):
        ds=self.d/'d';m=data.snapshot(ds,fixtures(self.start,1));s=spec(self.start,self.start+DAY,m['dataset_id'])
        pkg=self.d/'pkg';pkg.mkdir();(pkg/'model.py').write_text('raise RuntimeError("intentional failure")')
        root=registry.register(self.d/'lab',s,pkg)
        with self.assertRaises(Exception):runner.replay(root,ds,self.d/'dead')
        self.assertTrue(list((root/'failures').glob('*.json')))
        self.assertFalse((self.d/'dead').exists())
if __name__=='__main__':unittest.main(verbosity=2)

import unittest
from datetime import datetime,timezone
from .stream import empty,resume,step,DAY,MIN


class Replay(unittest.TestCase):
    def setUp(self):
        self.t=int(datetime(2025,6,1,tzinfo=timezone.utc).timestamp())*1000
        self.model=dict(panel='H',block=self.t,latest=self.t-DAY,W=[0.]*11,mu=[0.]*10,sd=[1.]*10)

    def test_duplicate_and_time_guards(self):
        state=empty()
        def act(t,now):
            return step(state,'H',t,now,[0.]*10,self.model)
        self.assertEqual(act(self.t,self.t+MIN)['reason'],'send')
        for t in [self.t,self.t-MIN,self.t+184*DAY]:
            with self.assertRaises(ValueError):
                act(t,t+MIN)
        with self.assertRaises(ValueError):
            act(self.t+MIN,self.t+MIN)
        self.assertEqual(state['seen'],self.t)

    def test_filter_and_preserve_cooldown(self):
        state=empty()
        for i in range(2):
            t=self.t+i*30*MIN
            step(state,'H',t,t+MIN,[0.]*10,self.model)
        for mode,n in [('sent_only',1),('full',2),('every_row',2),('empty',0)]:
            memory=resume(state,mode)
            self.assertEqual(len(memory['H']),n)
            self.assertEqual(memory['last'],self.t)

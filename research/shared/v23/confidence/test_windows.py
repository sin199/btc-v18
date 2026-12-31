from unittest import TestCase, main
from windows import DAY, STEP, START, FIELD, WINDOW, field, stages, windows


class TestStages(TestCase):
    def test_funnel(self):
        calls = {
            1: (1,1,3,1,True,'strength'),
            2: (1,-1,4,1,True,'alignment'),
            3: (1,1,4,1,True,'spacing'),
            4: (1,1,4,0,False,'quota'),
            5: (-1,-1,4,0,False,'guard'),
            6: (1,1,4,-1,False,'guard'),
            7: (1,1,4,1,True,'admitted'),
            8: (-1,-1,4,-1,True,'admitted'),
            9: (1,1,4,1,True,'admitted')
        }
        a = {7: dict(side=1,status='deviation'),8:dict(side=-1,status='filled',net=0.0),
             9:dict(side=1,status='filled',net=0.5)}
        answer, ticks = stages(calls, a)
        self.assertEqual(list(answer['passed'].values()), [9,8,7,6,5,3,2,1,6,1,1])
        self.assertEqual(ticks[8],(True, True, True, False))
        self.assertEqual(answer['results'], {'filled':2, 'deviation':1})
        for b in [{}, {**a, 7: dict(side=-1,status='deviation')}, {**a,8:dict(side=-1,status='filled')},
                  {**a,10:a[9]}]:
            with self.assertRaises(ValueError):
                stages(calls, b)
        for r in [(1,1,2,1,True,'strength'),(1,1,4,1,True,'guard'),(1,-1,4,-1,False,'quota'),
                  (1,1,4,1,True,'strength'),(1,1,4,1,True,'other')]:
            with self.assertRaises(ValueError):
                stages({1:r}, {})

    def test_clocks(self):
        base = START + 17*3600000
        tape = {base + i*STEP:(False,)*4 for i in range(288*4)}
        for j in (0, 10, 20, 200, 239):
            tape[base+j*STEP]=(True,j==239,j==239,False)
        tape[base+240*STEP]=(True,)*4
        del tape[base+DAY+239*STEP]
        w = windows(tape, days=4)
        self.assertEqual((w['n'],w['complete']),(3,2))
        self.assertEqual(w['rows'][0]['date'], '2025-12-16')
        self.assertEqual(w['bins']['selected'], [1,0,0,0,1])
        self.assertEqual(w['bins']['admitted'], [1,1,0,0,0])
        self.assertEqual(w['bins']['filled'], [1,1,0,0,0])
        self.assertEqual(w['bins']['won'], [2,0,0,0,0])
        self.assertEqual(w['rows'][1]['present'],239)
        self.assertNotIn('selected', w['rows'][1])

    def test_sealed_window_only(self):
        rows=[dict(t=FIELD+i*STEP,missing=True) for i in range(WINDOW)]
        rows[-1]=dict(t=rows[-1]['t'],before=False,timely=True,tag='admitted',
            calls=[dict(h=h,c1=-1,g2=-1,level=4,group='select') for h in (30,45,60)])
        p=dict(partial=False,root='3d63d9654854da9095491b991b1cbcef3ff19258',tip='fixture',
               observations=rows,plans=[dict(model='c1',side=-1,status='unproven',t=rows[-1]['t'])],
               entries={'c1':dict(n=1,net=dict(n=0,wins=0))})
        v=field(p)
        self.assertEqual(v['plans_before_open'],0)
        self.assertEqual(v['passed']['admitted'],1)
        self.assertEqual(v['missing'],239)
        with self.assertRaises(ValueError):
            field({**p,'partial':True})
        with self.assertRaises(ValueError):
            field({**p,'observations':rows[:-1]})
        rows[-1]['before']=True
        with self.assertRaises(ValueError):
            field(p)


if __name__=='__main__':
    main()

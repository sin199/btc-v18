import io
import unittest
from hashlib import sha256
import numpy as np
from near.readback import decode
from near.tape import schedule
from .calendar import url
from .files import utc, MIN
from .tape import seconds, key


class Tape(unittest.TestCase):
    def test_overlap_and_midnight(self):
        d=utc('2022-07-02')
        x=schedule([d-23*MIN,d-8*MIN])
        self.assertEqual(list(x),['2022-07-01','2022-07-02'])
        self.assertEqual([len(seconds(s)) for s in x.values()],[23*60,29*60])

    def test_locked_dates(self):
        for day in ['2026-12-01','2021-11-30','../2024-01-01']:
            with self.assertRaises(ValueError):
                url(day)

    def test_cache_identity(self):
        i=('2021-12-25','url','a',[(0,0,2,0)])
        self.assertNotEqual(key(i),key(i[:3]+([(0,0,3,0)],)))

    def test_first_last_and_tied_timestamp(self):
        d=utc('2023-01-01')
        a=(f'4,100.20,0.02,0,{d},true\n'
           f'5,100.23,0.013,0,{d},false\n'
           f'7,100.19,0.001,0,{d+5},false\n').encode()
        got=decode(io.BytesIO(a),[0,1],d)
        expected=np.array([[d,10020,10023,10019,10019,14,20,3,2,d,10023,d,10020,1],[0]*14],dtype='<i8')
        self.assertEqual(got,(3,3,1,0,2,sha256(expected.tobytes()).hexdigest()))

    def test_reject_backward(self):
        d=utc('2024-05-01')
        a=(f'1,30,1,0,{d+5},true\n2,30,1,0,{d},true\n').encode()
        with self.assertRaises(ValueError):
            decode(io.BytesIO(a),[0],d)

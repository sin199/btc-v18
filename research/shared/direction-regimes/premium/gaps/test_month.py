"""Synthetic parser tests. No network, market, or fitted scores."""
from io import BytesIO
from pathlib import Path
import subprocess
import tempfile
import unittest

from .month import extract,decode
from ..files import PARENT,utc


def lines(steps):
    base=utc('2023-01-23')
    body=['id,price,qty,quote_qty,time,is_buyer_maker']
    for ix,ms in enumerate(steps,1):
        body.append(f'{ix},10200.00,0.001,10.200,{base+ms},false')
    return BytesIO(('\n'.join(body)+'\n').encode())


class DayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        cls.home=Path(cls.tmp.name)
        for name,source in [('day',Path(__file__).with_name('day.cpp')),('decode',PARENT/'spot/prints/decode.cpp')]:
            subprocess.run(['g++','-O2','-std=c++17','-Wall','-Wextra','-Werror',str(source),
                            '-o',str(cls.home/name)],check=True)
        cls.parser=cls.home/'day'
        cls.day='2023-01-23'

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_dates(self):
        data,m=extract(lines([-1,0,0,86_399_999,86_400_000]),self.parser,self.day)
        self.assertEqual(m,[5,3,0])
        self.assertEqual([int(t.split(b',')[0]) for t in data],[2,3,4])

    def test_empty(self):
        data,counts=extract(lines([-1,86_400_000]),self.parser,self.day)
        self.assertEqual((data.read(),counts),(b'',[2,0,0]))

    def test_unsorted(self):
        with self.assertRaises(ValueError):
            extract(lines([20,10]),self.parser,self.day)

    def test_wrong_month(self):
        with self.assertRaises(ValueError):
            extract(lines([11*86_400_000]),self.parser,self.day)

    def test_both_decoders(self):
        item=(self.day,'test','test',[(None,0,3,None)])
        x,n=decode(lines([-1,0,99,2000,3000]),self.parser,self.home/'decode',item,'test','test',0)
        self.assertEqual(n['day_rows'],4)
        self.assertEqual(n['selected'],3)
        self.assertEqual(x[:,7].tolist(),[2,0,1])
        self.assertEqual(n['seconds_sha'],n['decimal_sha'])

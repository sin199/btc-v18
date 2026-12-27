from io import BytesIO
from pathlib import Path
import subprocess
import tempfile
import unittest
from .month import extract
from ..files import utc


class Order(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory()
        cls.bin=Path(cls.temp.name)/'partition'
        subprocess.run(['g++','-std=c++17','-O2','-Wall','-Wextra','-Werror',
                        str(Path(__file__).with_name('order.cpp')),'-o',str(cls.bin)],check=True)
        cls.day='2023-01-23'

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def read(self,items):
        f=BytesIO()
        for i,ms in items:
            f.write(f'{i},100,1,100,{utc(self.day)+ms},true\n'.encode())
        f.seek(0)
        data,stats=extract(f,self.bin,self.day)
        return [int(s.split(b',')[0]) for s in data],stats

    def test_other_days_mixed(self):
        ids,m=self.read([(30,95_000_000),(3,0),(31,96_000_000),(4,8)])
        self.assertEqual(ids,[3,4])
        self.assertEqual(m[:6],[4,2,3,2,2,2])
        self.assertEqual(m[10:],[0,0,0,0])

    def test_same_day_mixed(self):
        ids,m=self.read([(30,120),(3,0),(4,0)])
        self.assertEqual(ids,[3,4,30])
        self.assertEqual(m[10:],[1,1,1,1])

    def test_reject_duplicates_and_conflicts(self):
        for case in [[(1,0),(1,0)],[(2,1),(1,2)],[(3,999999999)]]:
            with self.assertRaises(ValueError):
                self.read(case)

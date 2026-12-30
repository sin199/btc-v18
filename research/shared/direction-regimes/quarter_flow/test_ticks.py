from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import unittest
from zipfile import ZipFile

from .quarter_ticks import HERE, aggregate
from .recover import fold


class TestTicks(unittest.TestCase):
    def test_strict_and_repeat_recovery(self):
        with TemporaryDirectory() as td:
            dst = Path(td)
            program = dst/"decoder"
            subprocess.run(["g++", "-std=c++17", str(HERE/"quarter_ticks.cpp"), "-o", str(program)], check=True)
            raw = dst/"source.zip"
            clean = dst/"clean.zip"
            x = b"1,29999,0.007,200,1701388800001,true\n"
            y = b"2,29998,0.002,60,1701388800001,false\n"
            z = b"4,30000,0.001,30,1701388923000,false\n"
            with ZipFile(raw, "w") as zip_file:
                zip_file.writestr("source.csv", x+x+y+z)
            with self.assertRaisesRegex(ValueError, "order"):
                aggregate(raw, program, 1701388800000, 3, 1000)
            removed, _ = fold(raw, clean)
            self.assertEqual(removed, 1)
            a, gaps = aggregate(clean, program, 1701388800000, 3, 1000)
            self.assertEqual(gaps, 1)
            self.assertEqual(a.tolist(), [[9, 2, 2, 1701388800001], [0, 0, 0, 0],
                                         [1, 1, 1, 1701388923000]])
            wrong = dst/"conflict.zip"
            with ZipFile(wrong, "w") as zf:
                zf.writestr("conflict.csv", x+x.replace(b"0.007", b"0.008"))
            with self.assertRaisesRegex(ValueError, "no adjacent"):
                fold(wrong, dst/"reject.zip")


if __name__ == "__main__":
    unittest.main()

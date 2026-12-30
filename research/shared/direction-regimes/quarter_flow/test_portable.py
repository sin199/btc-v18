from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from .portable import pins, witness


class TestPortable(unittest.TestCase):
    def test_altered_file_fails(self):
        with TemporaryDirectory() as t:
            base = Path(t)
            (base/"numbers").write_text("1")
            (base/"X.sha256").write_text("0"*64+"  numbers\n")
            with self.assertRaisesRegex(ValueError, "^numbers$"):
                pins(base)

    def test_artificial_ceiling_and_corrupt_counts(self):
        vals = [(1, 1, 1, 1)]*7 + [(-1, -1, -1, -1)]*5
        row = dict(outcomes=[[-1]*4, [1]*4], available=[5, 7], kept=[3, 7],
                   certificate=dict(unit=7, weights=[1, 0, 0, 0]))
        self.assertEqual(witness(vals, (0, 1), row)["ceiling"], 10)
        for fake in ([4, 7], [0, 7], [-1, 7], [3, 8]):
            with self.assertRaises(ValueError):
                witness(vals, (0, 1), dict(row, kept=fake))
        with self.assertRaises(ValueError):
            witness(vals, (0, 1), dict(row, certificate=dict(unit=7, weights=[0]*4)))

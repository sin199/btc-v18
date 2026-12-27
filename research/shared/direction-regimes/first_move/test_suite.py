from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from .reproduce import match
from .train import ROOT


class Completeness(unittest.TestCase):
    def test_wrong_bytes_and_extra_rows(self):
        with TemporaryDirectory() as tmp:
            workspace=Path(tmp)
            probe=workspace/'count_check.json'
            probe.write_bytes((ROOT/probe.name).read_bytes())
            self.assertEqual(len(match(workspace,probe.name)),1)
            probe.write_bytes(probe.read_bytes()+b' ')
            with self.assertRaisesRegex(ValueError,'byte mismatch'):
                match(workspace,probe.name)
            folder=workspace/'bounds/results'
            folder.mkdir(parents=True)
            for src in (ROOT/'bounds/results').iterdir():
                (folder/src.name).write_bytes(src.read_bytes())
            self.assertEqual(len(match(workspace,'bounds/results')),2)
            (folder/'unexpected.csv').write_text('a,b\n')
            with self.assertRaisesRegex(ValueError,'unexpected output list'):
                match(workspace,'bounds/results')

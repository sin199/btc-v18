from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from .release import content,evidence


class ReleaseTests(TestCase):
    def test_output_identity_and_completeness(self):
        with TemporaryDirectory() as folder:
            p=Path(folder)
            a=p/'z.csv'
            a.write_text('one')
            d=content(a)
            files={'z.csv':d}
            expected=list(files.items())
            self.assertEqual(evidence(p,files,expected),files)
            for attempt in [[],expected*2,[('z.csv','0'*64)],[('another.csv',d)]]:
                with self.assertRaises(ValueError):
                    evidence(p,files,attempt)
            a.write_text('two')
            with self.assertRaises(ValueError):
                evidence(p,files,expected)

    def test_reject_external_input(self):
        with TemporaryDirectory() as folder:
            p=Path(folder)
            (p/'sub').mkdir()
            (p/'z').write_text('x')
            d=content(p/'z')
            files={'../z':d}
            with self.assertRaises(ValueError):
                evidence(p/'sub',files,files.items())

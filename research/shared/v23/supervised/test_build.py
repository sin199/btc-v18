"""Both website editions share price handling, simulation, inference and weights."""
import contextlib
import io
from pathlib import Path
import re
import tempfile
import unittest

from build_live import build, direction_page


class StaticSites(unittest.TestCase):
    def test_dist(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            folders = Path(tmp)/'desk', Path(tmp)/'direction'
            build(folders[0])
            build(folders[1], direction=True)
            self.assertEqual({f.name for f in folders[0].iterdir()}, {f.name for f in folders[1].iterdir()})
            for path in folders[0].iterdir():
                if path.name != 'index.html':
                    self.assertEqual(path.read_bytes(), (folders[1]/path.name).read_bytes())
            for path in folders[1].glob('*.mjs'):
                for dependency in re.findall(r"""from ['"]\./([^'?"#]+)""", path.read_text(encoding='utf-8')):
                    self.assertTrue((folders[1]/dependency).is_file(), dependency)
            a, b = [(folder/'index.html').read_text(encoding='utf-8') for folder in folders]
            self.assertEqual(direction_page(a), b)
            self.assertIn('<h1>V23 方向与核验</h1>', b)
            self.assertLess(b.index('id="audit-heading"'), b.index('id="paper-heading"'))
            self.assertNotIn('direction-site', a)
            self.assertIn('class="direction-site"', b)
            for html in [a, b]:
                ids = re.findall(r' id="([^"]+)"', html)
                self.assertEqual(len(ids), len(set(ids)))
                for key in ['trade-price','trade-status','trade-age','trade-last','trade-id',
                            'trade-help','trade-received','trade-page','trade-checked','trade-time-row',
                            'timing-30','timing-45','timing-60','timing-count','timing-2-rate']:
                    self.assertIn(key, ids)
                for item in re.findall(r'(?:href|src)="\./([^?#"]+)', html):
                    self.assertTrue((folders[1]/item).is_file(), item)
            self.assertEqual(sorted(re.findall(r' id="([^"]+)"',a)),sorted(re.findall(r' id="([^"]+)"',b)))

    def test_fail_closed(self):
        with self.assertRaises(ValueError):
            direction_page('<body><h1>Unexpected template</h1></body>')


if __name__ == '__main__':
    unittest.main()

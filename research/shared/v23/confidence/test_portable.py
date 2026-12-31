"""Test the packaged panel and static HTTP handler without starting a server."""
from contextlib import redirect_stdout
import csv
import json
from hashlib import sha256
from html.parser import HTMLParser
from io import BytesIO, StringIO
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit
from zipfile import ZipFile
import re
import subprocess
import sys
import tempfile
import unittest

import portable
from start import Panel, assets


class Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links, self.ids = [], []

    def handle_starttag(self, tag, attrs):
        for k, v in attrs:
            if k in ('src', 'href') and v.startswith('./') and len(v) > 2:
                self.links.append(urlsplit(v).path[2:])
            if k == 'id':
                self.ids.append(v)


def handle(files, route, host='127.0.0.1:8723', method='GET'):
    # Exercise the same GET, HEAD and error paths in memory.
    sink = BytesIO()
    packet = (method+' '+route+' HTTP/1.1\r\nHost: '+host+'\r\nConnection: close\r\n\r\n').encode()
    request = SimpleNamespace(makefile=lambda *_: BytesIO(packet), sendall=sink.write)
    Panel(request, ('127.0.0.1', 1), SimpleNamespace(server_port=8723, files=files))
    header, body = sink.getvalue().split(b'\r\n\r\n', 1)
    return int(header.split()[1]), header, body


class Pack(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.root = root/'V23-C1'
        with redirect_stdout(StringIO()):
            portable.prepare(root/'one.zip')
            portable.prepare(root/'two.zip')
        if (root/'one.zip').read_bytes() != (root/'two.zip').read_bytes():
            raise AssertionError('non-reproducible bundle')
        with ZipFile(root/'one.zip') as zf:
            if zf.testzip() is not None:
                raise AssertionError('zip validation failed')
            zf.extractall(root)
        cls.files = assets(cls.root)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_panel(self):
        run = subprocess.run([sys.executable, '-B', 'start.py', '--check'], cwd=self.root,
                             capture_output=True, text=True, check=True)
        self.assertIn(str(len(self.files)), run.stdout)
        for name, (mime, data) in self.files.items():
            code, headers, raw = handle(self.files, '/'+name+'?v=c1')
            self.assertEqual(code, 200)
            self.assertIn(mime.encode(), headers)
            self.assertEqual(raw, data)
            if name.endswith('.html'):
                tags = Tags()
                tags.feed(raw.decode())
                self.assertEqual(len(tags.ids), len(set(tags.ids)), name)
                self.assertFalse(set(tags.links)-set(self.files), name)
            if name.endswith('.mjs'):
                for path in re.findall(r"""from\s+['"](\./[^'"]+)['"]""", raw.decode()):
                    self.assertIn(urlsplit(path).path[2:], self.files)
                subprocess.run(['node', '--check', self.root/'panel'/name], check=True)
        self.assertEqual(handle(self.files, '/')[2], self.files['index.html'][1])
        self.assertIn(b'Content-Security-Policy', handle(self.files, '/')[1])
        self.assertEqual(handle(self.files, '/index.html', method='HEAD')[2], b'')
        self.assertEqual(handle(self.files, '/app.mjs?v=c1')[0], 200)
        self.assertIn(sha256(self.files['bands.json'][1]).hexdigest().encode(), self.files['advisor.mjs'][1])
        for v in ('okx', 'bn'):
            for prefix, module in [('c1-', 'confidence'), ('d1-', 'direction'), ('d6-', 'd6'),
                                   ('local-', 'local'), ('q1-', 'opportunity'), ('', 'app')]:
                obj = self.files[prefix+v+'.json'][1]
                self.assertIn(sha256(obj).hexdigest().encode(), self.files[module+'.mjs'][1])

    def test_isolation(self):
        for path in ['/.git/config', '/start.py', '/panel', '/../SHA256SUMS',
                     '/review/verify_window.py', '/review/new-window/field.json',
                     '/%2e%2e/start.py', '/panel/../index.html', 'https://example.invalid/app.mjs']:
            self.assertEqual(handle(self.files, path)[0], 404)
        self.assertEqual(handle(self.files, '/', 'example.invalid')[0], 403)
        self.assertEqual(handle(self.files, '/', method='POST')[0], 501)

    @unittest.skipUnless((portable.HERE/'new-window').exists(), 'waiting for sealed evidence')
    def test_review(self):
        base = self.root/'review'
        for script in ('verify_window.py', 'review_export.py'):
            run = subprocess.run([sys.executable, '-S', '-B', script], cwd=base,
                                 capture_output=True, text=True, check=True)
            self.assertIn('240', run.stdout)
        with (base/portable.CSV_NAME).open(encoding='utf-8-sig', newline='') as fp:
            rows = list(csv.DictReader(fp))
        field = json.loads((base/'new-window'/'field.json').read_bytes())
        summary = json.loads((base/'new-window'/'summary.json').read_bytes())
        self.assertEqual([int(r['序号']) for r in rows], list(range(1,241)))
        self.assertEqual(rows[0]['收盘时刻（北京时间）'], '2026-12-31 01:00:00.000')
        self.assertEqual(rows[-1]['收盘时刻（北京时间）'], '2026-12-31 20:55:00.000')
        self.assertEqual(sum(r['签发状态']=='已签发' for r in rows), summary['observed'])
        for r, slot in zip(rows, field['observations'], strict=True):
            self.assertEqual(r['批次提交'], field['batches'][slot['batch']-1]['commit'])
            if slot.get('missing'):
                self.assertTrue(all(not r[name] for name in list(r)[3:-2]))
            else:
                self.assertEqual(float(r['起价']), slot['price'])
                self.assertEqual(r['早于下次开盘']=='是', slot['before'])
        for h in ('30', '45', '60'):
            for key, column in [('select','精选'),('g2','G2')]:
                values = [r[h+'分'+column+'命中'] for r in rows if r[h+'分'+column+'命中']]
                stat = summary['directions'][h]['all'][key]
                self.assertEqual((len(values), values.count('1')), (stat['n'], stat['hits']))
        self.assertEqual(sum(x['原版模拟计划'] not in ('', '无') for x in rows),
                         field['entries']['original']['n'])

    def test_tamper(self):
        file = self.root/'panel'/'c1-okx.json'
        original = file.read_bytes()
        try:
            file.write_bytes(original+b' ')
            with self.assertRaises(ValueError):
                assets(self.root)
        finally:
            file.write_bytes(original)


if __name__ == '__main__':
    unittest.main()

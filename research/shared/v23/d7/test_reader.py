"""Generated report safety, quoting, time and interactive filter checks on synthetic data."""
import json
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import reader_page as web
from test_workbook import demo


class Reader(unittest.TestCase):
    def test_safe_json(self):
        v={'stamp':'</script><img src="https://example.org">&\u2028'}
        encoded=web.safe(v)
        self.assertNotIn('<',encoded)
        self.assertNotIn('&',encoded)
        self.assertEqual(json.loads(encoded),v)

    def test_private_preview(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            synthetic=demo(root)
            with self.assertRaises(ValueError):
                web.render(synthetic)
            doc=synthetic['report']
            doc['summary']['final']=False
            doc['outcome']['passed']=None
            for clock in ['delay2','delay5']:
                doc['outcome'][clock]['passed']=None
            with self.assertRaises(ValueError):
                web.render(synthetic,commit='0'*40,root=root)
            body=web.render(synthetic).decode()
            self.assertIn('内部测试',body)
            self.assertNotIn('https://',body)
            self.assertNotIn('@@',body)
            page=root/'local.html'
            page.write_text(body,encoding='utf8')
            result=json.loads(subprocess.check_output(['node',web.HERE/'test_reader.mjs',page]))
            self.assertEqual(result['tests'],576)
            self.assertEqual(result['downloads'],96)

    def test_gate_and_export_links(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            data=demo(root)
            with patch.object(web,'public_links',return_value=('example','0'*64)):
                view=web.render(data,commit='b'*40,root=root).decode()
            self.assertIn('未通过预设条件',view)
            self.assertNotIn('内部试算',view)
            self.assertNotIn('待到期',view.split('<script')[0])
            payload=json.loads(re.search(r'id="dataset">([^<]+)</script>',view).group(1))
            self.assertEqual(payload['report'],data['report'])
            with self.assertRaises(ValueError):
                web.public_links('HEAD',root)


if __name__=='__main__':
    unittest.main()

"""Small offline negative controls and tables. None of these are signals."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import evidence as m
import evidence_rows as tab


def save(root,name,record):
    p=root/name
    p.parent.mkdir(parents=True,exist_ok=True)
    content=(json.dumps(record)+'\n').encode()
    p.write_bytes(content)
    return m.digest(content)


def mock_issue(root):
    bar=tab.FIRST
    issued=bar+9001
    asset=f'okx-{bar}.json'
    start=save(root,'attempts/'+str(bar)+'-1.json',{'slot':1,'bar':bar,'attempt':1})
    h=save(root,'issues/'+asset,dict(bar=bar,slot=1,issued=issued,g3={},venue='okx',
                symbol='BTC-USDT-SWAP',attempt=1,startSha=start))
    save(root,'receipts/'+asset,dict(bar=bar,valid=True,issued=issued,saved=issued+20,
                                    savedExchange=issued+31,hash=h))
    return h,issued


class Attachments(unittest.TestCase):
    def test_requests(self):
        body='{"code":"0","data":[],"msg":""}'
        record={'url':'https://www.okx.com/api/v5/public/time','requested':tab.FIRST,
                'status':200,'received':tab.FIRST+100,'body':body,'sha256':m.digest(body.encode())}
        def wrap(v):
            return json.dumps({'source':[v]}).encode()
        self.assertIn('source',m.check_attachment(wrap(record),'errors'))
        for change in [{'url':'https://example.org/api/v5/public/time'},
                        {'url':record['url']+'?user=2'}, {'hdr':{}},{'headers':{}},
                        {'body':'<html></html>'},{'sha256':'broken'}]:
            with self.assertRaises(ValueError):
                m.check_attachment(wrap({**record,**change}),'errors')
        for value in [b'{"arbitrary":"contents"}',b'{"reason":"Bearer fake"}',
                      b'{"reason":"a@example.invalid"}',b'{"reason":"<script>"}']:
            with self.assertRaises(ValueError):
                m.check_attachment(value,'errors')
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            save(root,'unrelated.json',{'arbitrary':True})
            save(root,'errors/'+str(tab.FIRST)+'-1.json',{'source':[{**record,'body':'not an exchange reply'}]})
            files,omitted=m.select_attachments(root)
            self.assertEqual(files,{})
            self.assertEqual(len(omitted),1)
            self.assertNotIn('reply',str(omitted))
            save(root,'pairs/unknown.json',{})
            with self.assertRaisesRegex(ValueError,'attachment name'):
                m.select_attachments(root)

    def test_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            h,t=mock_issue(root)
            orig=tab.issue_list(root,t+50)
            self.assertEqual(len(orig.splitlines()),266)
            self.assertIn(b'no auxiliary',orig)
            self.assertNotIn(b'missed',orig)
            self.assertIn(b'missed',tab.issue_list(root,t+500000))
            files,omitted=m.select_attachments(root)
            self.assertEqual((len(files),len(omitted)),(3,0))
            with patch.object(m.time,'time_ns',return_value=t*1000000):
                with self.assertRaisesRegex(ValueError,'still open'):
                    m.write_index(root,root/'locked.tsv')
            f=root/'attempts'/f'{tab.FIRST}-1.json'
            f.write_text('{}')
            with self.assertRaisesRegex(ValueError,'attempt digest'):
                m.select_attachments(root)
            f=root/'issues'/f'okx-{tab.FIRST}.json'
            f.write_bytes(f.read_bytes()+b' ')
            with self.assertRaisesRegex(ValueError,'receipt'):
                tab.issue_list(root,t+50)

    def test_pairs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            h,t=mock_issue(root)
            ref={'bar':tab.FIRST,'issued':t,'offset':0,'due':t,'issueSha256':h,
                 'previous':{'t':t-1,'id':100,'price':52000.1},
                 'next':{'t':t+15000,'id':101,'price':52000.1},'pages':[{'received':t+21000}]}
            path=f'pairs/{tab.FIRST}-00.json'
            save(root,path,ref)
            table,status=tab.tables(root,t+30000)
            self.assertEqual(status,{'verified':1,'pending':17})
            self.assertEqual(len(table['trades.csv'].splitlines()),19)
            self.assertIn(b'15000,',table['trades.csv'])
            self.assertEqual(tab.tables(root,t+70*60000)[1],{'verified':1,'missing':17})
            for item in [{'previous':dict(ref['previous'],id=99)}, {'due':t-1},
                         {'next':dict(ref['next'],t=t+15001)}, {'issueSha256':'unlinked'}]:
                save(root,path,{**ref,**item})
                with self.assertRaises(ValueError):
                    tab.tables(root,t+30000)

    def test_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            sha=save(root,'file.json',{'test':'demo'})
            page=root/'SHA256SUMS'
            page.write_text(sha+'  file.json\n')
            self.assertEqual(m.verify_manifest(root),1)
            page.write_text(sha+'  ../file.json\n')
            with self.assertRaises(ValueError):
                m.verify_manifest(root)
            page.write_text(sha+'  file.json\n')
            extra=root/'stray.json'
            extra.write_text('unknown')
            with self.assertRaises(ValueError):
                m.verify_manifest(root)
            extra.unlink()
            (root/'file.json').write_text('changed')
            with self.assertRaisesRegex(ValueError,'changed'):
                m.verify_manifest(root)


if __name__=='__main__':
    unittest.main()

"""Check newly matured marks before the next full 5-minute snapshot, without issuing new calls."""
import csv
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys
from journal import M,read


def settle(src,extra,dest):
    rows = read(src)
    end = max(int(r['t']) for r in rows)
    assert dest!=src
    raw = gzip.decompress(extra.read_bytes())
    bars = json.loads(raw)
    assert [x[0] for x in bars]==list(range(end,end+M*len(bars),M))
    assert all(b[6]==b[0]+M-1 for b in bars)
    minute = {b[0]:float(b[4]) for b in bars}
    new = []
    for r in rows:
        if r['venue']!='bn' or r['side']=='0':
            continue
        for clock,lag in [('d',1),('fresh',6),('later',31)]:
            for h in ([30] if clock=='later' else [30,45,60]):
                arrival = int(r['t'])+(lag+h)*M
                if arrival-M not in minute:
                    continue
                entry = float(r[clock+'_entry'])
                close = minute[arrival-M]
                assert r[clock+str(h)]==''
                new.append([r['venue'],r['t'],clock,h,arrival,r['side'],entry,close,
                            int(int(r['side'])*(close-entry)>0),sha256(raw).hexdigest()])
    with dest.open('x') as fp:
        w = csv.writer(fp,lineterminator='\n')
        w.writerow(['venue','original_ms','clock','minutes','due_ms','side','entry','close','right','source_sha256'])
        w.writerows(new)


if __name__=='__main__':
    settle(*map(Path,sys.argv[1:]))

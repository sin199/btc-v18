"""Retry incomplete OKX windows with a wider page; keep all first attempt statuses."""
from pathlib import Path
import argparse
import json
from urllib.error import URLError

from evidence import ROOT, MINUTE, STEP, read, pd, validated, calls, boundaries
from collect import source, extract, fetch

def run(out):
    need = boundaries(calls())
    failed = ROOT/'prices'
    src = read(failed/'sources.csv')
    original = read(failed/'bars.csv')
    extra = []
    attempts = []
    for idx, row in src[src.status != 'ok'].iterrows():
        venue, start = row.venue, int(row.parent)
        assert venue == 'okx'
        for minutes in (5, 15, 60):
            base, _ = source(venue, start+minutes*MINUTE)
            url = base.split('&limit=')[0] + '&limit=' + str(minutes+10)
            try:
                rows, sha, _ = extract(venue, start, fetch(url), None, url)
                section = [r for r in rows if start <= int(r[0]) < start+STEP]
                if [int(r[0]) for r in section] != list(range(start,start+STEP,MINUTE)):
                    raise ValueError('missing minute')
                src.loc[idx, ['status','url','response_sha256']] = ['ok',url,sha]
                extra.extend((venue, start, *r[:5]) for r in section)
                attempts.append([start,url,'ok',sha])
                break
            except (URLError, TimeoutError, ValueError) as error:
                attempts.append([start,url,str(error),''])
    out.mkdir(parents=True, exist_ok=False)
    src.to_csv(out/'sources.csv', index=False)
    pd.DataFrame(attempts,columns=['parent','url','status','sha256']).to_csv(out/'retry.csv',index=False)
    with (out/'bars.csv').open('x') as f:
        f.write((failed/'bars.csv').read_text())
        pd.DataFrame(extra,columns=original.columns).to_csv(f,index=False,header=False)
    print(validated(out,need)[1].status.value_counts())

if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('out', type=Path)
    run(parser.parse_args().out)

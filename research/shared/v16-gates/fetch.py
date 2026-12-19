"""Point-in-time public BTCUSDT kline inputs used by V16. No authentication."""
import csv, gzip, hashlib, json, subprocess, time
from pathlib import Path

CUT = 1797642000000  # 2026-12-19 09:00 Beijing
H = 3600000


def run(d):
    assert time.time()*1000>CUT+90000
    d.mkdir()
    files = []
    for name,size,width,n in [('four','4h',4*H,540),('day','1d',24*H,320),('hour','1h',H,400),
                              ('spot','1h',H,400),('quarter','15m',H//4,960)]:
        end = CUT//width*width
        base = 'https://data-api.binance.vision/api/v3' if name=='spot' else 'https://fapi.binance.com/fapi/v1'
        url = f'{base}/klines?symbol=BTCUSDT&interval={size}&startTime={end-n*width}&endTime={end-1}&limit={n}'
        blob = subprocess.check_output(['curl','-fsS','--max-time','30','--retry','2',url])
        bars = json.loads(blob)
        assert len(bars)==n and all(b[0]==end+(i-n)*width and b[6]==b[0]+width-1 for i,b in enumerate(bars))
        path = d/(name+'.json.gz')
        path.write_bytes(gzip.compress(blob,mtime=0))
        files.append([name,n,end,url,hashlib.sha256(blob).hexdigest()])
        print(name,n,bars[-1][4],flush=True)
    with (d/'sources.csv').open('x') as f:
        w = csv.writer(f,lineterminator='\n')
        w.writerow(['name','count','end','url','sha256'])
        w.writerows(files)


if __name__=='__main__':
    run(Path('inputs'))

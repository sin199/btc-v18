"""Only public Binance futures bars. Never overwrite the frozen reference set."""
import gzip, json, hashlib, csv, subprocess, sys, time
from pathlib import Path

out=Path(sys.argv[1])
out.mkdir()
cut=1797642000000
F=300000
assert time.time()*1000>cut
inventory=[]
# First analysis cut matches the prior V16 seven-day sample. Retain one
# preceding 5m frame plus 259 bars of V15/V17 warm-up history.
for k,endpoint in [('swap','klines'),('idx','indexPriceKlines'),('mark','markPriceKlines')]:
    param='pair' if k=='idx' else 'symbol'
    total=288*7+260
    begin=cut-total*F
    for i in range(0,total,950):
        a=begin+i*F
        n=min(950,total-i)
        url=f'https://fapi.binance.com/fapi/v1/{endpoint}?{param}=BTCUSDT&interval=5m&startTime={a}&endTime={a+n*F-1}&limit={n}'
        data=subprocess.check_output(['curl','-fsS','--max-time','25','--retry','2',url])
        bars=json.loads(data)
        assert len(bars)==n and all(b[0]==a+j*F and b[6]==b[0]+F-1 for j,b in enumerate(bars))
        name=f'{k}-{i}.json.gz'
        (out/name).write_bytes(gzip.compress(data,mtime=0))
        inventory.append([name,k,a,n,url,hashlib.sha256(data).hexdigest()])
        print(name,len(bars),bars[-1][4],flush=True)
with (out/'sources.csv').open('x') as f:
    w=csv.writer(f,lineterminator='\n')
    w.writerow(['file','key','start','n','url','sha256'])
    w.writerows(inventory)

"""Optional re-fetch to a NEW directory. Never overwrite the incident snapshots."""
import argparse
import json
from pathlib import Path
import subprocess
import time

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('destination', type=Path)
out = parser.parse_args().destination
out.mkdir(exist_ok=False)

def read(venue, minutes, end, limit):
    if venue == 'okx':
        url = ('https://www.okx.com/api/v5/market/history-candles?instId=BTC-USDT-SWAP'
               f'&bar={minutes}m&after={end}&limit={limit}')
    else:
        url = ('https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT'
               f'&interval={minutes}m&endTime={end-1}&limit={limit}')
    raw = subprocess.check_output(['curl', '-sfS', '--max-time', '20', url])
    time.sleep(.55)
    data = json.loads(raw)
    if venue == 'okx':
        assert data['code'] == '0'
    rows = data['data'][::-1] if venue == 'okx' else data
    assert len(rows) == limit and int(rows[-1][0])+minutes*60000 == end
    return raw, rows

for venue in ('okx','bn'):
    rows = []
    limit = 100 if venue == 'okx' else 1200
    for i in range(1200//limit):
        _, page = read(venue, 5, 1798720200000-i*limit*300000, limit)
        rows = page+rows
    (out/(venue+'.json')).write_text(json.dumps(rows,separators=(',',':'))+'\n')
    raw, _ = read(venue, 1, 1798711920000, 100)
    (out/(venue+'1m.json')).write_bytes(raw)

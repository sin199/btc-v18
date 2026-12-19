"""Optional network step. Fetch only targeted public OHLC, no accounts or private endpoints."""
from concurrent.futures import ThreadPoolExecutor
import hashlib,subprocess,json,io,csv,zipfile
from first import H,Path,pd,require,sys


def get(url):
    return subprocess.check_output(['curl','-fsS','--max-time','15','--retry','2','--retry-delay','1',url])


def collect(item):
    v,ms = item
    day = pd.Timestamp(ms,unit='ms').strftime('%Y-%m-%d')
    name = f'BTCUSDT-1m-{day}'
    url = (f'https://data.binance.vision/data/futures/um/daily/klines/BTCUSDT/1m/{name}.zip' if v=='bn'
           else f'https://www.okx.com/api/v5/market/history-candles?instId=BTC-USDT-SWAP&bar=1m&after={ms+300000}&limit=5')
    info = dict(venue=v,bar_ms=ms,url=url)
    try:
        buf = get(url)
        sig = hashlib.sha256(buf).hexdigest()
        info['sha256'] = sig
        if v=='bn':
            checksum = get(url+'.CHECKSUM').decode().split()[0]
            assert checksum==sig
            with zipfile.ZipFile(io.BytesIO(buf)) as z:
                data = z.read(name+'.csv').decode()
            values = [r for r in csv.reader(io.StringIO(data)) if r and r[0].isdigit() and ms<=int(r[0])<ms+300000]
        else:
            doc = json.loads(buf)
            assert doc['code']=='0'
            values = doc['data']
            assert all(r[8]=='1' for r in values)
        bars = sorted([[int(r[0]),*map(float,r[1:5])] for r in values])
        if [r[0] for r in bars]!=list(range(ms,ms+300000,60000)):
            return dict(**info,status='missing'),[]
        assert all(0<l<=min(o,c)<=max(o,c)<=h for _,o,h,l,c in bars)
        return dict(**info,status='ok'),[[v,ms,*r] for r in bars]
    except (subprocess.CalledProcessError,ValueError,AssertionError,IndexError,KeyError,zipfile.BadZipFile) as ex:
        return dict(**info,status=type(ex).__name__),[]


def main(out):
    require('FROZEN','RESULTS')
    assert not out.exists()
    book = pd.read_csv(H/'results/ledger.csv')
    subset = book[book.state.isin(['uncertain','both'])]
    assert len(subset)==119
    items = sorted(set(zip(subset.venue,subset.decision_ms+300000*(subset.bar-1))))
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(collect,items))
    log = pd.DataFrame([r[0] for r in results])
    out.mkdir()
    log.to_csv(out/'sources.csv',index=False)
    print(log.groupby(['venue','status']).size())
    pd.DataFrame([b for _,bars in results for b in bars],columns=['venue','bar_ms','t','o','h','l','c']).to_csv(out/'minutes.csv',index=False)


if __name__=='__main__':
    main(Path(sys.argv[1]))

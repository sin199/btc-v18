import {test} from 'node:test';
import assert from 'node:assert/strict';
import {fetchFeed} from './public/feed.mjs';

const H = 3_600_000, FIVE = 300_000;
const now = Date.UTC(2026, 0, 1, 9, 1), slot = now - H - 60_000;
const symbol = 'BTCUSDT';

function fixture(t, mutate = () => {}, time = now) {
  t.mock.method(Date, 'now', () => time);
  return async (url, options) => {
    const {host,pathname,searchParams:q} = new URL(url);
    const bn = host === 'fapi.binance.com';
    assert.ok(bn || host === 'api.bybit.com');
    assert.equal(options.credentials, 'omit');
    assert.equal(options.redirect, 'error');
    const wrap = list => ({retCode:0,time,result:{category:'linear',symbol,list}});
    let data;
    if (pathname.endsWith('/time')) {
      data = bn ? {serverTime:time+100} : {retCode:0,time};
    } else {
      assert.equal(q.get('symbol'), symbol);
      if (!bn) assert.equal(q.get('category'), 'linear');
      if (pathname.includes('/ticker')) {
        data = bn ? {symbol,lastPrice:'101',priceChangePercent:'1.2',closeTime:time}
                  : wrap([{symbol,lastPrice:'99.5',price24hPcnt:'-0.012'}]);
      } else if (pathname.includes('/funding')) {
        const rates = Array.from({length:200}, (_,i) => {
          const ts = slot - (199-i)*8*H;
          const when = bn ? {fundingTime:ts+1} : {fundingRateTimestamp:String(ts)};
          return {symbol,fundingRate:'-0.00002',...when};
        });
        data = bn ? rates : wrap(rates.reverse());
      } else {
        const step = ['4h','240'].includes(q.get('interval')) ? 4*H : FIVE;
        const count = +q.get('limit');
        const end = Math.floor(time/step)*step;
        assert.equal(+q.get(bn ? 'endTime':'end'), end-1);
        const bars = Array.from({length:count}, (_,i) => {
          const start = end - (count-i)*step;
          return [bn ? start : String(start),'100','102','98','99','8',start+step-1];
        });
        data = bn ? bars : wrap(bars.reverse());
      }
    }
    mutate(pathname, data, bn);
    return {ok:true,json:async () => data};
  };
}

test('older exchange clock, closed candles, rounded funding, percentage units', async t => {
  const {bn,by,asOf} = await fetchFeed(fixture(t));
  assert.equal(asOf, now);
  assert.deepEqual([bn.price,by.price,bn.dayChange,by.dayChange],[101,99.5,1.2,-1.2]);
  for (const key of ['bars','recent','rates']) assert.deepEqual(bn[key], by[key]);
  assert.deepEqual([bn.bars.length,bn.recent.length,bn.rates.length],[999,576,199]);
  assert.deepEqual(bn.bars.at(-1),[slot-4*H,100,102,98,99,8]);
  assert.equal(bn.recent.at(-1)[0],slot+H-FIVE);
  assert.deepEqual(bn.rates.at(-1),[slot,-0.00002]);
});

test('one late publication does not erase a prior required rate', async t => {
  const feed = await fetchFeed(fixture(t, (path,data) => {
    if (path.endsWith('/history')) data.result.list.shift();
  }));
  assert.deepEqual(feed.bn.rates,feed.by.rates);
  assert.equal(feed.by.rates.length,199);
  assert.equal(feed.by.rates.at(-1)[0],slot-8*H);
});

for (const [name,endpoint,damage,error] of [
  ['skewed clocks','/v5/market/time',x => x.time += 20_000,/两所时间/],
  ['stale clock','/fapi/v1/time',x => x.serverTime -= 60_000,/过期/],
  ['expired ticker','/24hr',x => x.closeTime -= 60_000,/过期/],
  ['wrong symbol','/tickers',x => x.result.list[0].symbol = 'OTHER',/品种/],
  ['empty change','/24hr',x => x.priceChangePercent = '',/数值/],
  ['open candle','/kline',x => x.result.list[0][0] = now,/未收盘/],
  ['gap','/klines',x => x[150] = x[149],/不连续/],
  ['bad high','/klines',x => x[50][2] = 95,/价格/],
  ['zero volume','/kline',x => x.result.list[25][5] = 0,/成交量/],
  ['bad funding','/fundingRate',x => x[12].fundingRate = null,/数值/],
  ['missing rate','/history',x => x.result.list.splice(91,1),/不连续/],
  ['off-grid','/fundingRate',x => x[11].fundingTime += 20_000,/资金费时间/],
  ['stale settlement','/history',x => x.result.list.shift(),/结算过期/],
  ['API rejection','/tickers',x => x.retCode = 10006,/接口/]
]) {
  test('reject '+name, async t => {
    const mock = fixture(t,(path,data) => { if (path.endsWith(endpoint)) damage(data); }, now + 4*H);
    await assert.rejects(fetchFeed(mock),error);
  });
}

// Public BTCUSDT perpetual endpoints only. All returned timestamps are UTC ms.
const BN = 'https://fapi.binance.com/fapi/v1/';
const BY = 'https://api.bybit.com/v5/market/';
const SYMBOL = 'BTCUSDT';
const FIVE = 300_000, FOUR = 14_400_000, EIGHT = 2 * FOUR;
const floorTime = (t, step) => Math.floor(t / step) * step;

function ensure(condition, message) {
  if (!condition) throw new Error(message);
}

function number(value) {
  const valid = typeof value === 'number' ||
    (typeof value === 'string' && /^-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?$/.test(value));
  ensure(valid && Number.isFinite(Number(value)), '行情数值无效');
  return Number(value);
}

function checkTime(value, ref) {
  const time = number(value);
  ensure(Number.isSafeInteger(time) && Math.abs(time - ref) <= 30_000, '交易所时间偏差或行情过期');
  return time;
}

function bybitList(data, asOf) {
  checkTime(data.time, asOf);
  const result = data.result;
  ensure(result?.category === 'linear' && Array.isArray(result.list), 'Bybit 合约数据异常');
  return result.list;
}

function candles(rows, end, step, count, bn) {
  // Request a window ending one millisecond before the current candle.
  ensure(Array.isArray(rows) && rows.length === count, 'K 线数量不足');
  return rows.slice().sort((a,b) => a[0] - b[0]).map((row,i) => {
    ensure(Array.isArray(row) && row.length >= 6, 'K 线字段不全');
    const [t,o,h,l,c,v] = row.slice(0,6).map(number);
    ensure(t === end - (count - i) * step && (!bn || number(row[6]) === t + step - 1),
      'K 线时间不连续或包含未收盘数据');
    ensure(l > 0 && l <= Math.min(o,c) && h >= Math.max(o,c) && v > 0, 'K 线价格或成交量无效');
    return [t,o,h,l,c,v];
  });
}

function funding(rows, asOf, bn) {
  ensure(Array.isArray(rows) && rows.length >= 199, '资金费记录不足');
  const rates = rows.map(row => {
    const raw = number(bn ? row.fundingTime : row.fundingRateTimestamp);
    const t = Math.round(raw / EIGHT) * EIGHT;
    const r = number(row.fundingRate);
    ensure(row.symbol === SYMBOL && Number.isSafeInteger(raw) && Math.abs(t - raw) <= 1000 &&
      Math.abs(r) < 1, '资金费时间、品种或数值无效');
    return [t,r];
  }).sort((a,b) => a[0] - b[0]);
  ensure(rates.every(([t],i) => !i || t - rates[i-1][0] === EIGHT), '资金费记录不连续');
  // A just-settled rate may not yet be published. Every rate strictly before
  // the most recent four-hour decision must already be available.
  const required = floorTime(floorTime(asOf, FOUR) - 1, EIGHT);
  const last = rates.at(-1)[0];
  ensure(last >= required && last <= asOf, '资金费结算过期或超前');
  return rates;
}

async function venue(get, asOf, bn) {
  const base = bn ? BN : BY;
  const contract = bn ? 'symbol=BTCUSDT' : 'category=linear&symbol=BTCUSDT';
  const end4 = floorTime(asOf, FOUR), end5 = floorTime(asOf, FIVE);
  async function bars(interval, end, step, count) {
    const url = bn ? 'klines?' + contract + '&interval=' + interval + '&endTime='
                   : 'kline?' + contract + '&interval=' + interval + '&end=';
    const raw = await get(base + url + (end - 1) + '&limit=' + count);
    if (!bn) ensure(raw.result?.symbol === SYMBOL, 'Bybit K 线品种不符');
    return candles(bn ? raw : bybitList(raw, asOf), end, step, count, bn);
  }
  const [ticker, rates, history, recent] = await Promise.all([
    get(base + (bn ? 'ticker/24hr?' : 'tickers?') + contract),
    get(base + (bn ? 'fundingRate?' : 'funding/history?') + contract + '&limit=200'),
    bars(bn ? '4h' : '240', end4, FOUR, 999),
    bars(bn ? '5m' : '5', end5, FIVE, 576)
  ]);
  const quote = bn ? ticker : bybitList(ticker, asOf)[0];
  if (bn) checkTime(quote.closeTime, asOf);
  ensure(quote?.symbol === SYMBOL, '行情品种不符');
  const price = number(quote.lastPrice);
  const dayChange = bn ? number(quote.priceChangePercent) : number(quote.price24hPcnt) * 100;
  ensure(price > 0 && Number.isFinite(dayChange) && dayChange > -100, '现价或涨跌幅异常');
  return {bars: history, rates: funding(bn ? rates : bybitList(rates, asOf), asOf, bn),
          price, dayChange, recent};
}

export async function fetchFeed(fetcher = fetch) {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 15_000);
  async function get(url) {
    const response = await fetcher(url, {signal: controller.signal, credentials: 'omit',
      redirect: 'error', cache: 'no-store', referrerPolicy: 'no-referrer'});
    ensure(response.ok, '行情接口 HTTP ' + response.status);
    const data = await response.json();
    if (url.startsWith(BY)) ensure(data?.retCode === 0, 'Bybit 接口返回错误');
    return data;
  }
  try {
    const [a,b] = await Promise.all([get(BN + 'time'), get(BY + 'time')]);
    const now = Date.now();
    const ta = checkTime(a.serverTime, now), tb = checkTime(b.time, now);
    ensure(Math.abs(ta - tb) <= 15_000, '两所时间偏差过大');
    const asOf = Math.min(ta,tb);
    const [bn,by] = await Promise.all([venue(get, asOf, true), venue(get, asOf, false)]);
    // Align both histories if one venue published the new settlement first.
    const last = Math.min(bn.rates.at(-1)[0], by.rates.at(-1)[0]);
    for (const item of [bn,by]) {
      item.rates = item.rates.filter(([t]) => t <= last).slice(-199);
      ensure(item.rates.length === 199, '两所共同资金费历史不足');
    }
    checkTime(asOf, Date.now());
    return {bn,by,asOf};
  } finally {
    clearTimeout(timeout);
    controller.abort();
  }
}

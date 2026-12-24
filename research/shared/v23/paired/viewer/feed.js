// No order endpoints, API keys or cross-venue fallbacks.
const INTERVAL = 300000;
const WINDOW_MS = 90000;
const EXPIRY_GRACE = 15000;
const SYMBOL = 'BTC-USDT-SWAP';
const HORIZONS = [30, 45, 60];
const OKX = 'https://www.okx.com/api/v5/';

function check(value, message = '交易所返回数据不完整') {
  if (!value) throw Error(message);
}
function integer(x) {
  check(/^\d+$/.test(String(x)) && Number.isSafeInteger(Number(x)) && Number(x) > 0);
  return Number(x);
}
function positive(x) {
  check((typeof x === 'string' || typeof x === 'number') && Number.isFinite(Number(x)) && Number(x) > 0);
  return Number(x);
}
async function getOKX(path, query = {}) {
  const url = OKX + path + (Object.keys(query).length ? '?' + new URLSearchParams(query) : '');
  const ac = new AbortController();
  const expiry = setTimeout(() => ac.abort(), 7000);
  try {
    const res = await fetch(url, { credentials:'omit', cache:'no-store', redirect:'error', signal:ac.signal });
    check(res.status === 200, 'OKX 返回 HTTP ' + res.status);
    const s = await res.text();
    const received = Date.now();
    const data = JSON.parse(s);
    check(data.code === '0' && Array.isArray(data.data));
    return { rows:data.data, received };
  } finally { clearTimeout(expiry); }
}
async function checkClock() {
  const start = Date.now();
  const { rows, received } = await getOKX('public/time');
  check(rows.length === 1);
  const ts = integer(rows[0].ts);
  check(start <= received && received-start <= 5000 && start-2000 <= ts && ts <= received+2000,
        '本机和交易所时钟未对齐');
  return ts;
}
function readTrade(row) {
  check(row?.instId === SYMBOL);
  positive(row.sz);
  return {trade_id:integer(row.tradeId), price:positive(row.px), t:integer(row.ts)};
}
async function latestTrade() {
  const { rows,received } = await getOKX('market/trades',{instId:SYMBOL,limit:1});
  check(rows.length===1);
  const q = readTrade(rows[0]);
  check(q.t<=received && received-q.t<=5000,'最新成交已过期，暂停显示');
  return {...q,received};
}
function confirmed(rows,bar,swap) {
  const result = new Map();
  for (const row of rows) {
    check(Array.isArray(row) && row.length===(swap?9:6));
    const t = integer(row[0])+INTERVAL;
    check(t%INTERVAL===0 && t<=bar+INTERVAL,'收盘时间不符');
    if(t<bar-288*INTERVAL || t>bar) continue;
    check(!result.has(t) && row.at(-1)==='1','等待完整收盘');
    const [open,high,low,close] = row.slice(1,5).map(positive);
    check(low<=Math.min(open,close) && Math.max(open,close)<=high);
    if(swap) {
      const volume=positive(row[6]),vwap=positive(row[7])/volume;
      positive(row[5]);
      check(low-.01<=vwap && vwap<=high+.01,'成交均价不符');
      result.set(t,{t,open,high,low,close,volume,vwap});
    } else result.set(t,close);
  }
  check(result.size===289,'连续 289 根收盘数据尚未到齐');
  return result;
}
async function currentSnapshot(bar) {
  const clock=await checkClock();
  check(bar<=clock && clock<bar+INTERVAL,'交易所尚未收盘');
  const request=(path,instId=SYMBOL)=>getOKX('market/'+path,{instId,bar:'5m',limit:300});
  const pages=await Promise.all([request('candles'),request('index-candles','BTC-USDT'),
                                 request('mark-price-candles')]);
  const [swap,index,mark]=pages.map(({rows,received},i)=>{
    check(bar<=received && received<bar+INTERVAL);
    return confirmed(rows,bar,i===0);
  });
  const bars=Array.from({length:289},(_,i)=>{
    const t=bar+(i-288)*INTERVAL;
    return {...swap.get(t),index_px:index.get(t),mark_px:mark.get(t)};
  });
  const source={clock,received:Object.fromEntries(['swap','index','mark'].map((k,i)=>[k,pages[i].received]))};
  return {source,bars};
}
function validPair(a,b,due,received) {
  check(a.trade_id+1===b.trade_id && a.t<due && due<=b.t &&
    b.t<=due+EXPIRY_GRACE && b.t<=received,'无法核对首笔相邻成交');
}
async function verifyDue(due) {
  check(Date.now()>=due,'尚未到期');
  const history = q=>getOKX('market/history-trades',{instId:SYMBOL,...q});
  const anchor=await history({type:2,after:due,limit:1});
  check(anchor.rows.length===1);
  const prev=readTrade(anchor.rows[0]);
  check(prev.t<due);
  const params={type:1,after:prev.trade_id+2,limit:2};
  const same=(a,b)=>a.t===b.t && a.trade_id===b.trade_id && a.price===b.price;
  const page=async query=>{
    const {rows,received}=await history(query);
    check(rows.length===2);
    const [a,b]=rows.map(readTrade).sort((x,y)=>x.trade_id-y.trade_id);
    check(same(a,prev));
    validPair(a,b,due,received);
    return {...b,received};
  };
  const first=await page(params);
  const second=await page({...params,before:prev.trade_id-1});
  check(same(first,second),'相邻成交核对失败');
  return {...first,previous_trade_id:prev.trade_id,previous_t:prev.t,previous_price:prev.price,
           cross_received:second.received};
}

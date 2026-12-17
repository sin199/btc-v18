// Browser to Binance USDⓈ-M only. The hosted Worker never requests live quotes.
const apiRoot='https://fapi.binance.com/fapi/';
const labels={clock:'币安校时',trade:'最新成交',swap:'永续 5 分钟线',hour:'永续小时线',idx:'指数 K 线',mark:'标记 K 线',depth:'盘口'};
function seriesPath(kind,end,count){
 const table={swap:'klines?symbol=BTCUSDT',hour:'klines?symbol=BTCUSDT',idx:'indexPriceKlines?pair=BTCUSDT',mark:'markPriceKlines?symbol=BTCUSDT'};
 const step=kind==='hour'?H:F;
 must(Object.hasOwn(table,kind)&&Number.isSafeInteger(end)&&end%step===0&&Number.isInteger(count)&&count>=1&&count<=1000,'行情请求无效');
 return 'v1/'+table[kind]+'&interval='+(step===H?'1h':'5m')+'&startTime='+(end-count*step)+'&endTime='+(end-1)+'&limit='+count
}
function binancePath(key){
 if(key==='clock')return 'v1/time';
 if(key==='trade')return 'v2/ticker/price?symbol=BTCUSDT';
 if(key==='depth')return 'v1/depth?symbol=BTCUSDT&limit=10';
 if(/^d\d{5}$/.test(key))return seriesPath('swap',(Number(key.slice(1))+1)*D,288);
 const m=/^hist-(swap|hour|idx|mark)-(\d{13})(?:-(\d{1,4}))?$/.exec(key);
 must(m,'未知行情类型');return seriesPath(m[1],+m[2],+(m[3]||300))
}
async function readBinance(key){
 const label=labels[key]||labels[key.split('-')[1]]||'历史成交量';
 const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),key==='depth'?3000:8500);
 try{
  let res;try{res=await fetch(apiRoot+binancePath(key),{signal:controller.signal,credentials:'omit',referrerPolicy:'no-referrer',cache:'no-store',redirect:'error'})}
  catch(e){throw Error(label+(controller.signal.aborted?'请求超时':'连接失败'))}
  if(!res.ok)throw Error(label+' HTTP '+res.status);
  let a;try{a=await res.json()}catch{throw Error(label+'响应无效')}
  must(a!=null&&!a.code,label+'接口异常');return a
 }finally{clearTimeout(timer)}
}
function candles(rows,end,step,n,kind){
 const name=labels[kind],contract=kind==='swap'||kind==='hour';
 must(Array.isArray(rows),name+'缺失');
 const map=new Map();
 for(const line of rows){
  must(Array.isArray(line)&&line.length>=11,name+'字段不足');
  const t=parseTime(line[0]);
  must(t%step===0&&parseTime(line[6])===t+step-1,name+'时间错位');
  if(t<end-n*step||t+step>end)continue;
  must(!map.has(t),name+'重复');
  const [o,h,l,c]=line.slice(1,5).map(positive);
  must(l<=Math.min(o,c)&&h>=Math.max(o,c),name+'高低价冲突');
  const b={t,o,h,l,c};
  if(contract){
   b.v=positive(line[5]);b.q=positive(line[7]);
   must(b.q/b.v>=l-.001&&b.q/b.v<=h+.001,name+'成交额与价格冲突');
   const buy=line[9]==null||line[9]===''?NaN:Number(line[9]);
   b.ofi=Number.isFinite(buy)&&buy>=0&&buy<=b.v?(2*buy-b.v)/b.v:null
  }
  map.set(t,b)
 }
 return Array.from({length:n},(_,i)=>{const b=map.get(end-(n-i)*step);must(b,name+'未连续收盘');return b})
}
function tick(raw,now,after=0){
 must(raw?.symbol===MARKET,'报价合约不符');
 const q={price:positive(raw.price),at:parseTime(raw.time)};
 must(q.at>=after,'成交时间倒退');must(q.at<=now+1500&&now-q.at<12000,'最新成交已过期');
 return q
}
function book10(raw,at,px){
 try{
  const t=parseTime(raw.T);
  must(raw.E>=t-1000&&t<=at+1500&&at-t<12000);
  return safeBook([{ts:t,bids:raw.bids,asks:raw.asks}],at,px)
 }catch{return null}
}
async function calibrate(read=readBinance,clock=Date.now){
 const start=clock(),exchange=parseTime((await read('clock')).serverTime),end=clock();
 must(end>=start&&end-start<5000,'币安校时超时');
 const offset=exchange-(start+end)/2;
 must(Math.abs(offset)<60000,'请打开手机自动校时');
 return offset
}
async function feedBars(cut,read=readBinance){
 const top=Math.floor(cut/H)*H;
 const [swap,hour,idx,mark]=await Promise.all(['swap','hour','idx','mark'].map(k=>read('hist-'+k+'-'+(k==='hour'?top:cut)+'-'+(k==='hour'?180:260))));
 const result=combine({swap,hour,idx,mark},cut);
 await rvolSeries(result.xs,read);
 return {...result,cut,ofi:result.xs.at(-1).ofi}
}

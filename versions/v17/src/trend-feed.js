// All V16 prices come from USD-M. Spot contributes taker volume only.
const trendFeed=(()=>{
 const Q=15*M,B=4*H;
 const future='https://fapi.binance.com',spotHost='https://data-api.binance.vision';
 const align=(t,u)=>Math.floor(t/u)*u;
 async function request(path,label){
  const ctl=new AbortController(),timer=setTimeout(()=>ctl.abort(),8500);
  try{
   let res;
   try{res=await fetch(path,{cache:'no-store',credentials:'omit',referrerPolicy:'no-referrer',redirect:'error',signal:ctl.signal})}
   catch{throw Error(label+'连接失败')}
   must(res.ok,label+' HTTP '+res.status);
   let rows;try{rows=await res.json()}catch{}
   must(Array.isArray(rows)&&rows.length,label+'数据缺失');
   return rows
  }finally{clearTimeout(timer)}
 }
 async function bars(unit,step,end,count,spot=false){
  const label=(spot?'现货':'永续')+' '+unit+' ';
  const root=spot?spotHost+'/api/v3/klines':future+'/fapi/v1/klines';
  const output=[];
  while(count>0){
   const n=Math.min(count,1000),start=end-count*step;
   const rows=await request(root+'?symbol=BTCUSDT&interval='+unit+'&startTime='+start+'&endTime='+(start+n*step-1)+'&limit='+n,label);
   must(rows.length===n,label+'收盘不完整');
   for(let i=0;i<n;i++){
    const r=rows[i],t=start+i*step;
    must(Array.isArray(r)&&r.length>=11&&parseTime(r[0])===t&&parseTime(r[6])===t+step-1,label+'时间不符');
    const [o,h,l,c,v]=r.slice(1,6).map(positive);
    const buy=/^\d+(?:\.\d+)?$/.test(String(r[9]))?Number(r[9]):NaN;
    output.push({t,o,h,l,c,v,buy})
   }
   count-=n
  }
  return output
 }
 async function load(cut){
  must(cut%Q===0&&Number.isSafeInteger(cut),'时间不匹配');
  const end=align(cut,B),h=align(cut,H),d=align(cut,D);
  const four=await bars('4h',B,end,540);
  V16.checkBars(four,B,cut);
  // Start at a provable flat state; never manufacture a new entry on page reload.
  const latest=V16.anchor(four,cut);
  must(latest,'找不到可核验的趋势起点');
  const prior=latest>=cut-12*H?V16.anchor(four,latest-B):null;
  const start=prior||latest;
  const hours=(h-start)/H;
  const [quarter,hour,spot,day]=await Promise.all([
   bars('15m',Q,cut,(cut-start)/Q+9),bars('1h',H,h,hours+100),
   bars('1h',H,h,hours+4,true),bars('1d',D,d,Math.min((d-V16.origin)/D,Math.floor((d-start)/D)+301))
  ]);
  return V16.run({quarter,hour,spot,four,day,cut,start}).last
 }
 async function risk(at){
  const [oi,fee]=await Promise.all([
   request(future+'/futures/data/openInterestHist?symbol=BTCUSDT&period=1h&limit=8','持仓量').catch(()=>[]),
   request(future+'/fapi/v1/fundingRate?symbol=BTCUSDT&limit=3','资金费率').catch(()=>[])
  ]);
  const time=r=>Number(r.timestamp),o=oi.filter(r=>r.symbol==='BTCUSDT'&&time(r)<=at&&time(r)%H===0&&Number.isFinite(+r.sumOpenInterest)&&+r.sumOpenInterest>0).sort((a,b)=>time(a)-time(b));
  const end=o.at(-1),prev=end&&o.find(r=>time(r)===time(end)-B);
  const valid=prev&&at-time(end)<H+10*M;
  const f=fee.filter(r=>r.symbol==='BTCUSDT'&&Number.isSafeInteger(+r.fundingTime)&&at>=+r.fundingTime&&at-r.fundingTime<8*H+10*M&&/^-?\d+(?:\.\d+)?$/.test(String(r.fundingRate))&&Number.isFinite(+r.fundingRate)).sort((a,b)=>a.fundingTime-b.fundingTime).at(-1);
  return {delta:valid?100*(+end.sumOpenInterest/prev.sumOpenInterest-1):null,oiAt:valid?time(end):null,
   rate:f?+f.fundingRate*100:null,feeAt:f?+f.fundingTime:null}
 }
 return {load,risk,bars}
})();

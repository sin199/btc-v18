import {F,check} from './engine.mjs'
const H=12*F,S='BTC-USDT-SWAP'
const num=x=>{check(Number.isFinite(+x)&&+x>0,'价格或成交量异常');return +x}
export async function request(k,type,after=0) {
 check(k==='bn'||k==='okx')
 const bn=k==='bn',hour=type==='hour',index=type==='idx',mark=type==='mark'
 let url
 if(bn){
  const p=index?'indexPriceKlines?pair=BTCUSDT':mark?'markPriceKlines?symbol=BTCUSDT':'klines?symbol=BTCUSDT'
  url='https://fapi.binance.com/fapi/'+(type==='time'?'v1/time':type==='last'?'v2/ticker/price?symbol=BTCUSDT':
   'v1/'+p+'&interval='+(hour?'1h':'5m')+'&limit='+(hour?750:index||mark?20:300))
 }else{
  const p=index?'index-candles':mark?'mark-price-candles':'candles'
  url='https://www.okx.com/api/v5/'+(type==='time'?'public/time':type==='last'?'market/ticker?instId='+S:
    'market/'+p+'?instId='+(index?'BTC-USDT':S)+'&bar='+(hour?'1H':'5m')+'&limit='+(index||mark?20:300)+(after?'&after='+after:''))
 }
 const res=await fetch(url,{signal:AbortSignal.timeout(9500),cache:'no-store',credentials:'omit',redirect:'error',referrerPolicy:'no-referrer'})
 check(res.ok,'行情接口 HTTP '+res.status)
 const data=await res.json()
 check(bn?!data.code:data.code==='0'&&data.data?.length,'交易所响应异常')
 return bn?data:data.data
}
export function tick(k,data,now){
 const bn=k==='bn',item=bn?data:data[0]
 check(bn?item.symbol==='BTCUSDT':item.instId===S&&item.instType==='SWAP','交易品种不符')
 const t=num(bn?item.time:item.ts),price=num(bn?item.price:item.last)
 check(now-t<12000&&t<=now+1600,'最新成交报价已过期')
 return {t,price}
}
export function series(k,rows,end,step,n,contract){
 const map=new Map(),bn=k==='bn'
 for(const r of rows){
  const t=num(r[0])
  check(t%step===0,'时间未对齐')
  if(t>=end||t<end-step*n)continue
  check(!map.has(t)&&(bn?+r[6]===t+step-1:r.at(-1)==='1'),'重复或未收盘')
  const [o,h,l,c]=r.slice(1,5).map(num)
  check(l<=Math.min(o,c)&&h>=Math.max(o,c),'高低价冲突')
  let v=0,q=0
  if(contract){
   v=num(r[bn?5:6]);q=num(r[7])
   check(q/v>=l-.01&&q/v<=h+.01,'量价核验失败')
  }
  map.set(t,[t,o,h,l,c,v,q])
 }
 const ans=Array.from({length:n},(_,i)=>map.get(end-(n-i)*step))
 check(ans.every(Boolean),'已收盘行情不连续')
 return ans
}
export async function snapshot(m,read=request){
 const k=m.venue,start=Date.now(),clock=await read(k,'time'),finish=Date.now()
 const at=num(k==='bn'?clock.serverTime:clock[0].ts),delta=at-(start+finish)/2
 check(finish-start<6000&&Math.abs(delta)<60000,'交易所校时失败')
 const end=Math.floor(at/F)*F,he=Math.floor(at/H)*H
 check(end>m.start&&end<=m.expires,'模型超出有效期，等待重新训练')
 const [raw,idx,mark,hr]=await Promise.all(['swap','idx','mark','hour'].map(p=>read(k,p)))
 for(let j=0;k==='okx'&&j<3&&+hr.at(-1)[0]>m.start;j++)hr.push(...await read(k,'hour',+hr.at(-1)[0]))
 const bars=series(k,raw,end,F,289,true),index=series(k,idx,end,F,13,false),marks=series(k,mark,end,F,13,false)
 for(let j=0;j<13;j++){
  const bar=bars.at(j-13)
  bar.push(index[j][4],marks[j][4])
  check(Math.abs(bar[4]/bar[7]-1)<.05&&Math.abs(bar[4]/bar[8]-1)<.05,'基差异常，暂停判断')
 }
 const hs=series(k,hr,he,H,(he-m.start)/H,true),four=hs.filter(r=>!((r[0]+H)%(4*H))).map(r=>[r[0]-3*H,...r.slice(1)])
 if(hs.length)check(hs.at(-1)[4]===bars.at(-1-(end-he)/F)[4],'跨周期收盘不一致')
 const trade=tick(k,await read(k,'last'),Date.now()+delta)
 check(Math.floor((Date.now()+delta)/F)*F===end,'正在切换收盘周期')
 return {end,delta,bars,htf:[hs,four],trade}
}
export class Tape {
 constructor(){this.bins=new Map();this.prev=0}
 ingest(r){
  const t=num(r.ts),id=num(r.tradeId),q=num(r.sz)*.01,p=num(r.px),buy=r.side==='buy'
  check(r.instId===S&&Number.isSafeInteger(id)&&(buy||r.side==='sell'),'逐笔字段不符')
  if(this.prev&&this.prev+1!==id)this.bins.clear()
  this.prev=id
  const key=Math.floor(t/F)*F
  const z=this.bins.get(key)||{total:0,buy:0,large:0,early:0,earlyBuy:0,open:p,hi:p,lo:p}
  z.total+=q;z.hi=Math.max(p,z.hi);z.lo=Math.min(p,z.lo);z.close=p
  if(buy)z.buy+=q
  if(q>=1)z.large+=buy?q:-q
  if(t-key<180000){z.early+=q;z.earlyBuy+=buy?q:0;z.mid=p}
  this.bins.set(key,z)
  for(const i of this.bins.keys())if(i<key-13*F)this.bins.delete(i)
 }
 complete(b){
  const bins=[]
  for(const r of b.slice(-12)){
   const z=this.bins.get(r[0])
   if(!z||Math.abs(z.total-r[5])>1e-6+r[5]*1e-7||z.open!==r[1]||z.hi!==r[2]||z.lo!==r[3]||z.close!==r[4])bins.length=0
   else bins.push(z)
  }
  if(bins.length!==12)return {ready:bins.length}
  const z=bins.at(-1),out=[z.large/b.at(-1)[5]]
  function frac(n,offset){
   const a=bins.slice(12-offset-n,12-offset)
   return a.reduce((x,y)=>x+2*y.buy-y.total,0)/b.slice(-n-offset,offset?-offset:undefined).reduce((x,y)=>x+y[5],0)
  }
  for(const n of [1,3,6]){
   const f=frac(n,0)
   out.push(f,f-frac(n,n),(z.close/b.at(-n-1)[4]-1)*10000/(Math.abs(f)+.05))
  }
  const early=2*z.earlyBuy/z.early-1,late=2*(z.buy-z.earlyBuy)/(z.total-z.early)-1
  out.push(late,early,late-early,(z.close/z.mid-1)*10000)
  check(out.every(Number.isFinite),'缺少成交分段')
  return {ready:12,extra:out}
 }
}

// Public XAU/USD forex candles only. Parse the data envelope, never execute JSONP.
const Feed=(()=>{
 const F=300000,H=12*F,D=24*H
 const api='https://vip.stock.finance.sina.com.cn/forex/api/jsonp.php/var%20x=/NewForexService.'
 const path=n=>api+(n==='day'?'getDayKLine?symbol=fx_sxauusd':'getMinKline?symbol=fx_sxauusd&scale='+n+'&datalen=1000')
 function decode(body){
   const start=body.indexOf('x=('),end=body.lastIndexOf(');')
   if(start<0||end<=start||body.length>500000)throw Error('报价格式异常')
   return JSON.parse(body.slice(start+3,end))
 }
 function normalize(src,n,at){
   // Daily field order is date, open, LOW, HIGH, close. 23:00 UTC is
   // deliberately conservative for a full trading day, including US DST.
   const values=n==='day'?src.split('|').map(s=>{
     const [d,o,l,h,c]=s.split(',')
     return {d,o,l,h,c}
   }):src
   let prev=0
   const out=[]
   for(const b of values) {
     const t=Date.parse(n==='day'?b.d+'T23:00:00Z':b.d.replace(' ','T')+'+08:00')
     if(!Number.isSafeInteger(t)||t<=prev||t%F)throw Error('报价时间不连续')
     prev=t
     if(t>at)continue
     const scale=n!=='day' && +b.c<10?10000:1
     const [o,h,l,c]=[b.o,b.h,b.l,b.c].map(x=>Math.round(+x*scale*1000)/1000)
     if(!(l>100&&h<50000&&h>=Math.max(o,c)&&l<=Math.min(o,c)))throw Error('黄金报价单位或高低点异常')
     out.push([t,o,h,l,c])
   }
   return out
 }
 function check(data,now){
   const {five,hour,four,day}=data
   if(five.length<360||hour.length<270||four.length<310||day.length<210)throw Error('均线历史不足')
   for(const series of [five,hour,four,day]){
     let prev=0
     for(const [t,o,h,l,c] of series){
       if(!(t>prev&&t<=now&&Number.isSafeInteger(t)&&t%F===0&&l>100&&h<50000&&h>=Math.max(o,c)&&l<=Math.min(o,c)))throw Error('行情校验失败')
       prev=t
     }
   }
   const t=five.at(-1)[0],anchor=five.at(-1)[4]
   for(const [bars,limit] of [[hour,65*H],[four,69*H],[day,6*D]]){
     const latest=bars.findLast(r=>r[0]<=t)
     if(!latest||t-latest[0]>limit||Math.abs(latest[4]/anchor-1)>.20)throw Error('不同周期未对齐')
   }
   const same=new Map(hour.map(b=>[b[0],b[4]]))
   for(const b of five.slice(-60))if(same.has(b[0])&&Math.abs(b[4]/same.get(b[0])-1)>.003)throw Error('小时与五分钟收盘冲突')
   return data
 }
 function prepare(groups,now){
   const data={at:now}
   for(const [name,n] of [['five',5],['hour',60],['four',240],['day','day']])
     data[name]=normalize(groups[n],n,now-5000)
   return check(data,now)
 }
 function fresh(book,now){
   const last=book.five.at(-1)[0],gap=now-last
   if(gap<0||gap>F+90000)return false
   if(now-book.at>F+90000||Math.abs(now-book.at)>10*F)return false
   return true
 }
 async function collect(get,now){
   const groups={}
   await Promise.all([5,60,240,'day'].map(async n=>{
     groups[n]=decode(await get(path(n)))
   }))
   return prepare(groups,now)
 }
 return {path,decode,check,fresh,collect,prepare}
})()

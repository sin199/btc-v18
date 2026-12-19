export const num = (x,d=1)=>Number.isFinite(x)?x.toLocaleString('en-US',{minimumFractionDigits:d,maximumFractionDigits:d}):'—'
export const signed = (x,d=2)=>Number.isFinite(x)?(x>0?'+':'')+num(x,d):'—'
export const money = x=>signed(x/100,2)+'%'
export const tint = x=>x>0?'up':x<0?'dn':''
export function date(ms,mode='short'){
  const s=new Date(ms+28800000).toISOString().replace('T',' ')
  return mode==='all'?s.slice(0,16):mode==='day'?s.slice(0,10):mode==='time'?s.slice(11,19):mode==='hm'?s.slice(11,16):s.slice(5,16)
}
export function aggregate(bars,size){
  if(size===1)return bars
  const out=[]
  for(let i=0;i<=bars.length-size;){
    if(bars[i][0]%(300000*size)){i++;continue}
    const chunk=bars.slice(i,i+size)
    out.push([chunk[0][0],chunk[0][1],Math.max(...chunk.map(b=>b[2])),Math.min(...chunk.map(b=>b[3])),chunk.at(-1)[4],chunk.reduce((a,b)=>a+b[5],0)])
    i+=size
  }
  return out
}
const green='#009f83',red='#e45660',blue='#225ee6',amber='#dd8d1a',purple='#8158dc'
function average(bars,n) {
  let sum=0
  return bars.map((b,i)=>{
    sum+=b[4]-(i>=n?bars[i-n][4]:0)
    return i<n-1?null:sum/n
  })
}
export function plot(el,settings){
  const {bars,step,trade,showMA=true,quote}=settings
  const w=el.clientWidth,h=el.clientHeight
  if(!w||!h||!bars.length)return
  const mini=w<520, n=trade?bars.length:Math.min(bars.length,mini?60:110)
  const candles=bars.slice(-n),last=candles.at(-1),start=candles[0][0]
  const ma=[average(bars,20).slice(-n),average(bars,50).slice(-n)]
  const bounds=candles.flatMap(b=>[b[2],b[3]])
  if(quote) bounds.push(quote)
  if(showMA)bounds.push(...ma.flat().filter(Number.isFinite))
  if(trade)bounds.push(...trade.stops.map(v=>v[1]))
  const max=Math.max(...bounds),min=Math.min(...bounds)
  const range=Math.max(max-min,1), grid=Math.pow(10,Math.floor(Math.log10(range/4)))
  const interval=[1,1.5,2,2.5,3,4,5,6,8,10].map(a=>a*grid).find(d=>range/d<=5)
  const lo=min-range*.06,hi=max+range*.07
  const left=4,right=w-(mini?62:75),top=13,bottom=h-28,base=bottom-h*.17
  const dx=(right-left)/n, x=i=>left+(i+.5)*dx, y=p=>top+(hi-p)/(hi-lo)*(base-top)
  const width=Math.max(1,dx*.69)
  const vol=Math.max(...candles.map(r=>r[5]),1)
  const bx=t=>x((t-start)/step)
  const exitBar=trade?.exitAtClose?trade.exitTime-step:trade?.exitTime
  let body=''
  const line=(x1,y1,x2,y2,color,extra='')=>`<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${color}" ${extra}/>`
  const label=(a,b,str,align='start',color='#748197')=>`<text x="${a}" y="${b}" text-anchor="${align}" font-size="12" fill="${color}">${str}</text>`
  for(let p=Math.ceil(lo/interval)*interval;p<=hi;p+=interval){
    if(!trade&&Math.abs(y(p)-y(quote||last[4]))<19)continue
    body+=line(left,y(p),right,y(p),'#e9edf4','stroke-dasharray="3 3"')+label(right+6,y(p)+4,num(p,0))
  }
  const ticks=mini?4:7
  for(let j=0;j<ticks;j++){
    const i=Math.floor((j+.5)*n/ticks)
    body+=line(x(i),top,x(i),bottom,'#f0f3f7')+label(x(i),h-6,step>=3600000?date(candles[i][0]).slice(0,5):date(candles[i][0],'hm'),'middle')
  }
  if(trade)body+=`<rect x="${bx(trade.entryTime)}" y="${top}" width="${Math.max(0,bx(exitBar)-bx(trade.entryTime))}" height="${base-top}" fill="#205af3" opacity=".045"/>`
  for(const [i,[,o,b,l,c,v]] of candles.entries()){
    const col=c>=o?green:red, height=Math.max(.4,v/vol*(bottom-base-8))
    body+=line(x(i),y(b),x(i),y(l),col)+`<rect x="${x(i)-width/2}" y="${y(Math.max(o,c))}" width="${width}" height="${Math.max(1,Math.abs(y(o)-y(c)))}" fill="${col}"/><rect x="${x(i)-width/2}" y="${bottom-height}" width="${width}" height="${height}" fill="${col}" opacity=".39"/>`
  }
  if(showMA)ma.forEach((series,k)=>{
    const points=series.map((p,i)=>p===null?'':x(i)+','+y(p)).join(' ')
    body+=`<polyline fill="none" stroke="${[amber,purple][k]}" stroke-width="1.45" points="${points}"/>`
  })
  if(trade){
    const markers=[[trade.entryTime,trade.entry,'入',blue],[exitBar,trade.exit,'出','#273449']]
    const path=trade.stops.map(([t,p],i)=>(i?'H'+bx(t)+' V':'M'+bx(t)+' ')+y(p)).join(' ')
    if(path)body+=`<path d="${path}" fill="none" stroke="${red}" stroke-dasharray="4 2" stroke-width="1.7"/>`
    markers.forEach(([t,p,s,col],i)=>{
      const a=bx(t),b=y(p),b2=b+((i===0&&b<base-32)||b<top+34?30:-30)
      const tag=Math.min(a,right-11)
      body+=line(a,top,a,base,col,'stroke-dasharray="3 3" opacity=".5"')+line(a,b,tag,b2,col)+`<circle cx="${a}" cy="${b}" r="4" stroke="white" fill="${col}"/><circle cx="${tag}" cy="${b2}" r="11" fill="${col}"/>`+label(tag,b2+4,s,'middle','white')
    })
  }else{
    const p=quote||last[4],col=p>=last[1]?green:red
    body+=line(left,y(p),right,y(p),col,'stroke-dasharray="4 4" opacity=".7"')+`<rect x="${right}" y="${y(p)-10}" width="${w-right}" height="20" rx="3" fill="${col}"/>`+label((right+w)/2,y(p)+4,num(p),'middle','#fff')
  }
  el.innerHTML=`<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="BTCUSDT 价格 K 线与成交量">${body}<g id="cursor" visibility="hidden"></g></svg><div class="tip" hidden></div>`
  const cursor=el.querySelector('#cursor'),tip=el.querySelector('.tip')
  function show(e){
    const r=el.getBoundingClientRect(),i=Math.min(n-1,Math.max(0,Math.floor((e.clientX-r.left-left)/dx)))
    const [t,o,high,low,c,v]=candles[i]
    cursor.setAttribute('visibility','visible')
    cursor.innerHTML=line(x(i),top,x(i),bottom,'#718099','stroke-dasharray="3 3"')+line(left,y(c),right,y(c),'#718099','stroke-dasharray="3 3"')
    tip.hidden=false
    tip.style.left=x(i)>w*.5?'5px':'auto'
    tip.style.right=x(i)>w*.5?'auto':'5px'
    tip.innerHTML=`<strong>${date(t,'all')}</strong>${['开','高','低','收','量'].map((s,k)=>`<div>${s}<b>${num([o,high,low,c,v][k])}</b></div>`).join('')}`
  }
  el.onpointermove=el.onpointerdown=show
  el.onpointerleave=el.onpointercancel=()=>{tip.hidden=true;cursor.setAttribute('visibility','hidden')}
  return ma.map(m=>num(m.at(-1)))
}
export function equity(rows,key='main'){
  let sum=0
  const data=[0,...rows.map(r=>sum+=r.netBp/100)]
  const min=Math.min(...data),max=Math.max(...data),y=v=>6+(max-v)/(max-min||1)*43
  const color=sum>=0?green:red
  const path=data.map((v,i)=>(i?'L':'M')+(i*160/rows.length)+' '+y(v)).join('')
  return `<svg viewBox="0 0 160 56" role="img" aria-label="逐笔净收益相加，未复利" preserveAspectRatio="none"><defs><linearGradient id="eq${key}" x1="0" x2="0" y1="0" y2="1"><stop stop-color="${color}" stop-opacity=".22"/><stop offset="1" stop-color="${color}" stop-opacity=".01"/></linearGradient></defs><path d="${path} L160 56H0Z" fill="url(#eq${key})"/><path d="M0 ${y(0)}H160" stroke="#bec9db" stroke-dasharray="3 2"/><path d="${path}" stroke="${color}" stroke-width="1.7" vector-effect="non-scaling-stroke" fill="none"/></svg>`
}

// Only validated, closed market bars reach this chart.
export function plot(chart,tip,bars,money,hm){
 chart.replaceChildren()
 tip.hidden=true
 chart.onpointermove=chart.onkeydown=chart.onpointerleave=chart.onblur=null
 chart.removeAttribute('tabindex')
 if(!bars.length)return
 const width=Math.round(chart.getBoundingClientRect().width),height=Math.round(chart.getBoundingClientRect().height)
 if(width<100||height<90)return
 const x0=4,x1=width-68,y0=12,y1=height-60,base=height-22
 const lo=Math.min(...bars.map(b=>b[3])),hi=Math.max(...bars.map(b=>b[2]))
 const max=Math.max(...bars.map(b=>b[5])),step=(x1-x0)/(bars.length-1)
 const x=i=>x0+step*i,y=v=>y1-(v-lo)/Math.max(hi-lo,.1)*(y1-y0)
 const close=bars.at(-1)[4],color=close>=bars[0][1]?'var(--up)':'var(--dn)'
 const path='M'+bars.map((b,i)=>x(i)+','+y(b[4])).join(' L')
 const labels=[]
 for(let j=0;j<=3;j++){
  const v=lo+j*(hi-lo)/3
  labels.push('<path d="M0 '+y(v)+' H'+x1+'" stroke="var(--line)" stroke-dasharray="3 4"/>'+
   '<text x="'+width+'" y="'+(y(v)+4)+'" text-anchor="end">'+money(v)+'</text>')
 }
 const steps=width<370?3:5
 for(let j=0;j<=steps;j++){
  const i=Math.round(j*(bars.length-1)/steps)
  labels.push('<text x="'+(j===0?0:x(i))+'" y="'+(height-2)+'" text-anchor="'+(j===0?'start':'middle')+'">'+hm(bars[i][0]+300000)+'</text>')
 }
 const volumes=bars.map((b,i)=>{
  const h=Math.max(1,b[5]*26/max),w=Math.max(.5,step*.65)
  return '<rect x="'+(x(i)-w/2)+'" y="'+(base-h)+'" width="'+w+'" height="'+h+'" fill="var(--'+(b[4]>=b[1]?'up':'dn')+')" opacity=".47"/>'
 })
 chart.setAttribute('viewBox','0 0 '+width+' '+height)
 chart.setAttribute('tabindex','0')
 chart.setAttribute('aria-label','最近 '+(bars.length/12)+' 小时，五分钟收盘与成交量。方向键逐根查看')
 chart.innerHTML='<defs><linearGradient id="area" x1="0" y1="0" x2="0" y2="1"><stop stop-color="'+color+'" stop-opacity=".25"/><stop offset="1" stop-color="'+color+'" stop-opacity=".01"/></linearGradient></defs>'+
  labels.join('')+volumes.join('')+'<path d="'+path+' V'+y1+' H'+x0+'Z" fill="url(#area)"/>'+
  '<path d="'+path+'" fill="none" stroke="'+color+'" stroke-width="1.8" stroke-linejoin="round"/>'+
  '<circle cx="'+x1+'" cy="'+y(close)+'" r="3" fill="'+color+'"/>'+
  '<g visibility="hidden"><line y1="3" y2="'+base+'" stroke="var(--muted)" stroke-dasharray="3 3"/><circle r="4" fill="var(--text)"/></g>'
 const marker=chart.lastElementChild
 let at=bars.length-1
 const inspect=i=>{
  at=Math.min(bars.length-1,Math.max(0,i))
  const b=bars[at]
  marker.setAttribute('visibility','visible')
  marker.setAttribute('transform','translate('+x(at)+' 0)')
  marker.lastElementChild.setAttribute('cy',y(b[4]))
  tip.style.left=x(at)<width/2?'auto':'0'
  tip.style.right=x(at)<width/2?'0':'auto'
  tip.textContent=hm(b[0]+300000)+' 收盘 '+money(b[4])+'\n量 '+money(b[5])+' BTC'
  tip.hidden=false
 }
 const hide=()=>{tip.hidden=true;marker.setAttribute('visibility','hidden')}
 chart.onpointermove=e=>inspect(Math.round((e.clientX-chart.getBoundingClientRect().left-x0)/step))
 chart.onpointerleave=chart.onblur=hide
 chart.onkeydown=e=>{
  if(e.key==='Escape')hide()
  if(['ArrowRight','ArrowLeft'].includes(e.key)){
   e.preventDefault()
   inspect(at+(e.key==='ArrowRight'?1:-1))
  }
 }
}

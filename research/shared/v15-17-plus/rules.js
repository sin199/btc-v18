// Original columns and experimental observations use the very same as-of object.
// Do not inspect any settlement or subsequent candle here.
function compute(data,tr) {
  const {cut:t,xs,hs}=data
  const last=xs.at(-1),q=t-t%(3*F)
  must(xs.at(-1).t+F===t && tr?.t===q && xs.at(-1-(t-q)/F)?.c===tr.c,'不同周期收盘不一致')
  must(xs.slice(-3).every(b=>Number.isFinite(b.ofi) && Math.abs(b.ofi)<=1),'缺少永续主动量')
  const {active:r,rows,hourly:h,last:f}=inspect(data)
  const v=V17.scan(xs,hs,rows,pullModel,'bn')[0]
  const cur=v?.due>t?v:null
  const a=[r?.s||0,tr.official,cur?.active?cur.s:0]
  const orig=[
    r?(r.reverse?'反转警告':r.fade?'动能减弱':r.why):rows[0]?.lost&&rows[0].due>=t?'已触及失效线':f.s?'等新触发':f.why,
    tr.official?tr.phase:tr.why,
    !cur?'等 V15 触发':cur.lost?'已经失效':cur.phase==='等待复核'?'等下一根收盘':cur.shape
  ]
  const dozen=xs.slice(-12)
  const avg=dozen.reduce((sum,x)=>sum+x.q,0)/dozen.reduce((sum,x)=>sum+x.v,0)
  const delta=xs.slice(-3).reduce((sum,x)=>sum+x.v*x.ofi,0)
  const sweep=swing(xs,xs.length-1)
  const s=sign(f.z)
  const blocked=!s||s*f.move<=0?'方向与幅度冲突':f.raw===-s?'反向启动风险':
    delta*s<=0?'主动量未确认':(last.c-avg)*s<=0?'均价未确认':
    h.adx<20&&sweep!==s?'震荡，等扫回':''
  const intra=r?(r.reverse?0:r.s):blocked?0:s
  const intraText=r?(r.reverse?'反转警告，暂停':'沿用有效方向'):
    blocked||(Math.abs(f.z)<MODEL.cut?'弱分数观察':h.adx<20?'扫回获支持':'量价同向观察')
  const alt=sweep*last.ofi>0?sweep:0
  const check=cur?(cur.risk?0:a[2]):alt
  const checkText=cur?(cur.risk&&a[2]?'风险偏高，暂停':orig[2]):
    alt?(alt>0?'独立观察 · 扫低收回':'独立观察 · 冲高回落'):sweep?'扫回缺少量差':'未见假突破'
  const b=[intra,tr.side,check]
  const plus=[intraText,V16Stages.labels[tr.level],checkText]
  return {t,c:last.c,a,b,orig,plus,
    adx:+h.adx.toFixed(1),delta:+delta.toFixed(2),avg:+avg.toFixed(1),
    strength:+tr.adx.toFixed(1),day:tr.day,stage:tr.level,
    sweep,ofi:+(100*last.ofi).toFixed(1),review:!!cur}
}

async function live() {
  const offset=await calibrate()
  const now=()=>Date.now()+offset
  const cut=Math.floor(now()/F)*F
  const [data,trend]=await Promise.all([feedBars(cut),trendFeed.load(cut-cut%(3*F))])
  const raw=await readBinance('trade')
  const at=now(),q=tick(raw,at)
  validateSnap({...data,q,at})
  const row=compute(data,trend.observation)
  must(now()>=cut&&now()<cut+F,'跨越收盘，重新核验')
  return {row,bars:data.xs.map(b=>[b.t+F,b.c]),offset,at,quote:q}
}

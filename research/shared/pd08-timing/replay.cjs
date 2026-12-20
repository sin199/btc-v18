// PD-08B. No dependencies beyond Node. All timestamps refer to UTC milliseconds.
function study(csv) {
  const fail = (ok, msg) => { if(!ok) throw new Error(msg) }
  const F=300000, series=new Map()
  for (const line of csv.trim().split('\n').slice(1)) {
    const [t,...x]=line.split(',').map(Number)
    fail(t%F===0 && !series.has(t) && x.length===5,'schema or duplicate')
    const p=x.slice(0,4).map(v=>Math.round(100*v))
    fail(p.every((v,i)=>Math.abs(v-100*x[i])<1e-6),'price tick')
    const [o,h,l,c]=p
    if(x[4]>0 && l>0 && l<=Math.min(o,c) && h>=Math.max(o,c)) series.set(t,{o,h,l,c})
  }
  const local=new Intl.DateTimeFormat('en-GB',{timeZone:'America/New_York',hour:'2-digit',minute:'2-digit',hourCycle:'h23'})
  const days=[]
  function path(b,j) {
    let anchor=b[j].c, first=0, bar=0, side=0
    for(let n=1;n<=12;n++) {
      const z=b[j+n]
      const up=400*z.h>=401*anchor, dn=400*z.l<=399*anchor
      if(!bar && (up||dn)) { first=Number(up)-Number(dn);bar=j+n }
      if(!side && 200*Math.abs(z.c-anchor)>=anchor) side=Math.sign(z.c-anchor)
    }
    return {first,bar,side}
  }
  function shock(b,e) {
    let delta=b[e].c-b[e-12].c
    return 100*Math.abs(delta)>=b[e-12].c ? Math.sign(delta) : 0
  }
  function market(b,j,delay) {
    if(delay>=90) return 0
    for(let e=j+2;e<=j+12;e++) {
      if(!b.slice(e-24,e+1).every(Boolean)) continue
      let s=shock(b,e)
      if(!s) continue
      let prior=false
      for(let i=e-12;i<e;i++) if(shock(b,i)===s) prior=true
      if(prior || s*400*(b[e].c-b[j].c)<3*b[j].c || s*200*(b[e].c-b[j+2].o)<b[j+2].o) continue
      const p=path(b,e-12)
      if(p.first===s && p.side===s && (p.bar-j-1)*300-delay>=600) return s
    }
    return 0
  }
  for(let year=2020;year<=2024;year++) for(let d=Date.UTC(year,2,21);d<=Date.UTC(year,11,15);d+=86400000) {
    const at=[13,14].map(h=>d+h*3600000+600000).find(t=>local.format(t)==='09:10')
    fail(!!at,'DST')
    const b=Array.from({length:61},(_,k)=>series.get(at+(k-37)*F))
    const group=[]
    for(let hour=8;hour<=10;hour++) {
      const j=36+(hour-9)*12
      const a={year,date:new Date(d).toISOString().slice(0,10),hour,decision:at+(hour-9)*3600000,
        valid:+b.slice(j-12,j+13).every(Boolean)}
      if(b.slice(j-12,j+1).every(Boolean)) a.signal=Math.sign(b[j-12].c-b[j].c)
      if(a.valid) {
        const p=path(b,j)
        for(const delay of [0,15,89,90]) {
          const lo=(p.bar-j-1)*300-delay
          const state=delay>=90?'expired':!p.bar?'quiet':!p.first?'both':!p.side?'small':p.first!==p.side?'reversal':lo>=600?'early':lo+300<600?'fast':'uncertain'
          a['state'+delay]=state
          a['y'+delay]=state==='early'?p.side:0
          a['event'+delay]=market(b,j,delay)
        }
        if(a.signal) for(const lag of [0,5,10]) {
          const x=b[j+1+lag/5].o, y=b[j+12].c, s=a.signal
          a['right'+lag]=+(s*(y-x)>0)
          for(const [key,fee,slip] of [['raw',0,0],['net',5,2],['stress',10,5]]) {
            const buy=x*(1+s*slip/10000),sell=y*(1-s*slip/10000)
            a[key+lag]=(s*10000*(sell-buy)-fee*(buy+sell))/x
          }
        }
      }
      group.push(a)
    }
    const common=+group.every(x=>x.valid)
    for(const x of group) days.push({...x,common})
  }
  fail(days.length===4050,'calendar length')
  const rows=[]
  for(const year of [2020,2021,2022,2023,2024,'all']) for(const hour of [8,9,10]) {
    const group=days.filter(x=>x.common && x.hour===hour && (year==='all'||x.year===year))
    for(const side of [0,1,-1]) {
      const calls=group.filter(x=>x.signal && (!side||x.signal===side))
      const a={year,hour,side,days:group.length,calls:calls.length,fast:calls.filter(x=>x.state15==='fast').length}
      for(const delay of [0,15,89,90]) for(const key of ['y','event']) {
        const k=key+delay
        const selected=group.filter(x=>x[k] && (!side||x[k]===side))
        a[k]=selected.length
        a[k+'Hit']=selected.filter(x=>x[k]===x.signal).length
        a[k+'Miss']=selected.length-a[k+'Hit']
        a[k+'Trend']=selected.filter(x=>x[k]===-x.signal).length
      }
      for(const lag of [0,5,10]) for(const key of ['raw','net','stress','right']) {
        a[key+lag]=calls.length?calls.reduce((s,x)=>s+x[key+lag],0)/calls.length:null
      }
      rows.push(a)
    }
  }
  function format(items) {
    const keys=Array.from(new Set(items.flatMap(Object.keys)))
    return keys.join(',')+'\n'+items.map(r=>keys.map(k=>r[k]??'').join(',')).join('\n')+'\n'
  }
  return {daily:format(days),summary:format(rows),days,rows}
}
if(typeof require!=='undefined' && require.main===module) {
  const fs=require('node:fs'),z=require('node:zlib'),path=require('node:path')
  const gz=fs.readFileSync(path.join(__dirname,'archive/ny.csv.gz'))
  if(require('node:crypto').createHash('sha256').update(gz).digest('hex')!=='c563b5583f150bac2a00eaf5eadcca8214f1228fe0fd9028de3b16cbc87d738d') throw Error('archive mismatch')
  const out=process.argv[2]
  const r=study(z.gunzipSync(gz).toString('utf8'))
  fs.mkdirSync(out)
  for(const key of ['daily','summary']) fs.writeFileSync(path.join(out,key+'.csv'),r[key],{flag:'wx'})
}

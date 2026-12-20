// Calendar diagnostic for fixed 09:10 New York decisions.
function weekday(primary,ledger) {
  const parse=csv=>{
    const [keys,...rows]=csv.trim().split('\n').map(x=>x.split(','))
    return rows.map(row=>Object.fromEntries(keys.map((k,i)=>[k,row[i]])))
  }
  const early=parse(primary).filter(x=>x.hour==='9' && x.common==='1')
  const late=parse(ledger).filter(x=>x.policy==='NY')
  const all=[...early.map(x=>({v:'bn',d:+x.decision,y:+x.y15,e:+x.event15,s:+x.signal,
                               net:x.net5===''?null:+x.net5})),
             ...late.map(x=>({v:x.venue,d:+x.decision_ms,y:+x.y,e:+x.event_y,s:+x.reverse,net:null}))]
  const local=new Intl.DateTimeFormat('en-GB',{timeZone:'America/New_York',weekday:'short',hour:'2-digit',minute:'2-digit',hourCycle:'h23'})
  const groups=new Map()
  for(const r of all){
    const date=new Date(r.d),label=local.format(date)
    if(!label.endsWith('09:10')) throw Error('clock mismatch')
    r.week=!/^S/.test(label)
    const key=r.v+','+date.getUTCFullYear()
    if(!groups.has(key))groups.set(key,[])
    groups.get(key).push(r)
  }
  const out=[]
  for(const [key,g] of groups) {
    const [venue,year]=key.split(',')
    if(new Set(g.map(x=>x.d)).size!==g.length) throw Error('duplicate')
    for(const part of ['all','weekdays','weekend']) {
      const a=g.filter(x=>part==='all'||x.week===(part==='weekdays'))
      const priced=a.filter(x=>x.net!==null)
      const r={venue,year,part,n:a.length,priced:priced.length,
               net5:priced.length?priced.reduce((s,x)=>s+x.net,0)/priced.length:''}
      for(const k of ['y','e']) {
        const hit=a.filter(x=>x[k]!==0)
        r[k]=hit.length
        r[k+'Long']=hit.filter(x=>x[k]===1).length
        r[k+'Short']=hit.filter(x=>x[k]===-1).length
        r[k+'Trend']=hit.filter(x=>x[k]===-x.s).length
        r[k+'Reverse']=hit.filter(x=>x[k]===x.s).length
        r[k+'UpRight']=hit.filter(x=>x[k]===1 && x.s===1).length
        r[k+'DownRight']=hit.filter(x=>x[k]===-1 && x.s===-1).length
        r[k+'Wrong']=r[k+'Trend']
        r[k+'Silent']=hit.filter(x=>x.s===0).length
        r[k+'Per100']=100*r[k+'Reverse']/a.length
      }
      out.push(r)
    }
    const [a,w,b]=out.slice(-3)
    for(const k of ['n','y','e','yReverse','eReverse']) if(w[k]+b[k]!==a[k]) throw Error(k)
    w.pass=+(5*w.n<=4*a.n && a.y>0 && a.e>0 && 10*w.y>=9*a.y && 10*w.e>=9*a.e && w.yPer100>a.yPer100)
  }
  const keys=[...Object.keys(out[0]),'pass']
  return keys.join(',')+'\n'+out.map(r=>keys.map(k=>r[k]??'').join(',')).join('\n')+'\n'
}
if(typeof require!=='undefined' && require.main===module) {
  const fs=require('node:fs'),read=f=>fs.readFileSync(require('node:path').join(__dirname,f),'utf8')
  process.stdout.write(weekday(read('history-js/primary.csv'),read('results/ledger.csv')))
}

'use strict'
// Post hoc decomposition. Keep the denominator fixed even for non-events.
const {disk,parse,ok,csv,sum}=require('./fit.cjs')
function attribution(read=disk){
  const rows=parse(read('pd12-persistence/ledger.csv'))
  const results=parse(read('pd12-persistence/summary.csv')).filter(x=>x.group==='all'&&x.side===0)
  const avg=rule=>results.find(x=>x.rule===rule).net5
  const out=[]
  for(const rule of ['joint','adjusted']){
    const changed=rows.filter(r=>r.wick!==r[rule])
    for(const status of ['recovered','lost','other']){
      const events=changed.filter(r=>status===(r.target5===0?'other':r.target5===r[rule]?'recovered':'lost'))
      const delta=sum(events.map(r=>(r[rule]-r.wick)*10000.001*r.move5))
      out.push({rule,status,changes:events.length,times:new Set(events.map(r=>r.t)).size,
        longToShort:events.filter(r=>r.wick===1).length,shortToLong:events.filter(r=>r.wick===-1).length,
        contributionBp:delta/rows.length})
    }
    ok(Math.abs(sum(out.slice(-3).map(x=>x.contributionBp))-(avg(rule)-avg('wick')))<1e-9)
  }
  return out
}
module.exports={attribution}
if(require.main===module)process.stdout.write(csv(attribution()))

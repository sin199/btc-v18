// Separate retrospective scoring of the week. Stages are already fixed by replay.
const assert=require('node:assert/strict')
const fs=require('node:fs')
const {week,recent}=require('./replay.cjs')
const time=t=>new Date(t+28800000).toISOString().slice(5,16).replace("T"," ")
const rows=week()
const candles=recent().data.quarter.slice(-rows.length)
const last=rows.findLastIndex(r=>r.ended)
assert.equal(rows.length-1-last,164)
const observations=[]
const counts=new Map()
for(let i=last+1;i<rows.length;i++) {
  const r=rows[i]
  assert.equal(r.official,0)
  assert.equal(r.t,candles[i].t+900000)
  const key=r.level+','+r.side
  const c=counts.get(key)||{frames:0,starts:0}
  c.frames++
  counts.set(key,c)
  if(!r.side || (r.level===rows[i-1].level && r.side===rows[i-1].side)) continue
  c.starts++
  const entry=candles[i+2]
  if (entry) assert.equal(entry.t,r.t+900000)
  const line=[r.t,time(r.t),r.level,r.side,entry?.o]
  for (const mins of [30,45,60]) {
    const exit=candles[i+2+mins/15]
    if(exit) assert.equal(exit.t,entry.t+mins*60000)
    line.push(exit?.o,exit?Number(r.side*(exit.o-entry.o)>0):'')
  }
  observations.push(line.join(','))
}
console.log([...counts])
fs.writeFileSync(__dirname+'/results/idle41.csv',
  't,beijing,level,side,entry_after_15m,price30,hit30,price45,hit45,price60,hit60\n'+observations.join('\n')+'\n')

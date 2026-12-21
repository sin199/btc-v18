// Use only pure computations from the pinned repository, never its clients.
const fs = require('node:fs')
const path = require('node:path')
const assert = require('node:assert/strict')
const {execFileSync} = require('node:child_process')
const root = process.argv[2]
const git = (...args) => execFileSync('git',args,{cwd:root,encoding:'utf8'}).trim()
assert.equal(git('rev-parse','HEAD'),'24c949d38e00ae6fd6a97fd3a777c15f384f30eb')
assert.equal(git('diff','--name-only','HEAD','--','versions'),'')
const {fn,src} = require(path.join(root,'versions/v17/study/features.cjs'))
assert.equal(src('muse-v15.txt'),fs.readFileSync(path.join(root,'versions/v15/src/muse-v15.txt'),'utf8'))

const [start,rows] = JSON.parse(fs.readFileSync(0,'utf8'))
const xs = [], hs = [], valid = []
const F = 300000, D = 288
const badPrice = [0], badBasis = [0]
for(const [t,o,h,l,c,v,q,index,mark] of rows) {
  const i = xs.length
  assert.equal(t,rows[0][0]+i*F)
  let total = 0
  if(i >= 20*D) {
    for(let day=1;day<=20;day++) {
      const past = xs[i-day*D].v
      total += past===null ? NaN : past
    }
  }
  const rvol = total>0 && v>0 ? 20*v/total : null
  xs.push({t,o,h,l,c,v,q,index,mark,rvol,ofi:null})
  badPrice.push(badPrice[i]+Number(!v))
  badBasis.push(badBasis[i]+Number(!index || !mark))
  const lastHour = Math.floor((i+1)/12)*12
  if(lastHour === i+1) {
    const z = xs.slice(-12)
    hs.push({t:z[0].t,o:z[0].o,c,h:Math.max(...z.map(x=>x.h)),l:Math.min(...z.map(x=>x.l))})
  }
  valid.push(Boolean(rvol && lastHour >= 1800 &&
    badPrice[i+1] === badPrice[lastHour-1800] && badBasis[i+1] === badBasis[i-72]))
}

const all = fn.trends(hs,hs.length)
const output = Array(xs.length-start).fill(null)
const ready = i => valid.slice(i-6,i+1).every(Boolean)
let i = start
while(i < xs.length) {
  if(!ready(i)) { i++; continue }
  const a = i
  while(i < xs.length && ready(i)) i++
  // A fresh run needs the six prior *raw* calls and their full feature windows.
  const base = a-200
  const tape = fn.tape14(xs.slice(base,i), all, 200, fn.MODEL)
  for(let j=a;j<i;j++) {
    const x = tape[j-base]
    assert([-1,0,1].includes(x.call))
    output[j-start] = x.call
    if(x.call || j===a || j%257===0) {
      const hours = hs.slice(0,Math.floor((j+1)/12))
      const now = fn.trends(hours,3)
      // Only the prefix through T can participate in this independent decision.
      const b = fn.tape14(xs.slice(j-200,j+1),now,200,fn.MODEL)[200]
      assert.deepEqual(b,x)
    }
  }
}
console.log(JSON.stringify(output))

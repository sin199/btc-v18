// Pure archived V15 features only. No original clients, state, or historical trades.
const fs = require('node:fs')
const path = require('node:path')
const assert = require('node:assert/strict')
const {execFileSync} = require('node:child_process')
const root = process.argv[2]
const git = (...args) => execFileSync('git', args, {cwd:root,encoding:'utf8'}).trim()
assert.equal(git('rev-parse','HEAD'), '24c949d38e00ae6fd6a97fd3a777c15f384f30eb')
assert.equal(git('diff','--name-only','HEAD','--','versions'), '')
const {fn,src} = require(path.join(root,'versions/v17/study/features.cjs'))
assert.equal(src('muse-v15.txt'),fs.readFileSync(path.join(root,'versions/v15/src/muse-v15.txt'),'utf8'))
assert.equal(fn.MODEL.horizon, 6)
const {begin,first,rows,hours,flags} = JSON.parse(fs.readFileSync(0,'utf8'))
const xs = []
for(const [o,h,l,c,v,q,index,mark] of rows) {
  const i = xs.length
  let total = 0
  if(i>=20*288) {
    for(let k=1;k<=20;k++) total += xs[i-k*288].v ?? NaN
  }
  const rvol = v && total>0 ? 20*v/total : null
  xs.push({t:begin+i*300000,o,h,l,c,v,q,index,mark,rvol,ofi:null})
}

function replay(feed, ok) {
  const hs = feed.map((b,i) => {
    if(!b) return null
    const [o,h,l,c] = b
    return {t:begin+i*3600000,o,h,l,c}
  })
  // No gap compression: use separate contiguous runs, requiring 150 full hours anew.
  const trends = new Map()
  let j = 0
  while(j<hs.length) {
    if(!hs[j]) {j++;continue}
    const a=j
    while(j<hs.length && hs[j]) j++
    for(const [time,x] of fn.trends(hs.slice(a,j),j-a)) trends.set(time,x)
  }
  const output = Array(ok.length).fill(null)
  assert.equal(xs.length, first+ok.length)
  let i=0
  while(i<ok.length) {
    if(!ok[i]) {i++;continue}
    const a=i
    while(i<ok.length && ok[i]) i++
    const tape = fn.tape14(xs.slice(first+a-200,first+i), trends, 200, fn.MODEL)
    for(let k=a;k<i;k++) {
      const b = tape[k-a+200], z = k+first
      assert([-1,0,1].includes(b.call) && Number.isFinite(b.sigma))
      assert.equal(b.t, xs[z].t+300000)
      if(b.call || k===a || k%251===0) {
        // Rebuild the last six raw calls without access to any future bars.
        const n = Math.floor((z+1)/12)
        const closed = hs.slice(n-150-Number((z+1)%12<6),n)
        assert(closed.every(Boolean))
        const check = fn.tape14(xs.slice(z-200,z+1),fn.trends(closed,2),200,fn.MODEL)[200]
        assert.deepEqual(check,b)
      }
      output[k]=[b.call,b.sigma]
    }
  }
  return output
}
console.log(JSON.stringify(hours.map((h,i)=>replay(h,flags[i]))))

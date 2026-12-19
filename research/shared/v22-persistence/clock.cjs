// Only pure archived functions, no app or trading clients. Input is validated by journal.py.
const fs=require('node:fs')
const path=require('node:path')
const assert=require('node:assert/strict')
const cp=require('node:child_process')
const [root,feed]=process.argv.slice(2).map(x=>path.resolve(x))
const git=(...args)=>cp.execFileSync('git',args,{cwd:root,encoding:'utf8'}).trim()
assert.equal(git('rev-parse','HEAD'),'24c949d38e00ae6fd6a97fd3a777c15f384f30eb')
assert.equal(git('diff','--name-only','HEAD','--','versions','research'),'')
const {load,src,fn}=require(path.join(root,'versions/v17/study/features.cjs'))
const append=JSON.parse(fs.readFileSync(feed))
const H=3600000,F=300000,D=288
const answer=[]
for (const k of ['bn','okx']) {
  const {xs,hs}=load(k)
  const model=JSON.parse(src('v17-'+k+'.json'))
  assert.equal(model.venue,k)
  assert.equal(model.version,'17.1')
  for(const [t,o,h,l,c,v,q,buy,index,mark] of append[k]){
    assert.equal(xs.at(-1).t+F,t)
    let total=0
    for(let j=1;j<=20;j++) total+=xs[xs.length-j*D].v
    xs.push({t,o,h,l,c,v,q,index,mark,rvol:20*v/total,ofi:k==='bn'?(2*buy-v)/v:null})
    if(xs.length%12===0){
      const batch=xs.slice(-12)
      hs.push({t:batch[0].t,o:batch[0].o,h:Math.max(...batch.map(b=>b.h)),
               l:Math.min(...batch.map(b=>b.l)),c})
    }
  }
  // Include the previous Dec 18 Beijing day for a row-by-row check of the prior commit.
  const first=365*D+40*12-1
  const hh=fn.trends(hs,hs.length)
  const tape=fn.tape14(xs,hh,first-6,fn.MODEL)
  for(let i=first;i<xs.length;i++){
    const t=xs[i].t+F,r=tape[i],s=r.call
    const closed=fn.trends(hs.slice(0,Math.floor((i+1)/12)),3)
    assert.deepEqual(fn.tape14(xs.slice(0,i+1),closed,i,fn.MODEL)[i],r)
    const row={venue:k,t,i,price:xs[i].c,side:s}
    if(s){
      row.limit=fn.levels(xs[i],{sigma:r.sigma},.1,s).limit
      if(i+1<xs.length){
        const at=t+F
        const prior=fn.trends(hs.slice(0,Math.floor((i+2)/12)),1).get(Math.floor(at/H)*H)
        const f=fn.V17.extract(xs.slice(0,i+2),i,s,row.limit,prior,k)
        assert.equal(at,f.at)
        const check=fn.V17.decide(f,model)
        Object.assign(row,{at,passed:check.pass,valid:!check.invalid,risk:!check.invalid&&check.risk,
          danger:check.danger,dir:check.dir,reference:f.reference})
      }
    }
    answer.push(row)
  }
}
console.log(JSON.stringify(answer))

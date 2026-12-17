import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {predict} from '../web/engine.mjs'
for(const k of ['bn','okx']){
 const {model,rows}=JSON.parse(readFileSync(new URL(k+'-archive.json',import.meta.url)))
 let max=0
 for(const r of rows)for(const variant of ['price','full']){
  const sc=predict(model,r.bars,r.htf,variant==='price'?null:r.extra)
  max=Math.max(max,Math.abs(sc.long-r[variant][0]),Math.abs(sc.short-r[variant][1]))
 }
 assert(max<1e-9,String(max))
 console.log(k,rows.length*2,'score pairs checked, maximum deviation',max)
}

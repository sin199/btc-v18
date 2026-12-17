import {snapshot} from '../web/market.mjs'
import {classify} from '../web/engine.mjs'
import fs from 'node:fs'
import {promisify} from 'node:util'
import {execFile} from 'node:child_process'
if(process.argv.includes('--curl'))globalThis.fetch=async url=>new Response((await promisify(execFile)('curl',['-fsS','--max-time','10',url])).stdout)
const venue=process.argv.includes('--bn')?'bn':'okx'
const model=JSON.parse(fs.readFileSync(new URL('../web/'+venue+'.json',import.meta.url)))
try{
 const z=await snapshot(model)
 const result=classify(model,venue,z.bars,z.end,z.htf)
 console.log({venue,variant:'Price',end:z.end,length:z.bars.length,quoteValidated:z.trade.price>0,modelValid:Number.isFinite(result.long)})
}catch(e){console.error(e.message);process.exitCode=1}

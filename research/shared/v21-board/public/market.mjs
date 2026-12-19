import {fetchFeed} from './feed.mjs'
import {evaluate} from './model.mjs'

// The optional same-origin Worker runs the same collector. Never combine partial
// snapshots, even when a market is reachable from just one of the two locations.
export async function readMarket(direct=fetchFeed, request=fetch, now=Date.now){
  let primary
  try {
    const data=await direct()
    return {data,decisions:evaluate(data),via:'浏览器'}
  } catch (err) {
    primary=err
  }
  const controller=new AbortController()
  const timer=setTimeout(()=>controller.abort(),18000)
  try {
    const response=await request('./api/market',{cache:'no-store',signal:controller.signal,redirect:'error'})
    if(!response.ok)throw new Error()
    const data=await response.json()
    const time=now()
    if(!Number.isSafeInteger(data.asOf)||Math.abs(data.asOf-time)>30000)throw new Error()
    for(const m of [data.bn,data.by]){
      if(!Number.isFinite(m.price)||m.price<=0||!Number.isFinite(m.dayChange)||
         m.recent?.length!==576||m.bars?.length!==999||m.rates?.length!==199)throw new Error()
      const last=Math.floor(data.asOf/300000)*300000
      for(const [i,row] of m.recent.entries()){
        const [t,o,h,l,c,v]=row
        if(t!==last+(i-576)*300000||!row.every(Number.isFinite)||l<=0||
           h<Math.max(o,c)||l>Math.min(o,c)||v<=0)throw new Error()
      }
    }
    return {data,decisions:evaluate(data),via:'站内'}
  } catch {
    throw primary
  } finally {clearTimeout(timer)}
}

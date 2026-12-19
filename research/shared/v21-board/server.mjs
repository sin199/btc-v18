import {fetchFeed} from './public/feed.mjs'

import {readLegacy} from './public/legacy.mjs'

// No account, visitor data, arbitrary URLs or incoming headers are forwarded.
const publicMarket=(url,{signal})=>fetch(url,{
  signal,redirect:'error',headers:{'Cache-Control':'no-cache','Accept':'application/json'}
})
function cache(collect,now){
  let inFlight, last
  return async function market(){
    if(last&&now()>=last.asOf&&now()-last.asOf<8000&&
       Math.floor(now()/300000)===Math.floor(last.asOf/300000))return last
    if(!inFlight)inFlight=collect().then(f=>{last=f;return last}).finally(()=>{inFlight=null})
    return inFlight
  }
}
export function makeServer(files,collect=()=>fetchFeed(publicMarket),now=Date.now,older=()=>readLegacy(publicMarket)){
  const fresh={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'}
  const market=cache(collect,now), legacy=cache(older,now)
  return {async fetch(request){
    const path=new URL(request.url).pathname
    if(!['GET','HEAD'].includes(request.method))return new Response(null,{status:405,headers:{Allow:'GET, HEAD'}})
    if(path==='/api/market'||path==='/api/legacy'){
      try {
        const data=await (path==='/api/market'?market:legacy)()
        if(!Number.isFinite(data.asOf)||Math.abs(now()-data.asOf)>30000||
            Math.floor(now()/300000)!==Math.floor(data.asOf/300000))throw new Error('Stale data')
        return Response.json(data,{headers:fresh})
      }catch{
        return Response.json({error:'行情不可用'},{status:503,headers:fresh})
      }
    }
    const key=path==='/'?'/index.html':path
    if(!Object.hasOwn(files,key))return new Response('Not found',{status:404})
    const [type,content]=files[key]
    return new Response(request.method==='HEAD'?null:content,{
      headers:{...fresh,'Content-Type':type+'; charset=utf-8','Referrer-Policy':'no-referrer'}
    })
  }}
}

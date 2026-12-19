import {fetchFeed} from './public/feed.mjs'
import {readLegacy} from './public/legacy.mjs'

// No account, visitor data, arbitrary URLs or incoming headers are forwarded.
async function publicMarket(url,{signal}){
  // Workers support manual redirect handling. The collectors require a 2xx
  // response, so an exchange redirect cannot change the destination.
  const venue=new URL(url).hostname
  let res
  try{
    res=await fetch(url,{
      signal,redirect:'manual',headers:{'Cache-Control':'no-cache','Accept':'application/json'}
    })
  }catch(err){
    const reason=signal.aborted?'timeout':err instanceof TypeError?'request type':'connection'
    console.warn('BTC public feed',venue,reason)
    throw err
  }
  if(!res.ok)console.warn('BTC public feed',venue,'HTTP',res.status)
  return res
}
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
      }catch(error){
        const cause=error.message==='Stale data'?'stale':
          /时差|过期|校时|时间偏差/.test(error.message)?'clock':
          /HTTP |连接失败/.test(error.message)?'upstream':'data unavailable'
        console.warn('BTC feed paused',path,cause)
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

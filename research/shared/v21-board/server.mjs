import {fetchFeed} from './public/feed.mjs'

// No account, visitor data, arbitrary URLs or incoming headers are forwarded.
async function publicFeed(){
  // Only the fixed market URLs are requested. Browser-specific Request options
  // and any incoming cookies or authorisation are excluded from subrequests.
  return fetchFeed((url,{signal})=>fetch(url,{
    signal,redirect:'error',headers:{'Cache-Control':'no-cache','Accept':'application/json'}
  }))
}
export function makeServer(files,collect=publicFeed,now=Date.now){
  const fresh={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'}
  let inFlight, last
  async function market(){
    if(last&&now()>=last.asOf&&now()-last.asOf<8000&&
       Math.floor(now()/300000)===Math.floor(last.asOf/300000))return last
    if(!inFlight)inFlight=collect().then(f=>{last=f;return last}).finally(()=>{inFlight=null})
    return inFlight
  }
  return {async fetch(request){
    const path=new URL(request.url).pathname
    if(!['GET','HEAD'].includes(request.method))return new Response(null,{status:405,headers:{Allow:'GET, HEAD'}})
    if(path==='/api/market'){
      try {
        const data=await market()
        if(Math.abs(now()-data.asOf)>30000)throw new Error('Stale data')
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

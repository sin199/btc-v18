const cors={'Cache-Control':'no-store','Content-Type':'application/json; charset=utf-8'}
let recent=null,pending=null
async function read(url){
 const controller=new AbortController()
 const timer=setTimeout(()=>controller.abort(),10000)
 try{
   const r=await fetch(url,{redirect:'manual',signal:controller.signal,headers:{'Accept':'application/javascript,text/plain,*/*'}})
   if(!r.ok)throw Error('source '+r.status)
   return await r.text()
 }finally{clearTimeout(timer)}
}
export default {
 async fetch(req){
   const url=new URL(req.url)
   if(!['GET','HEAD'].includes(req.method))return new Response('Unsupported',{status:405})
   if(url.pathname==='/market'){
     try{
       const at=Date.now()
       if(!recent||at-recent.at>20000){
         if(!pending)pending=Feed.collect(read,at).finally(()=>{pending=null})
         recent=await pending
       }
       return Response.json(recent,{headers:cors})
     }catch(e){console.error('XAU source',e.name,String(e.message).slice(0,100));
       return Response.json({error:/^(source \d{3}|[\u4e00-\u9fa5]+)/.test(e.message)?e.message:'unavailable'},{status:503,headers:cors})
     }
   }
   if(!['/','/index.html'].includes(url.pathname))return new Response('Not found',{status:404})
   return new Response(req.method==='HEAD'?null:PAGE,{headers:{'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-cache','Referrer-Policy':'no-referrer','X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; img-src data:; base-uri 'none'; form-action 'none'"}})
 }
}

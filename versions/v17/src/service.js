const reply=(body,contentType,status=200,extra={})=>new Response(body,{status,headers:{'content-type':contentType+'; charset=utf-8','Cache-Control':'no-store, max-age=0','X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer',...extra}});
export default {async fetch(req){
 const p=new URL(req.url).pathname;
 if(req.method!=='GET'&&req.method!=='HEAD')return reply('GET only','text/plain',405);
 if(['/', '/index.html','/v15/signals','/v15/signals/','/signals','/v16','/v16/','/v16/signals','/v16/signals/','/v17','/v17/','/v17/signals','/v17/signals/'].includes(p))return reply(signals,'text/html');
 if(p==='/v17/muse'||p==='/v17/muse/')return reply(paperPage,'text/html');
 if(p==='/BTC-V17-Muse.txt')return reply(observer,'text/plain',200,{'Content-Disposition':'attachment; filename="BTC-V17-Muse.txt"'});
 if(p==='/BTC-V17-Study.xlsx')return new Response(req.method==='HEAD'?null:Uint8Array.from(atob(observerReport),x=>x.charCodeAt(0)),{headers:{
  'Content-Type':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  'Content-Disposition':'attachment; filename="BTC-V17-Study.xlsx"',
  'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'}});
 if(p==='/BTC-V16-Binance.xlsx')return new Response(req.method==='HEAD'?null:Uint8Array.from(atob(trendReview),x=>x.charCodeAt(0)),{headers:{
  'Content-Type':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  'Content-Disposition':'attachment; filename="BTC-V16-Binance.xlsx"',
  'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'}});
 if(p==='/v15/kronos.js')return reply(kronosWorker,'text/javascript');
 if(['/v14','/v14/'].includes(p))return reply(html,'text/html');
 if(p==='/BTC-V14-Muse.txt')return reply(muse,'text/plain',200,{'Content-Disposition':'attachment; filename="BTC-V14-Muse.txt"'});
 if(p==='/v15'||p==='/v15/')return reply(transfer,'text/html');
 if(p==='/BTC-V15-Muse.txt')return reply(v15,'text/plain',200,{'Content-Disposition':'attachment; filename="BTC-V15-Muse.txt"'});
 const key=p.slice(5),history=historyPath(key);
 if(p.startsWith('/okx/')&&(history||Object.hasOwn(PATHS,key)||/^d[0-9]{5}$/.test(key))){
  try{
   const a=await fetch('https://www.okx.com/api/v5/'+(history||endpoint(key)),{headers:{'Cache-Control':'no-cache','Accept':'application/json'},redirect:'error'});
   if(!a.ok)return reply('{}','application/json',a.status);
   const r=await a.json();
   if(!Array.isArray(r?.data)||r.code!=='0')throw Error();
   return reply(JSON.stringify({code:'0',data:r.data}),'application/json')
  }catch{return reply('{}','application/json',502)}
 }
 return reply('Not found','text/plain',404)
}};

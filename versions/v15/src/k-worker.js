// Verify the official immutable model files before inference. No signals leave this browser.
const must=(v,m)=>{if(!v)throw Error(m||'模型校验失败')};
const hex=ab=>Array.from(new Uint8Array(ab),v=>v.toString(16).padStart(2,'0')).join('');
const digest=async bytes=>hex(await crypto.subtle.digest('SHA-256',bytes));
const values=new Map();
function sha(s){must(values.has(s));return values.get(s)}
let models=null;
async function safetensors(spec){
 const url='https://huggingface.co/NeoQuasar/'+spec.name+'/resolve/'+spec.rev+'/model.safetensors';
 let db=null,buf=null;
 try{db=await caches.open('btc-v15-pinned-v1');const hit=await db.match(url);if(hit)buf=await hit.arrayBuffer()}catch{}
 if(buf&&(buf.byteLength!==spec.bytes||await digest(buf)!==spec.hash)){buf=null;try{await db.delete(url)}catch{}}
 if(!buf){
  const c=new AbortController(),timer=setTimeout(()=>c.abort(),140000);
  try{
   const r=await fetch(url,{credentials:'omit',referrerPolicy:'no-referrer',signal:c.signal});
   must(r.ok,'模型下载失败');buf=await r.arrayBuffer()
  }finally{clearTimeout(timer)}
  must(buf.byteLength===spec.bytes&&await digest(buf)===spec.hash,'模型文件校验失败');
  try{await db.put(url,new Response(buf))}catch{}
 }
 const head=new DataView(buf).getUint32(0,true);
 const table=JSON.parse(new TextDecoder().decode(new Uint8Array(buf,8,head))),args=Object.create(null);
 for(const [key,v] of Object.entries(table)){
  if(v.dtype!=='F32')continue;
  const [a,b]=v.data_offsets;args[key]={shape:v.shape,flat:new Float32Array(buf,8+head+a,(b-a)/4)}
 }
 return args
}
async function runModel(bars){
 const cut=bars.at(-1)[0]+300000;
 values.clear();
 await Promise.all(Array.from({length:192},async(_,i)=>{
  const s='K15a|'+cut+'|'+Math.floor(i/16)+'|'+(i%16);
  values.set(s,await digest(new TextEncoder().encode(s)))
 }));
 return kPredict(models,bars)
}
async function calculate(bars){
 if(!models){
  const nets=[];
  for(const w of smallSpec)nets.push(await safetensors(w));
  models=nets
 }
 return runModel(bars)
}
self.onmessage=async e=>{
 const {id,bars}=e.data;
 try{const result=await calculate(bars);self.postMessage({id,result})}
 catch{self.postMessage({id,error:true})}
}

const fs=require('fs'),assert=require('assert/strict');
const home=require('node:path').resolve(__dirname,'..'),src=n=>fs.readFileSync(home+'/src/'+n,'utf8');
const orig=src('muse-v15.txt');
const fn=new Function(orig.slice(orig.indexOf('const KEY='),orig.indexOf('const PATHS='))+src('v17.js')+';return {V17,MODEL,trends,tape14,levels}')();
function load(venue){
 const bin=fs.readFileSync(__dirname+'/../../../research/'+(venue==='bn'?'binance':'okx')+'.bin'),n=venue==='bn'?10:9;
 const a=new Float64Array(bin.buffer,bin.byteOffset,bin.length/8),xs=[],hs=[];
 for(let j=0;j<a.length;j+=n){
  const line=a.subarray(j,j+n),[t,o,h,l,c,v,q]=line;
  let sum=0;
  const i=j/n;if(i>=5760)for(let k=1;k<=20;k++)sum+=xs[i-288*k].v;
  xs.push({t,o,h,l,c,v,q,rvol:sum?20*v/sum:null,index:line.at(-2),mark:line.at(-1),ofi:n===10?(2*line[7]-v)/v:null});
  if(i%12===11){const y=xs.slice(-12);hs.push({t:y[0].t,o:y[0].o,h:Math.max(...y.map(b=>b.h)),l:Math.min(...y.map(b=>b.l)),c})}
 }
 return {xs,hs,hh:fn.trends(hs,hs.length)}
}
if(require.main===module)for(const k of ['bn','okx']){
 const {xs,hh}=load(k),calls=JSON.parse(fs.readFileSync(k+'.calls'));
 const rows=calls.map(([i,s,sigma,fold])=>{
  const limit=fn.levels(xs[i],{sigma},.1,s).limit;
  const t=xs[i].t+600000,hr=hh.get(t-t%3600000);
  const f=fn.V17.extract(xs,i,s,limit,hr,k);
  const valid=(f.reference-limit)*s>0;
  const entry=xs[i+2].o,finish=xs[i+6].c;
  const hit=xs.slice(i+2,i+7).some(b=>(b.c-limit)*s<=0);
  const late=xs[i+3].o;
  return {...f,valid,i,fold,finish,entry,late,hit,ok:s*(finish-f.reference)>0,
   openOk:s*(finish-entry)>0,laterOk:s*(finish-late)>0,net:1e4*s*(finish/entry-1)-10*(1+finish/entry)}
 });
 fs.writeFileSync(k+'.json',JSON.stringify(rows))
}
module.exports={load,fn,src}

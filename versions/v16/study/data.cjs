const fs=require('fs'),root=require('node:path').resolve(__dirname,'..'),load=p=>fs.readFileSync(root+'/src/'+p,'utf8');
const H=3600000,F=H/12,Q=H/4,D=24*H,B=4*H;
const buf=fs.readFileSync(__dirname+'/../../../research/binance.bin'),f=new Float64Array(buf.buffer,buf.byteOffset,buf.length/8);
function bar([t,o,h,l,c,v,q,buy,index,mark]){return {t,o,h,l,c,v,q,buy,index,mark}}
const xs=Array.from({length:f.length/10},(_,i)=>bar(f.subarray(i*10,i*10+10)));
function agg(n){
 const bars=[];
 for(let i=0;i<xs.length;i+=n){
  const a=xs.slice(i,i+n),sum=k=>a.reduce((v,r)=>v+r[k],0);
  bars.push({t:a[0].t,o:a[0].o,h:Math.max(...a.map(x=>x.h)),l:Math.min(...a.map(x=>x.l)),c:a.at(-1).c,v:sum('v'),buy:sum('buy'),q:sum('q')})
 }
 return bars
}
const spot=require('./spot.json').map(bar),day=agg(288),four=agg(48),hour=agg(12),quarter=agg(3),cut=xs.at(-1).t+F,start=xs[0].t+B*200;
const input={spot,day,four,hour,quarter,start,cut};
const V16=new Function(load('trend.js')+';return V16')();
module.exports={load,xs,input,V16,H,F,D,Q,B,root};

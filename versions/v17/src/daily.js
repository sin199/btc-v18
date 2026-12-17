// Daily model outcomes. Independent of Muse state, delivery and scheduling.
const dayStart=t=>Math.floor((t+8*H)/D)*D-8*H;
const dayCache={five:new Map(),hour:new Map(),vol:new Map()};
function resultOf(r){
 if(r.finish==null)return 'waiting';
 const diff=r.s*(r.finish-r.price);
 return diff>0?'correct':diff<0?'wrong':'flat'
}
function resultLabel(r){
 const key=resultOf(r);
 return {correct:'<b class="up">对</b>',wrong:'<b class="down">错</b>',flat:'持平',waiting:'待到期'}[key]
}
function scores(rows,warnings){
 const a={correct:0,wrong:0,flat:0,waiting:0,lost:0};
 for(const r of rows){a[resultOf(r)]++;if(r.lost)a.lost++}
 a.settled=a.correct+a.wrong+a.flat;
 a.rate=a.settled?(100*a.correct/a.settled).toFixed(1)+'%':'—';
 a.hit=0;a.miss=0;a.pending=0;
 for(const w of warnings){
  if(w.lead)a.hit++;else if(w.seen)a.miss++;else a.pending++
 }
 return a
}
async function pastBars(read,kind,end,n){
 const step=kind==='hour'?H:F;
 const rows=await read('hist-'+kind+'-'+end);
 return candles(rows,end,step,n,kind)
}
async function fillBars(map,start,stop,step,read){
 let at=stop;
 while(at>start){
  if(map.has(at-step)){at-=step;continue}
  const end=at;
  while(at>start&&!map.has(at-step)&&end-at<300*step)at-=step;
  const n=(end-at)/step;
  if(step===H){
   for(const h of await pastBars(read,'hour',end,n))map.set(h.t,h)
  }else{
   const [swap,idx,mark]=await Promise.all(['swap','idx','mark'].map(k=>pastBars(read,k,end,n)));
   swap.forEach((b,i)=>map.set(b.t,{...b,index:idx[i].c,mark:mark[i].c}))
  }
 }
 return Array.from({length:(stop-start)/step},(_,i)=>{
  const b=map.get(start+i*step);must(b?.t===start+i*step,'收盘数据不连续');return {...b}
 })
}
async function relativeVolume(xs,from,read,cache){
 const days=new Map(),first=Math.floor(xs[from].t/D),last=Math.floor(xs.at(-1).t/D);
 for(let d=first-20;d<last;d++){
  let vol=volumeDay(d)||cache.get(d);
  if(!vol){
   vol=(await pastBars(read,'swap',(d+1)*D,288)).map(x=>x.v);
   cache.set(d,vol)
  }
  days.set(d,vol)
 }
 for(let i=from;i<xs.length;i++){
  const x=xs[i],day=Math.floor(x.t/D),k=(x.t%D)/F;
  let sum=0;
  for(let n=1;n<=20;n++)sum+=days.get(day-n)[k];
  x.rvol=x.v*20/sum;
  must(Number.isFinite(x.rvol)&&x.rvol>0,'同一时段量比不完整')
 }
}
async function replayDay(z,left,read=readOKX,cache=dayCache){
 const today=dayStart(z.cut);
 must(left===dayStart(left)&&left>=today-6*D&&left<=today,'日期超出范围');
 // Triggers are dated by CLOSE. 23:55 matures at 00:25 on the following day.
 const start=left-200*F,stop=Math.min(left+D+5*F,z.cut),from=(left-start)/F-1;
 const top=Math.floor(stop/H)*H;
 for(const [map,rows,oldest] of [[cache.five,z.xs,today-7*D],[cache.hour,z.hs,today-14*D]]){
  for(const t of map.keys())if(t<oldest)map.delete(t);
  for(const b of rows)map.set(b.t,b)
 }
 for(const d of cache.vol.keys())if(d<Math.floor(today/D)-29)cache.vol.delete(d);
 const [xs,hs]=await Promise.all([
  fillBars(cache.five,start,stop,F,read),
  fillBars(cache.hour,left-151*H,top,H,read)
 ]);
 for(const h of hs){
  if(h.t<start)continue;
  const i=(h.t-start)/F,b=xs.slice(i,i+12);
  must(b.length===12&&b[0].o===h.o&&b[11].c===h.c&&Math.max(...b.map(x=>x.h))===h.h&&Math.min(...b.map(x=>x.l))===h.l,'小时收盘不一致')
 }
 // A direction uses 6 previous candidates. A warning also checks 6 previous directions.
 await relativeVolume(xs,from-12,read,cache.vol);
 const {rows,warnings}=inspect({xs,hs,cut:stop},from);
 const within=r=>r.t>=left&&r.t<left+D;
 return {left,stop,rows:rows.filter(within),warnings:warnings.filter(within)}
}

const seenKey='v14.checked.'+KEY,observedHere=new Set();
let selection=null,dayVersion=0,dayResult=null,localOnly=false,canSave=true;
const observationId=r=>[r.t,r.band?'d':'w',r.s,r.price].join('|');
function collectLocal(z){
 const oldest=dayStart(z.cut)-6*D;
 try{
  const prior=JSON.parse(localStorage.getItem(seenKey)||'[]');
  if(Array.isArray(prior))for(const v of prior){
   if(typeof v==='string'&&/^\d{13}\|[dw]\|-?1\|\d+(\.\d+)?$/.test(v))observedHere.add(v)
  }
 }catch{canSave=false}
 for(const v of observedHere){
  const t=Number(v.split('|')[0]);
  if(t<oldest||t>z.cut)observedHere.delete(v)
 }
 if(!document.hidden&&z.at>=z.cut&&z.at<z.cut+TTL){
  for(const r of [z.info.rows[0],z.info.warnings[0]])if(r?.t===z.cut)observedHere.add(observationId(r))
 }
 try{localStorage.setItem(seenKey,JSON.stringify([...observedHere]))}catch{canSave=false}
}
function dailyList(list){
 const open=new Set(Array.from(document.querySelectorAll('#dayRows details[open]'),e=>e.dataset.id));
 $('dayRows').innerHTML=list.map(r=>r.band?record(r):watchRecord(r)).join('');
 document.querySelectorAll('#dayRows details').forEach(e=>e.open=open.has(e.dataset.id))
}
function paintDay(){
 if(!dayResult)return;
 const {left,stop}=dayResult,keep=r=>!localOnly||observedHere.has(observationId(r));
 const rows=dayResult.rows.filter(keep),warnings=dayResult.warnings.filter(keep);
 const a=scores(rows,warnings),list=[...rows,...warnings].sort((a,b)=>b.t-a.t);
 put('dayCorrect',a.correct);put('dayWrong',a.wrong);put('dayWaiting',a.waiting);put('dayRate',a.rate);
 put('dayCount',rows.length?'方向 '+rows.length+' 次，已到期 '+a.settled+' 次'+(a.flat?'，持平 '+a.flat+' 次':''):(localOnly?'本机没有按时记录到方向信号':'当天暂无方向信号'));
 put('dayLost','失效 '+a.lost+' 次');
 const sideLine=s=>{
  const sub=rows.filter(r=>r.s===s),q=scores(sub,[]);
  return '<div class="breakdown"><b class="'+tone(s)+'">'+side(s)+'</b><span>'+sub.length+' 次</span><span>对 '+q.correct+'</span><span>错 '+q.wrong+'</span><span>'+(q.flat?'平 '+q.flat+' · ':'')+'待定 '+q.waiting+'</span></div>'
 };
 $('daySplit').innerHTML=sideLine(1)+sideLine(-1);
 put('dayRadar','启动预警 '+warnings.length+' 次');
 put('dayHit','达标 '+a.hit+' · 未达标 '+a.miss+' · 待定 '+a.pending);
 put('dayMode',localOnly?'仅显示本机打开看板时，在收盘后 90 秒内记录的信号。'+(canSave?'清除浏览器数据会清除这些标记。':'浏览器限制存储，记录可能丢失。'):'含打开页面前的模型复算。');
 put('dayUntil','截至 '+stamp(stop)+' · 北京时间');
 put('dayExpand','逐条核对（'+list.length+'）');dailyList(list);
 $('dayLog').hidden=list.length===0;
 $('dayBody').hidden=false;$('dayFeedback').hidden=true;
 put('dailyLink',left===dayStart(data.cut)&&!localOnly?'今日方向 · '+a.correct+' 对 '+a.wrong+' 错'+(a.waiting?' · 待定 '+a.waiting:''):'每日统计')
}
function dayNotice(msg,retry=false){
 put('dayStatus',msg);$('dayRetry').hidden=!retry;$('dayFeedback').hidden=false;$('dayBody').hidden=true;
 put('dailyLink','每日统计')
}
function pauseDay(waiting){
 ++dayVersion;dayResult=null;
 $('dayDate').disabled=true;
 dayNotice(waiting?'等待核对收盘数据…':'行情未核验，统计暂停。',!waiting)
}
async function refreshDay(z,track=false){
 const id=++dayVersion;
 try{
  if(track)collectLocal(z);
  const today=dayStart(z.cut);
  if(selection!=null&&(selection<today-6*D||selection>today))selection=null;
  const left=selection??today;
  const select=$('dayDate');select.disabled=false;
  if(select.dataset.today!==String(today)){
   select.dataset.today=String(today);
   select.innerHTML=Array.from({length:7},(_,i)=>{
    const t=today-i*D;
    return '<option value="'+t+'">'+(i===0?'今天 · ':i===1?'昨天 · ':'')+bj(t).slice(5,10)+'</option>'
   }).join('')
  }
  select.value=String(left);
  const stop=Math.min(left+D+5*F,z.cut);
  if(dayResult?.left===left&&dayResult.stop===stop){paintDay();return}
  dayResult=null;dayNotice('正在核对 '+bj(left).slice(5,10)+' 的收盘记录…');
  const r=await replayDay(z,left);
  if(id!==dayVersion||!data||data.cut!==z.cut)return;
  dayResult=r;paintDay()
 }catch{
  if(id===dayVersion){dayResult=null;dayNotice('收盘数据未核对完整，暂不计分。',true)}
 }
}
function bindDayControls(){
 $('dayDate').onchange=e=>{
  if(!data)return;
  const target=Number(e.target.value);
  selection=target===dayStart(data.cut)?null:target;
  refreshDay(data)
 };
 $('dayLocal').onchange=e=>{localOnly=e.target.checked;paintDay()};
 $('dayRetry').onclick=()=>data?refreshDay(data):sync(true)
}

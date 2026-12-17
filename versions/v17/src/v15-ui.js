// Pair only confirmed directions, never promote an auxiliary forecast to the headline.
const bookKey='binance.v15.k.1';
const results=new Map();
let kBusy=null,kWorker=null,kFailed=false,kPaused=!!navigator.connection?.saveData,kTimeout,kWarm=false;
try{
 kPaused=JSON.parse(localStorage.getItem(bookKey+'.off')??String(kPaused))===true;
 const saved=JSON.parse(localStorage.getItem(bookKey)||'[]');
 if(Array.isArray(saved))for(const o of saved){
  if(Number.isSafeInteger(o?.cut)&&o.cut>Date.now()-8*D&&o.cut%F===0&&Number.isFinite(o.close)&&o.close>0&&o.final?.length===16&&o.final.every(x=>Number.isFinite(x)&&x>0))results.set(o.cut,o)
 }
}catch{}
function pairOf(r){
 const o=results.get(r?.t);
 if(!o||o.close!==r.price)return null;
 try{return compare(r,o)}catch{return null}
}
function pairDetails(r){
 const pair=pairOf(r);
 return (r.sweep?fact('收盘形态',sweepName(r.sweep)):'')+fact('Kronos 对照',pair?messageTag(pair):'未核验')
}
function pairedStats(){
 if(!dayResult)return;
 const rows=dayResult.rows.filter(r=>!localOnly||observedHere.has(observationId(r)));
 const paired=rows.filter(r=>pairOf(r));
 const group=tag=>{
  const a=paired.filter(r=>pairOf(r).tag===tag),s=scores(a,[]);
  return a.length+' 次'+(s.settled?' · 主方向对 '+s.correct+'/'+s.settled:'')
 };
 put('dayPair','同向 '+group('agree')+'　分歧 '+group('disagree'));
 put('dayPaired','已对照 '+paired.length+' / '+rows.length+' 次 · 持平 '+paired.filter(r=>pairOf(r).tag==='flat').length+' 次');
 $('dayCompute').disabled=kBusy!==null||!data||paired.length===rows.length;
 $('dayCompute').textContent=kBusy?'正在计算…':paired.length===rows.length?'已核对':'复算当日';
 $('dayCompute').hidden=!rows.length;
}
function kView(){
 const r=data?.info.active,k=pairOf(r);
 put('paired',k?(k.s?side(k.s)+' · ':'')+groupName[k.tag]:!r?'等待主信号':kPaused?'已暂停':kFailed?'未核验':kBusy?'计算中':'等待计算');
 $('paired').className=k?.tag==='agree'?'up':k?.tag==='disagree'?'watch':'muted';
 put('kNote',k?(k.split?'两组采样方向不同':'两组采样一致')+' · '+(k.tag==='disagree'?'分歧不反手':'仅作对照'):
   kFailed?'模型未能加载或核验，主信号独立显示。':kPaused?'已暂停辅助计算，主信号照常更新。':
   kBusy?(kWarm?'正在核对 16 条预测路径…':'首次加载约 115 MB，校验后在手机上计算。'):
   kWarm?'等待新的多空信号。':'主信号触发时自动对照，首次加载约 115 MB。');
 put('toggleK',kFailed?'重试':kPaused?'开启对照':'暂停对照');
 put('sweep',r?.sweep?'形态 · '+sweepName(r.sweep):'');$('sweep').hidden=!r?.sweep;
 pairedStats()
}
let batch=[];
function stopK(failed){
 clearTimeout(kTimeout);
 kWorker?.terminate();kWorker=null;kBusy=null;kWarm=false;kFailed=failed;batch=[];kView()
}
function beginK(r,rows){
 if(kPaused||kFailed||kBusy||!r||!rows||pairOf(r))return;
 const end=rows.findIndex(b=>b.t+F===r.t);
 if(end<143)return;
 const bars=rows.slice(end-143,end+1).map(b=>[b.t,b.o,b.h,b.l,b.c,b.v,b.q]);
 kBusy=r;kView();
 try{
  if(!kWorker){
   kWorker=new Worker('/v15/kronos.js');
   kWorker.onerror=()=>stopK(true);
   kWorker.onmessage=({data:o})=>{
    if(!kBusy||kBusy.t!==o.id)return;
    try{
     if(o.error)throw Error();
     compare(kBusy,o.result);
     results.set(kBusy.t,o.result);
    }catch{stopK(true);return}
    clearTimeout(kTimeout);kBusy=null;kWarm=true;
    for(const t of results.keys())if(t<now()-8*D)results.delete(t);
    try{localStorage.setItem(bookKey,JSON.stringify([...results.values()]))}catch{}
    if(data){
     const r=data.info.active;
     if(r&&!pairOf(r))beginK(r,data.xs);
     else if(dayResult&&batch.length)nextInBatch();
     if(dayResult)paintDay();
     document.querySelectorAll('[data-pair]').forEach(n=>{
      const r=[...data.info.rows,...(dayResult?.rows||[])].find(v=>v.t===+n.dataset.pair);
      if(r)n.innerHTML=pairDetails(r)
     })
    }
    kView()
   }
  }
  kTimeout=setTimeout(()=>stopK(true),kWarm?25000:300000);
  kWorker.postMessage({id:r.t,bars})
 }catch{stopK(true)}
}
function nextInBatch(){
 if(!dayResult||batch[0]?.day!==dayResult.left){batch=[];return}
 while(batch.length){
  const r=batch.shift().row;
  if(!pairOf(r)){beginK(r,dayResult.xs);return}
 }
}
function bindK(){
 $('toggleK').onclick=()=>{
  if(kFailed||kPaused){kPaused=false;kFailed=false;beginK(data?.info.active,data?.xs)}
  else {kPaused=true;stopK(false)}
  try{localStorage.setItem(bookKey+'.off',String(kPaused))}catch{}
  kView()
 };
 $('dayCompute').onclick=()=>{
  if(!dayResult||!data||kBusy)return;
  kPaused=false;kFailed=false;
  batch=dayResult.rows.filter(r=>!pairOf(r)&&(!localOnly||observedHere.has(observationId(r)))).map(row=>({day:dayResult.left,row}));
  nextInBatch();kView()
 };
 kView()
}

// Quote and candle lanes have separate health and expiry.
let epoch=0,skew=0,clockAt=0,quote=null,series=null,retained=0,priceTimer,barsTimer,timeTimer,period=4,data=null,nextCut=0;
const now=()=>Date.now()+skew;
let feedReason='',quoteReason='',lastBar=0;
const running=id=>id===epoch&&!document.hidden;
const quoteValid=()=>quote&&now()-quote.at<12000&&quote.at<=now()+1500&&quote.at>=Math.floor(now()/F)*F;
function quoteOnly(){
 const valid=quoteValid();
 put('quote',valid?money(quote.price):'—');put('last',valid?'成交于 '+bj(quote.at)+' · 北京时间':quoteReason||'等待币安最新成交');
 put('delta','—');$('delta').className='delta muted';$('plot').replaceChildren();put('rangeLabel','等待收盘序列');
 $('chart').hidden=true;$('rangeControls').hidden=true
}
function pauseSignal(reason){
 const paused=!!reason;
 if(data||nextCut||$('direction').textContent!==(paused?'暂停':'核对中')){
  data=null;nextCut=0;pauseDay(!paused);
  $('signal').dataset.tone='idle';put('badge',paused?'未核验':'等待数据');put('direction',paused?'暂停':'核对中');
  $('plan').replaceChildren();put('review','5 分钟收盘确认');put('countdown','—');put('total','—');
  for(const id of ['metricTrend','metricOfi','metricVol'])put(id,'—');
  put('records','等待有效行情');put('details','等待有效行情');kView()
 }
 put('reason',reason||'正在核对币安最新收盘');
 put('connection',quoteValid()?'报价已连接':paused?'已暂停':'连接中');
 $('connection').className=paused?'watch':'muted';
 $('warning').hidden=!paused;
 if(paused)put('warning',/451/.test(reason)?'币安合约接口在当前网络受限，V15 暂停。':
  /429|418/.test(reason)?'币安限制了请求频率，稍后自动重试。':reason+'。稍后自动重试，也可点击右上角刷新。');
}
function reconcile(){
 try{applyIntra()}finally{trendUI.render();pullUI.sync()}
}
function applyIntra(){
 const cut=Math.floor(now()/F)*F;
 if(!clockAt||!quoteValid()||series?.cut!==cut){
  quoteOnly();pauseSignal(quoteReason||feedReason);return
 }
 const z={...series,q:quote,at:now()};
 try{
  validateSnap(z);
  if(data?.cut===z.cut&&data.xs===z.xs){data.q=quote;price();return}
  const info=inspect(z);
  bookChanges(z,samples);data={...z,info};show();
  $('chart').hidden=false;$('rangeControls').hidden=false;
  $('warning').hidden=true;put('connection','币安已连接');$('connection').className='up';
  refreshDay(data,true);kView();beginK(info.active,z.xs)
 }catch(e){
  series=null;quoteOnly();pauseSignal(e.message);clearTimeout(barsTimer);
  barsTimer=setTimeout(()=>updateBars(epoch),12000)
 }
}
function delayFor(msg,ms){return /451|403/.test(msg)?180000:/418|429/.test(msg)?95000:ms}
function readable(e){
 return /币安|最新|盘口|永续|时间|收盘|合约|成交|指数|标记|行情|成交量|未取得|周期/.test(e.message)?e.message:'币安数据暂未通过核验'
}
async function updatePrice(id){
 if(!running(id))return;
 let delay=3200;
 try{
  const raw=await readBinance('trade');if(!running(id))return;
  const q=tick(raw,now(),retained);retained=q.at;quote=q;quoteReason=''
 }catch(e){
  if(!running(id))return;
  quoteReason=readable(e);delay=delayFor(quoteReason,4800)
 }
 reconcile();
 priceTimer=setTimeout(()=>updatePrice(id),delay)
}
async function updateBars(id){
 if(!running(id))return;
 const cut=Math.floor(now()/F)*F;
 let delay=12000;
 try{
  must(cut>=lastBar,'收盘时间倒退');
  const [z,depth]=await Promise.all([feedBars(cut),readBinance('depth').catch(()=>null)]);
  if(!running(id))return;
  must(now()<cut+F,'检查跨越收盘');
  series={...z,book:depth?book10(depth,now(),z.xs.at(-1).c):null};
  lastBar=cut;feedReason='';delay=Math.max(500,cut+F+1300-now())
 }catch(e){
  if(!running(id))return;
  feedReason=readable(e);delay=delayFor(feedReason,now()%F<15000?2700:18000)
 }
 clearTimeout(barsTimer);barsTimer=setTimeout(()=>updateBars(id),delay);
 reconcile()
}
async function sync(force=true){
 ++epoch;const id=epoch;trendUI.clear();
 clearTimeout(timeTimer);clearTimeout(barsTimer);clearTimeout(priceTimer);
 clockAt=0;quote=null;series=null;feedReason='';quoteReason='';reconcile();
 if(document.hidden)return;
 $('refresh').disabled=true;
 try{
  const offset=await calibrate();if(!running(id))return;
  clockAt=Date.now();skew=offset;
  updatePrice(id);updateBars(id);trendUI.refresh(id);
  timeTimer=setTimeout(()=>sync(),15*M)
 }catch(e){
  if(!running(id))return;
  quoteReason=readable(e);reconcile();
  timeTimer=setTimeout(()=>sync(),delayFor(quoteReason,16000))
 }finally{if(id===epoch)$('refresh').disabled=false}
}
function initBinance(){
 trendUI.bind();bindDayControls();bindK();$('refresh').onclick=()=>sync();
 document.querySelectorAll('[data-h]').forEach(el=>el.onclick=()=>{
  period=Number(el.dataset.h);document.querySelectorAll('[data-h]').forEach(b=>b.classList.toggle('on',b===el));if(data)price()
 });
 document.querySelectorAll('[data-tab]').forEach(el=>el.onclick=()=>{
  document.querySelectorAll('[data-tab]').forEach(b=>{b.classList.toggle('selected',b===el);$(b.dataset.tab).hidden=b!==el})
 });
 document.addEventListener('visibilitychange',sync);window.addEventListener('online',sync);
 window.addEventListener('pageshow',e=>{if(e.persisted)sync()});
 setInterval(()=>{
  if(document.hidden)return;
  if((data||quote)&&!quoteValid()){
   if(quote&&now()-quote.at>=12000)quoteReason='最新成交已过期';
   quote=null;reconcile()
  }
  updateTimer();trendUI.render()
 },500);
 sync()
}
initBinance();

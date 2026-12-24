// Browser records use their own IndexedDB, clock and denominators. No background issuance.
const $ = id => document.getElementById(id);
const LOCAL_ID = 'v23.okx.visible.' + STUDY.lock.slice(0,16);
const LOCAL_CLOCK = MODELS.d3 ? 'D1-D2-D3-visible-v1' : 'D1-D2-visible-v1';
const MODEL_KEYS = MODELS.d3 ? ['d1','d2','d3'] : ['d1','d2'];
const calls = new Map(), answers = new Map(), retryAfter = new Map();
let db = null, preparing = null, enabled = false, epoch = 0;
let acquiring = false, settling = false, quote = null, nextFetch = 0, nextExpiry = 0;
let message = '仅前台可见时记录。开始后访问 OKX 公开行情。';
const barAt = t => Math.floor(t / INTERVAL) * INTERVAL;
const answerKey = (bar,h) => bar+'-'+h;
const newFrame = () => new Promise(resolve => requestAnimationFrame(resolve));

function openingVisible() {
  const box = $('directions').getBoundingClientRect();
  return !document.hidden && !$('livePanel').hidden && box.width > 0 && box.height > 0 &&
    box.top >= 0 && box.bottom <= window.innerHeight && box.left >= 0 && box.right <= window.innerWidth;
}
function validLocal(r) {
  check(r.version===LOCAL_CLOCK && r.lock===STUDY.lock && r.symbol===SYMBOL && r.venue==='okx',
        '本机版本不一致');
  integer(r.bar); integer(r.issued); integer(r.painted);
  const q=r.quote;
  check(r.bar%INTERVAL===0 && r.bar <= q.t && q.t<=q.received && q.received<=r.issued &&
        r.issued-q.t<=5000 && r.issued<=r.painted && r.painted<r.bar+WINDOW_MS &&
        q.price===r.price && r.bars.at(-1).t===r.bar,'本机时间或报价不符');
  integer(q.t); integer(q.trade_id); positive(q.price);
  check(Object.keys(r.source.received).length===3 &&
        ['swap','index','mark'].every(k=>r.source.received[k]>=r.bar && r.source.received[k]<=q.received));
  const replay=predictBoth(MODELS,r.bars);
  for(const k of MODEL_KEYS) {
    check(r[k].directions.length===3 && replay[k].directions.every((x,j)=>r[k].directions[j]===x),
          '本机方向核对失败');
    const a=replay[k].scores.flat(), b=r[k].scores.flat();
    check(a.length===b.length && a.every((x,i)=>Number.isFinite(b[i])&&Math.abs(x-b[i])<1e-9),
          '本机模型分数不符');
  }
  return r;
}
function validAnswer(item,r) {
  const {h,trade:q}=item;
  check(r && item.issued===r.issued && item.bar===r.bar && item.price===r.price &&
        HORIZONS.includes(h) && item.key===answerKey(r.bar,h),'本机记录关联不符');
  const before={t:integer(q.previous_t),trade_id:integer(q.previous_trade_id),price:positive(q.previous_price)};
  integer(q.trade_id); integer(q.t); positive(q.price); integer(q.received); integer(q.cross_received);
  validPair(before,q,r.issued+h*60000,q.received);
  check(q.previous_trade_id>=r.quote.trade_id && q.received<=q.cross_received,'到期证明时钟异常');
  return item;
}
function operation(store,mode,fn) {
  return new Promise((resolve,reject)=>{
    const tx=db.transaction(store,mode);
    const req=fn(tx.objectStore(store));
    tx.oncomplete=()=>resolve(req.result);
    tx.onabort=()=>reject(tx.error||Error('本机保存失败'));
  });
}
const readOne=(store,k)=>operation(store,'readonly',s=>s.get(k));
const readAll=store=>operation(store,'readonly',s=>s.getAll());
const append=(store,value)=>operation(store,'readwrite',s=>s.add(value));
async function loadLocal() {
  check(window.indexedDB && navigator.locks,'当前浏览器无法独占保存，请用新版浏览器打开');
  db=await new Promise((resolve,reject)=>{
    const req=indexedDB.open(LOCAL_ID,1);
    req.onupgradeneeded=()=>{
      req.result.createObjectStore('calls',{keyPath:'bar'});
      req.result.createObjectStore('answers',{keyPath:'key'});
    };
    req.onerror=()=>reject(req.error);
    req.onsuccess=()=>resolve(req.result);
  });
  const saved=await readAll('calls');
  for(const r of saved) calls.set(r.bar,validLocal(r));
  for(const a of await readAll('answers')) answers.set(a.key,validAnswer(a,calls.get(a.bar)));
}
async function prepareLocal() {
  if(!preparing) preparing=loadLocal();
  try {
    await preparing;
    $('toggle').disabled=false;
    if(personal) render();
  } catch (err) {
    db=null;
    displayError('无法读取本机账本。'+err.message+'，已暂停记录。');
  }
}
function validSession(token) {
  return enabled && personal && !document.hidden && token===epoch;
}
function fresh(q,t,bar) {
  return q && q.t>=bar && q.t<=q.received && q.received<=t && t-q.t<=5000;
}
function showCurrent(r,note) {
  const id=r ? r.bar+'-'+r.issued : '-';
  const el=$('liveRows');
  if(el.dataset.current!==id) {
    el.dataset.current=id;
    el.innerHTML=HORIZONS.map((h,j)=>'<div class="liveItem"><span>'+h+' 分钟</span>'+
      MODEL_KEYS.map(k=>'<span>'+(r?direction(r[k].directions[j]):'—')+'</span>').join('')+'</div>').join('');
  }
  $('liveNote').textContent=note;
}
function updateLive() {
  if(!personal) return;
  const t=Date.now(),bar=barAt(t),current=calls.get(bar);
  const usable=enabled && !document.hidden && fresh(quote,t,bar);
  $('livePrice').textContent=usable?price(quote.price):'—';
  $('liveTime').textContent=usable?'最新成交 '+stamp(quote.t)+' · 收到 '+clock(quote.received):
    (enabled?'等待本期有效报价':'尚未连接 · 本机无活动判断');
  if(!usable || !current) {
    const note=!enabled?'开始观察后，等下一次收盘':!usable?'报价未核准，当前方向已撤下':
      t>=bar+WINDOW_MS?'已过本期窗口，等待 '+clock(bar+INTERVAL,false):'请让判断区完整显示';
    showCurrent(null,note);
  } else {
    showCurrent(current,'本期首显 '+clock(current.issued)+' · 起点 '+price(current.price));
  }
  $('liveMessage').textContent=message;
  $('toggle').textContent=enabled?'暂停观察':'开始观察';
}
async function issueVisible(bar,token) {
  await navigator.locks.request(LOCAL_ID+'.issue',{ifAvailable:true},async lock=>{
    if(!lock || !validSession(token)) return;
    const existing=await readOne('calls',bar);
    if(existing) {
      calls.set(bar,validLocal(existing));
      if(personal) render();
      return;
    }
    if(!openingVisible() || !validSession(token)) return;
    const data=await currentSnapshot(bar);
    const decision=predictBoth(MODELS,data.bars);
    const q=await latestTrade();
    await newFrame();
    const issued=Date.now();
    if(!validSession(token)||!openingVisible()||!fresh(q,issued,bar)||issued>=bar+WINDOW_MS) return;
    const r={version:LOCAL_CLOCK,lock:STUDY.lock,venue:'okx',symbol:SYMBOL,bar,issued,
             quote:q,price:q.price,...data,...decision};
    quote=q;
    showCurrent(r,'本期首显 '+clock(issued)+' · 起点 '+price(r.price));
    await newFrame();
    r.painted=Date.now();
    if(!validSession(token)||!openingVisible()||r.painted>=bar+WINDOW_MS || r.painted-issued>1000) {
      showCurrent(null,'未完成可见性核对，本次未记录');
      return;
    }
    validLocal(r);
    try {
      await append('calls',r);
    } catch (err) {
      const saved=await readOne('calls',bar);
      if(!saved) throw Error('本机存储失败，未记录本次方向');
      calls.set(bar,validLocal(saved));
      return;
    }
    calls.set(bar,r);
    message='本期已记录。每次收盘只保留第一组，按首次可见时刻到期。';
    if(personal) render();
  });
}
async function refreshQuote(token) {
  acquiring=true;
  try {
    const t=Date.now(),bar=barAt(t);
    if(!calls.has(bar) && t>=bar+3000 && t<bar+WINDOW_MS && openingVisible()) {
      await issueVisible(bar,token);
    }
    if(validSession(token) && (!quote || Date.now()-quote.received>=1800)) {
      const q=await latestTrade();
      if(validSession(token)) {
        check(fresh(q,Date.now(),barAt(Date.now())),'等待新一期首笔成交');
        quote=q;
        message=calls.has(bar)?'本期已记录，报价变化不会重写首显。':
          '五分钟收盘后 90 秒内，仅在上方判断区完整可见时记录。';
      }
    }
  } catch(err) {
    if(validSession(token)) {
      quote=null;
      message='暂不可用，稍后重试。'+err.message;
    }
  } finally {
    acquiring=false;
    if(validSession(token)) {
      nextFetch=Date.now()+2200;
      updateLive();
    }
  }
}
async function checkLocalExpiry(token) {
  settling=true;
  try {
    const ready=[];
    for(const r of calls.values()) for(const h of HORIZONS) {
      const due=r.issued+h*60000,key=answerKey(r.bar,h);
      if(!answers.has(key) && Date.now()>=Math.max(due+17000,retryAfter.get(key)||0))
        ready.push({r,h,due,key});
    }
    if(!ready.length) return;
    const {r,h,due,key}=ready.sort((a,b)=>a.due-b.due)[0];
    retryAfter.set(key,Date.now()+60000);
    await navigator.locks.request(LOCAL_ID+'.settle',{ifAvailable:true},async lock=>{
      if(!lock || !validSession(token)) return;
      let item=await readOne('answers',key);
      if(!item) {
        const trade=await verifyDue(due);
        if(!validSession(token)) return;
        item=validAnswer({key,bar:r.bar,issued:r.issued,price:r.price,h,trade},r);
        await append('answers',item);
      }
      answers.set(key,validAnswer(item,r));
      retryAfter.delete(key);
      if(!retryAfter.size) $('settleWarning').textContent='';
      if(personal) render();
    });
  } catch(err) {
    if(validSession(token)) $('settleWarning').textContent='暂缺到期逐笔证明，稍后复查。'+err.message;
  } finally {
    settling=false;
    nextExpiry=Date.now()+1000;
  }
}
function stopObserving() {
  epoch++;
  enabled=false;
  quote=null;
  message='开始后仅在前台采样，也可补核此前的到期记录。';
  updateLive();
}
function toggleObserving() {
  if(enabled) return stopObserving();
  if(!db) return;
  enabled=true;
  epoch++;
  message='正在核对本所时间与成交。';
  nextFetch=0;
  nextExpiry=0;
  tick();
}
let lastState='';
function tick() {
  if(!personal) return;
  if(!acquiring || !enabled || !fresh(quote,Date.now(),barAt(Date.now()))) updateLive();
  const expiryState=Array.from(calls.values()).map(r=>Date.now()>r.issued+horizon*60000+EXPIRY_GRACE?'1':'0').join('');
  if(expiryState!==lastState) {
    lastState=expiryState;
    render();
  }
  if(!validSession(epoch)) return;
  if(!acquiring && Date.now()>=nextFetch) refreshQuote(epoch);
  if(!settling && Date.now()>=nextExpiry) checkLocalExpiry(epoch);
}
document.addEventListener('visibilitychange',()=>{
  epoch++;
  quote=null;
  nextFetch=0;
  if(personal) {
    message=document.hidden?'页面已隐藏，暂停签发。':'回到前台，等待当前报价。';
    tick();
  }
});
window.addEventListener('pagehide',stopObserving);
window.addEventListener('offline',()=>{
  quote=null;
  epoch++;
  message='网络断开，已撤下当前方向。';
  updateLive();
});
function personalData() {
  return {source:LOCAL_CLOCK,symbol:SYMBOL,lock:STUDY.lock,exported:Date.now(),
          calls:Array.from(calls.values()),answers:Array.from(answers.values())};
}
function localRows(h) {
  const j=HORIZONS.indexOf(h);
  const records=Array.from(calls.values()).sort((a,b)=>a.issued-b.issued);
  let nextAllowed=0;
  return records.map((r,i)=>{
    const q=answers.get(answerKey(r.bar,h))?.trade, due=r.issued+h*60000;
    const rec={slot:i+1,bar:r.bar,horizon:h,issued:r.issued,price:r.price,due,
               quote_age_ms:r.issued-r.quote.t,start_t:r.quote.t,start_id:r.quote.trade_id,
               d1:r.d1.directions[j],d2:r.d2.directions[j],spaced:Number(r.issued>=nextAllowed)};
    if(MODELS.d3) rec.d3=r.d3.directions[j];
    if(rec.spaced) nextAllowed=due+EXPIRY_GRACE;
    if(!q) return {...rec,state:Date.now()>due+EXPIRY_GRACE?'missing':'pending'};
    const actual=Math.sign(q.price-r.price);
    if(MODELS.d3) rec.hit_d3=Number(rec.d3*actual>0);
    return {...rec,state:'verified',actual,hit_d1:Number(rec.d1*actual>0),hit_d2:Number(rec.d2*actual>0),
            end_price:q.price,end_id:q.trade_id,end_t:q.t,end_delay_ms:q.t-due,
            previous_id:q.previous_trade_id,previous_t:q.previous_t,previous_price:q.previous_price};
  });
}

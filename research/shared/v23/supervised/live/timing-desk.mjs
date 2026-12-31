import {reviewTiming} from './timing.mjs?v=timing1';
import {createTimingQueue} from './timing-queue.mjs?v=timing1';
import {createTimingStore} from './timing-store.mjs?v=timing1';

const horizons=[30,45,60];
const beijing=new Intl.DateTimeFormat('en-GB',{timeZone:'Asia/Shanghai',hourCycle:'h23',
  hour:'2-digit',minute:'2-digit',second:'2-digit'}).format;
const names=['首显','晚 2 分','晚 5 分'];
const bps=x=>x===null?'—':(x>0?'+':'')+x.toFixed(1);
const format=(n,m)=>m?(100*n/m).toFixed(1)+'%':'—';
const skipError='附加观测暂不可用，原方向与到期核验继续。';
export function createTimingDesk({byId,settlement,clock,active,find,factory,broadcast}) {
  let dirty=true, current=null, source=null, which='all', h=30, venue='okx', lastTime=0;
  const panel=byId('timing-panel');
  const changed=()=>{dirty=true;};
  const store=createTimingStore({factory,broadcast,onChange:changed});
  const queue=createTimingQueue({store,settlement,clock,active,find});
  function write(id,value) {
    const node=byId(id);
    if(node.textContent!==String(value)) node.textContent=String(value);
  }
  function display() {
    const row=current?.[which].find(x=>x.minutes===h);
    const n=row?.matched??0;
    write('timing-count',h+' 分钟 · 同批 '+n+' 组');
    const status=store.status();
    const flag=!current ? (source?'正在校准交易所时间，暂未计算。':'无法读取本机首显记录。') :
      status.invalid ? '有 '+status.invalid+' 条附加记录校验失败，已排除。' :
      status.state==='opening'?'正在读取本机记录。':
      status.state==='memory'?'附加记录仅保存在本页，关闭前请导出。':'';
    write('timing-storage',flag);
    byId('timing-storage').hidden=!flag;
    for(let i=0;i<3;i++) {
      const c=row?.clocks[i], key='timing-'+i+'-';
      write(key+'hits',n?c.matchedCorrect+'/'+n:'—');
      write(key+'rate',format(c?.matchedCorrect,n));
      for(const k of ['verified','pending','missing']) write(key+k,c?.[k]??0);
    }
    write('timing-scope',(venue==='okx'?'OKX':'币安')+' · '+
      (which==='all'?'全部':'不重叠')+' · 给出方向 '+(row?.issued??0)+' 次');
    write('timing-due',row?.nextComplete ? '下一组最后一档到期于北京时间 '+beijing(row.nextComplete)+'，须取得同所相邻成交。' :
      row?.issued && !n ? '目前没有三档齐全的记录，缺测项目单列。':'');
    byId('timing-due').hidden=!row?.nextComplete && !(row?.issued && !n);
    write('timing-compare',n ? '同批固定方向判对次数，按固定涨 / 固定跌排列。'+
      row.clocks.map((c,i)=>names[i]+' '+c.matchedUp+'/'+c.matchedDown).join('，')+'。' :
      row?.issued?'三档都取得相邻成交证明后，才比较同批准确率。':'只统计本版开始后实际首显的方向。');
    write('timing-path',row?.paths?'完整路径 '+row.paths+' 组 · 平均有利 '+bps(row.bestBp)+
      ' bp，平均逆向 '+bps(-row.worstBp)+' bp。':'尚无完整的五分钟采样路径。');
    write('timing-fixed',row?.fixedCount?'第 15 分钟固定退出 '+row.fixedCount+' 组 · 扣 14 / 30 bp 后均值 '+
      bps(row.net14Bp)+' / '+bps(row.net30Bp)+' bp。':'第 15 分钟的退出样本尚未核验。');
    write('timing-note',which==='all'?'各组时间可能重叠。':'按时间先选，下一组起价须距上一组最晚到期至少 15 秒，观望也占位。');
  }
  let awaitingClock=true;
  function redraw(now) {
    if(!source || !Number.isSafeInteger(now)) {
      if(current || dirty) {
        current=null;
        display();
      }
      dirty=false;
      awaitingClock=true;
      return;
    }
    if(awaitingClock) {
      queue.bind(venue,source.issues,now);
      awaitingClock=false;
      dirty=true;
    }
    // Keeping the panel collapsed must not re-score a whole local history
    // during a quote refresh or the visible-frame receipt. Capture continues.
    if(!panel.open) {
      if(dirty || current) {
        const status=store.status();
        const note=status.state==='memory'?'仅本页保存':status.invalid?'个别记录已排除':'首显、晚 2 分、晚 5 分';
        write('timing-count',note);
        current=null;
        dirty=false;
      }
      return;
    }
    if(!dirty && current && now>=lastTime && now<current.expires) return;
    dirty=false;
    current=reviewTiming(source.issues,venue,source.answer,store.get,now);
    lastTime=now;
    display();
  }
  function fault() {
    dirty=true;
    current=null;
    display();
    write('timing-storage',skipError);
    byId('timing-storage').hidden=false;
  }
  function bind(selected,feed,mode,now) {
    try {
      if(venue!==selected || feed!==source) {
        source=feed;
        venue=selected;
        dirty=true;
        awaitingClock=true;
        if(!source || !Number.isSafeInteger(now)) queue.suspend();
      }
      if(which!==mode) {which=mode;dirty=true;}
      redraw(now);
    } catch { fault(); }
  }
  function receive(selected,ticks,now) {
    try { queue.consume(selected,ticks,now); } catch { fault(); }
  }
  function pulse(selected,now,allowed) {
    try {
      if(venue!==selected) return;
      redraw(now);
      if(source && Number.isSafeInteger(now)) void queue.pulse(selected,allowed).catch(fault);
    } catch { fault(); }
  }
  function exportTiming(selected,issues,answer,now) {
    try {
      const {expires,...summary}=reviewTiming(issues,selected,answer,store.get,now,true);
      return {...summary,asOf:now,storage:store.status(),delays:[0,2,5],pathMinutes:5,
        fixedExitMinutes:15,roundTripBp:[14,30],fundingIncluded:false};
    } catch { return {version:1,error:skipError}; }
  }
  panel.ontoggle=()=>{
    dirty=true;
    try { redraw(clock(venue)); } catch { fault(); }
  };
  for(const minutes of horizons) {
    byId('timing-'+minutes).onclick=()=>{
      h=minutes;
      for(const k of horizons) byId('timing-'+k).setAttribute('aria-pressed',k===minutes);
      display();
    };
  }
  return {bind,receive,pulse,exportTiming};
}

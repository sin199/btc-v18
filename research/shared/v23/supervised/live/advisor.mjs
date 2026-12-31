// C1 tags are contemporaneous G2 annotations, never retrofitted to old predictions.
import {strength,classify,candidate} from "./confidence.mjs";
import {horizons,step,issueWindow,grace,fresh} from "./ledger.mjs?v=g2";
const assert=(ok,message)=>{if(!ok) throw Error(message);};
export const grades={quiet:"观望",split:"分歧",weak:"偏弱",aligned:"同向",select:"精选"};
export const ranks=["低于 50","50–80","80–90","90–98","前 2%"];
export const labels={
  strength:"30 分钟强度未达到入场要求的前 2%。",
  alignment:"30 与 45 分钟的 C1 方向未确认一致。",
  range:"近一小时波幅不足。",
  spacing:"过去 55 分钟已有候选，等待冷却。",
  quota:"本交易日三个观察名额已用完。",
  guard:"30 分钟未获 G2 同向确认。",
  admitted:"方向和强度达标，仍须等下一根开盘核验。"
};
const sideName=s=>s>0?"偏多":s<0?"偏空":"观望";
const rate=x=>x?.n?(x.hits*100/x.n).toFixed(1)+"%":"—";
const count=x=>x?.n?x.hits.toLocaleString("en-US")+" / "+x.n.toLocaleString("en-US"):"—";
const fmtN=x=>x.toLocaleString("en-US");
const pct=x=>(100*x).toFixed(1)+"%";
const cost=v=>v==null?"—":(v>=0?"+":"")+v.toFixed(2)+" bp";

// Optional, descriptive history, independent of the forecast, ledger and position logic.
export async function loadBands(read=fetch) {
  const response=await read(new URL("./bands.json",import.meta.url),{cache:"no-store"});
  assert(response.ok,"分档资料暂缺。");
  const bytes=await response.arrayBuffer();
  const digest=await crypto.subtle.digest("SHA-256",bytes);
  const hash=Array.from(new Uint8Array(digest),x=>x.toString(16).padStart(2,"0")).join("");
  assert(hash==="d2b3ec84923a218c3df7ce4bcd45f5f1b6b0e16e9ab1db1e902f2e1b2aa4f3b6","分档资料校验失败。");
  const data=JSON.parse(new TextDecoder().decode(bytes));
  // Expose only documented historical counts for the appropriate market.
  return (venue,h,g,level)=>{
    const table=venue==="okx"?data["okx-year"]:venue==="bn"?data["bn-hold90"]:null;
    if(!table||!horizons.includes(h)||!Number.isInteger(level)||level<0||level>4||
        (g!=="split"&&g!==["weak","weak","aligned","select","select"][level])) return null;
    const row=table.scores[h].counts[g==="split"?"split":String(level)];
    const label=g==="split"?"方向分歧":level===4?"同向，前 2%":"同向，"+ranks[level]+" 分位";
    return {label,n:row.n,hits:row.hits,ci:row.ci?.slice()};
  };
}

// Published history only. Neither this reference nor the local reminder label is a model input.
export async function loadOverlap(read=fetch) {
  const response=await read(new URL("./overlap.json",import.meta.url),{cache:"no-store"});
  assert(response.ok,"缺少历史费用参照。");
  const bytes=await response.arrayBuffer();
  const digest=await crypto.subtle.digest("SHA-256",bytes);
  const hash=Array.from(new Uint8Array(digest),x=>x.toString(16).padStart(2,"0")).join("");
  assert(hash==="b8abe733ac00e4896786076cd26bb686a7dc6f6b4ec6602e3b359d36b4afc37b","历史费用参照校验失败。");
  const data=JSON.parse(new TextDecoder().decode(bytes));
  return (venue,g,level)=>{
    const m=venue==="okx"?data["okx-year"]:venue==="bn"?data["bn-hold90"]:null;
    if(!m||!Number.isInteger(level)||level<0||level>4||
      (g!=="split"&&g!==["weak","weak","aligned","select","select"][level])) return null;
    const band=m.bands[g==="split"?"split":String(level)];
    return {band:{...band},first:{...m.groups.first.both.immediate},overlap:{...m.groups.overlap.both.immediate}};
  };
}

export function clusterTag(book,group) {
  if(!group?.id||group.guard?.c1?.groups?.[0]!=="select") return null;
  let missing=false;
  try {
    for(let i=1;i<=5;i++){
      const t=group.bar-i*step;
      const prev=book?.find(group.venue,t);
      const g=prev?.guard?.c1?.groups?.[0];
      if(!prev||prev.venue!==group.venue||prev.bar!==t||!Object.hasOwn(grades,g)){
        missing=true;
        continue;
      }
      if(g==="select") return {key:"overlap",minutes:5*i,same:prev.calls[0].shown===group.calls[0].shown};
    }
  } catch { missing=true; }
  return {key:missing?"unknown":"first"};
}

// Reference only. Two notional fees, without funding or further market impact.
export function breakEven(s,opening,fee=7){
  assert((s===1||s===-1)&&Number.isFinite(opening)&&opening>0&&
    Number.isFinite(fee)&&fee>=0&&fee<10000,"缺少有效方向、开盘或费用。");
  return opening*(10000+s*fee)/(10000-s*fee);
}

export function atPaint(m,read,guard) {
  if(!m||!read) return null;
  const c=strength(read.venue,read.bars,read.asOf,m);
  return {...c,groups:classify(c,guard)};
}

export function assess(m,read,issue,now,trade) {
  assert(m&&issue?.id&&issue.guard?.c1&&issue.bar===read?.bars?.at(-1)?.t&&
    read.venue===issue.venue&&issue.guard.context?.close===read.bars.at(-1).close,
    "方向与条件行情需要同一根收盘。");
  assert(now>=issue.firstVisibleAt&&now<issue.bar+issueWindow&&
    fresh(trade,issue.venue,now,issue.bar)&&trade.trade_id>=issue.quote.trade_id,
    "本次未取得限时内的新成交。");
  const item=candidate(issue.venue,read.bars,read.asOf,m,issue.guard);
  const c=issue.guard.c1;
  assert(item.groups.every((x,j)=>x===c.groups[j])&&item.levels.every((x,j)=>x===c.levels[j])&&
         item.scores.every((x,j)=>Math.abs(x-c.scores[j])<1e-12),"两个行情窗口不一致，暂停模拟。");
  return {...item,observed_ms:now,valid_before:issue.bar+step,
          initial:issue.quote,issue:issue.id,limitBp:issue.guard.limitBp};
}

export function storageTagOK(item,issue) {
  const s=item?.signal,p=s?.plan;
  if(!issue||!p||!s?.initial||!issue.guard?.c1) return false;
  const t=issue.bar,side=issue.calls[0].shown,tag=issue.guard.c1;
  const equal=(a,b)=>Array.isArray(a)&&a.length===b.length&&b.every((v,i)=>a[i]===v);
  if(!Number.isSafeInteger(item.seenAt)||!Number.isSafeInteger(s.observed_ms)||
    s.observed_ms<issue.firstVisibleAt||s.observed_ms>item.seenAt||
    !equal(s.groups,tag.groups)||!equal(s.levels,tag.levels)||
    !equal(s.scores,tag.scores)||s.reason!=="admitted"||s.valid_before!==t+step||
    tag.levels[0]!==4||tag.scores[0]*tag.scores[1]<=0||
    !Number.isInteger(s.used)||s.used<1||s.used>3||
    ![p.reference,p.lower,p.upper,p.stop].every(Number.isFinite)||
    p.cancel_on_wait_touch!==true||p.lower_open!==(side>0&&Math.abs(p.lower-p.stop)<=1e-8)||
    p.upper_open!==(side<0&&Math.abs(p.upper-p.stop)<=1e-8)||
    !["venue","t","receivedAt"].every(k=>s.initial[k]===issue.quote[k])) return false;
  return s.version==="V23-C1"&&s.venue===issue.venue&&s.t===t&&s.issue===issue.id&&
    issue.guard.c1.groups[0]==="select"&&side!==0&&side===s.side&&p.side===side&&
    s.initial.trade_id===issue.quote.trade_id&&s.initial.price===issue.quote.price&&
    s.limitBp===issue.guard.limitBp&&p.reference===issue.guard.context?.close&&
    item.seenAt>=issue.firstVisibleAt&&item.seenAt<t+issueWindow&&
    p.entry_open_ms===t+step&&p.wait_start===t&&p.deadline_ms===t+12*step&&
    p.target_move_bp===45&&Math.abs(p.lower-p.reference*.9985)<1e-7&&
    Math.abs(p.upper-p.reference*1.0015)<1e-7&&
    side*(p.reference-p.stop)>=p.reference*.0015-1e-8&&
    side*(p.reference-p.stop)<=p.reference*.0045+1e-8;
}

export function summary(book,venue,now) {
  const sample=book?.issues(venue).filter(r=>r.guard?.c1)??[];
  return horizons.map((minutes,j)=>{
    const total=sample.length;
    let n=0,hits=0,calls=0,missing=0,withdrawn=0;
    let g2_n=0,g2_hits=0,g2_calls=0,aboveCost=0;
    for(const issue of sample){
      const call=issue.calls[j];
      if(!call.shown) continue;
      g2_calls++;
      const answer=book.answer(issue,call);
      if(answer) {
        g2_n++;
        if(call.shown===answer.actual) g2_hits++;
      }
      if(issue.guard.c1.groups[j]!=="select") continue;
      calls++;
      if(book.withdrawal(issue)||book.callWithdrawal(issue,call)) withdrawn++;
      if(answer){
        n++;
        if(call.shown===answer.actual) hits++;
        if(call.shown*(answer.trade.price-breakEven(call.shown,issue.quote.price))>1e-8) aboveCost++;
      } else if(now>call.due+grace) missing++;
    }
    return {minutes,total,n,hits,calls,missing,withdrawn,pending:calls-n-missing,
      g2_n,g2_hits,g2_calls,aboveCost};
  });
}

// Explain the recorded decision. Never turn an unverified quota or a later quote into a plan.
export function checkpoints(c,side,raw) {
  const strong=c.levels[0]===4;
  const pair=c.scores[0]*c.scores[1]>0;
  const agrees=side*c.scores[0]>0;
  const result=(ok,yes,no)=>[ok?yes:no,ok?"pass":"hold"];
  const earlier=raw?.reason;
  const checked=["spacing","quota","guard","admitted"].includes(earlier);
  const spent=Number.isInteger(raw?.used)&&raw.used>=0?raw.used:null;
  const used=spent==null?"待核":Math.min(spent,3)+" / 3 已占用";
  const quotaBlocked=earlier==="quota";
  const occupied=earlier==="guard"||earlier==="admitted";
  return {
    rank:result(strong,"进入前 2%","未进前 2%"),
    pair:result(pair,"方向一致","未达成一致"),
    vote:result(agrees,"同向确认",side?"方向分歧":"G2 观望"),
    gap:checked?result(earlier!=="spacing","已通过","冷却中"):
      [strong&&pair?"待核":"未进入此步",""],
    quota:quotaBlocked?["当日已用满","hold"]:
      occupied&&spent>=1&&spent<=3?["本次第 "+spent+" / 3 个","pass"]:
      [used,spent>=3?"hold":""]
  };
}

// The first boundary to be reached against the direction cancels the wait.
export function waitLimit(s,initial,limitBp,stop) {
  assert((s===1||s===-1)&&[initial,limitBp,stop].every(v=>Number.isFinite(v)&&v>0)
    &&limitBp>=15&&limitBp<=45,"等待保护缺少有效价格。");
  const guard=initial*(1-s*limitBp/1e4);
  return s===1?Math.max(guard,stop):Math.min(guard,stop);
}

// Render only the selected market. A previously withdrawn label may still be audited.
export function renderConfidence(ui,state) {
  const {$,amount,stamp}=ui;
  const {model,group,record,live,withdrawn,paused,decision,now,quote,historyOnly,
         venue,checking,note,statusText}=state;
  const shown=live&&group?.venue===venue&&group?.guard?.c1&&!paused&&
    now>=group.firstVisibleAt&&now<group.bar+step&&fresh(quote,venue,now,group.bar)&&
    quote.trade_id>=group.quote.trade_id&&quote.t>=group.quote.t;
  const c=shown?group.guard.c1:null;
  const history=model?.reference?.[0], recent=model?.reference?.[1];
  const period=venue==="okx"?"滚动一年":"末 90 天";
  const market=venue==="okx"?"OKX":"币安";
  const text=(id,value)=>{const n=$(id); if(n.textContent!==value) n.textContent=value;};
  for(const [i,h] of horizons.entries()){
    const active=c&&!withdrawn[i],g=active?c.groups[i]:null;
    const row=g&&history?.horizons[i][g];
    const grade=g?grades[g]:withdrawn[i]?"已撤回":"—";
    text("grade-"+h,grade);
    text("dock-grade-"+h,g&&g!=="quiet"?grade:"");
    $("grade-"+h).className="grade "+(g||"");
    const fine=active&&state.bands?.(venue,h,g,c.levels[i]);
    const detail=fine?.ci?" · 95% 区间 "+fine.ci.map(pct).join("–"):"";
    text("same-"+h,fine?.n?fine.label+" · "+rate(fine)+"（"+count(fine)+"）"+detail:
      row?.n?grade+" · "+rate(row)+"（"+count(row)+"）":"—");
  }
  const active=c&&!withdrawn[0],type=active?c.groups[0]:null;
  const side=active?group.calls[0].shown:0;
  const current=decision?.t===group?.bar&&decision?.venue===venue&&decision?.issue===group?.id?
    decision:null;
  const valid=record?.signal.venue===venue&&record.signal.t===group?.bar&&record.signal.issue===group.id;
  const r=valid?record:null;
  $("gates").hidden=!active;
  for(const [name,[label,kind]] of Object.entries(active?
      checkpoints(c,side,current||r?.signal):
      {rank:["—",""],pair:["—",""],vote:["—",""],gap:["—",""],quota:["—",""]})){
    text("gate-"+name,label);
    $("gate-"+name).className=kind;
  }
  const validPlan=Boolean(r&&side&&r.signal.side===side&&active&&!checking&&
    type==="select"&&storageTagOK(r,group)&&
    r.status==="pending_open"&&now<r.signal.plan.entry_open_ms&&fresh(quote,venue,now,r.signal.t)&&
    side*(quote.price-r.signal.plan.stop)>1e-8&&
    side*(quote.price/group.quote.price-1)*1e4> -group.guard.limitBp+1e-8);
  const hasReason=active&&current&&!current.side;
  const long=history?.horizons[0].select;
  const base=history?.horizons[0].g2;
  const reference=type?history?.horizons[0][type]:null;
  const stats=history?.entry;
  const field=side>0?"up":"down";
  const sided=side&&reference?.[field]?{hits:reference[field+"_hits"],n:reference[field]}:null;
  text("focus-time",active?stamp(group.bar)+" 收盘":"等待下一根");
  text("focus-direction",active?(type==="split"?"分歧 · 观望":side?sideName(side)+" · "+grades[type]:"观望"):
    withdrawn[0]||paused?"已撤回":"待核验");
  $("focus-direction").className=active&&side&&type==="select"?(side>0?"up":"down"):"";
  text("focus-status",validPlan?(side>0?"模拟多向候选":"模拟空向候选"):
    r&&r.status!=="pending_open"?"条件失效":active?"观望":"暂不入场");
  text("focus-reason",validPlan?"等到 "+stamp(r.signal.plan.entry_open_ms)+" 的首笔成交，错过不追。":
    paused||withdrawn[0]?"30 分钟方向已撤回。本根不再产生入场候选。":
    !active?(note||"只核验收盘后 90 秒内首次显示的方向。"):
    type==="quiet"?"30 分钟方向未通过原有保护条件，暂不判断多空。":
    type==="split"?"G2 "+sideName(side)+"，C1 "+sideName(Math.sign(c.scores[0]))+"，暂不模拟入场。":
    r&&r.status!=="pending_open"?statusText[r.status]||"本根候选已撤回。":
    checking&&note?note:hasReason?labels[current.reason]:
    c.levels[0]<4?labels.strength:note||
    (now>=group.bar+issueWindow?"已过登记窗口，不能补发计划。":"核对同所价格、冷却和当日名额。"));
  text("focus-metric",reference?.n?
    market+" "+period+grades[type]+"组命中 "+rate(reference)+"（"+count(reference)+"）":
    "本根暂无可核对的同类方向");
  text("focus-by-side",sided?"其中 G2 "+sideName(side)+"命中 "+rate(sided)+"（"+count(sided)+"）":"");
  const fine30=active&&side&&state.bands?.(venue,30,type,c.levels[0]);
  const separate=fine30?.n&&fine30.n!==reference?.n;
  const bandNote=separate?"同一强度档历史命中 "+rate(fine30)+"（"+count(fine30)+"）":"";
  const interval=fine30?.ci?"七日分块 95% 区间 "+fine30.ci.map(pct).join("–"):"";
  text("strength-sample",[bandNote,interval].filter(Boolean).join("，"));
  $("strength-sample").hidden=!bandNote&&!interval;
  text("focus-risk",active&&side&&group.quote?
    (side>0?"跌至约 ":"升至约 ")+amount(group.quote.price*(1-side*group.guard.limitBp/1e4))+" USDT 撤回 G2 的 30 分钟判断":
    "下一根收盘会重新判断。");
  const tag=active&&type==="select"?clusterTag(state.book,group):null;
  text("alert-cluster",!tag?"":tag.key==="first"?"本轮首次 · 前五根没有精选":
    tag.key==="unknown"?"本机前五根记录不全，首次与否待核。":
    "与 "+tag.minutes+" 分钟前的"+(tag.same?"同向":"反向")+"精选重叠，不重复增加把握。");
  $("alert-cluster").hidden=!tag;
  const together=type==="select"&&side&&group.calls.length===3&&group.calls.every(
    (call,i)=>!withdrawn[i]&&call.shown===side);
  const triple=together&&c.groups.every(g=>g==="select");
  const sameStudy=venue==="okx"&&history?.n===104976&&long?.n===5572&&long?.hits===3171;
  const counts=triple?"同向且都精选的 30 分钟命中 2,822 / 4,925（57.30%）。":
    "30 分钟精选且三个方向一致时，30 分钟命中 3,149 / 5,539（56.85%）。";
  text("same-horizons",!together?"":(triple?"三项同向且都精选。":"三项 G2 同向。")+
    "三个期限共用行情，只算一次判断。"+(sameStudy?"OKX 全年"+counts+"与 30 分钟精选整体的差异尚不明确。":""));
  $("same-horizons").hidden=!together;
  const ref30=fine30&&state.overlap?.(venue,type,c.levels[0]);
  const statsOK=ref30?.band?.n>0&&ref30.band.n===fine30.n&&ref30.band.hits===fine30.hits;
  text("strength-cost",statsOK?"同档 "+fmtN(ref30.band.net_wins)+" / "+fmtN(ref30.band.n)+
    " 次顺向变动超过双边费用，按收盘价测算。":"");
  $("strength-cost").hidden=!statsOK;
  text("cluster-sample",statsOK?market+" "+period+"中，30 分钟首次精选命中 "+count(ref30.first)+
    "，与前五根重叠的精选命中 "+count(ref30.overlap)+"。相邻方向不能当作多份独立证据。":"");
  $("cluster-sample").hidden=!statsOK;
  const hurdle=active&&side&&group.quote?breakEven(side,group.quote.price):null;
  text("hurdle",hurdle?"按方向起价测算，单边 7 bp 时，"+(side>0?"涨至 ":"跌至 ")+amount(hurdle)+
    " USDT 才能覆盖往返费用。这个价位只作费用对照。":"");
  $("hurdle").hidden=!hurdle;
  text("focus-next",stamp((Math.floor(now/step)+1)*step)+" 重新核验");
  const rank=active?c.levels[0]:null;
  text("strength-text",rank==null?"—":rank===4?ranks[rank]:ranks[rank]+" 分位");
  for(let j=0;j<5;j++) $("strength-bit-"+j).className=rank!=null&&j<=rank?"lit":"";
  text("focus-fee",stats?
    market+" "+period+" C1 模拟入场 "+stats.fills+" 次，扣费盈利 "+stats.wins+" 次，净均值 "+cost(stats.net)+"。":
    "正在核对费后历史。");
  text("fee-flag",!model?"历史待核":model.entry_support?"历史费后条件达标":"无费后优势证据");
  text("history-caption",market+" · "+period+"历史回放 · "+
    (state.bands?"按本次方向与强度分档":"按本次方向分组")+"，命中 / 已给方向");
  text("history-summary",long?.n?"30 分钟精选 "+rate(long)+"（"+count(long)+"），G2 全部 "+rate(base)+
    "（"+count(base)+"）。精选覆盖所有时点的 "+pct(long.coverage)+"。":"等待历史资料校验。");
  text("historical-cost",venue==="okx"&&history?.n===104976?
    "OKX 一年精选的 30 分钟绝对变动中位数为 11.29 bp。按收盘至收盘、单边 7 bp 计算，1,351 / 5,572 次超过成本。每日只留首个精选则方向命中 185 / 361。按北京时间每天 01:00 至 20:55 的完整 20 小时统计，353 个时段中 215 个没有模拟入场。强信号中的 30 和 45 分钟方向高度相关，同向不能算两次独立确认。":"");
  text("history-ci",long?.ci?"精选命中率的周块 95% 区间 "+long.ci.map(pct).join("–")+
    "。同一批精选时点，方向和原 G2 完全相同。":"");
  const short=recent?.horizons?.[0]?.select;
  text("history-recent",short?.n?"12 月 18–28 日精选 "+rate(short)+"（"+count(short)+"）。短窗样本较少。":"");
  text("q1-note",historyOnly?.reference?.[0]?
    "补充入场模型 Q1 在"+period+"中模拟入场 "+historyOnly.reference[0].fills+" 次，扣费盈利 "+
    historyOnly.reference[0].wins+" 次，净均值 "+cost(historyOnly.reference[0].net)+"，未用来替换主计划。":"");
  $("c1-plan").hidden=!validPlan;
  if(validPlan){
    const p=r.signal.plan;
    text("c1-band",(p.lower_open?"(":"[")+amount(p.lower)+" – "+amount(p.upper)+(p.upper_open?")":"]"));
    text("c1-stop",amount(p.stop)+" USDT");
    text("c1-open",stamp(p.entry_open_ms));
    text("c1-deadline",stamp(p.deadline_ms));
    const inside=quote.price>=p.lower&&quote.price<=p.upper&&side*(quote.price-p.stop)>1e-8;
    text("c1-price-note",(inside?"最新成交处于价带内":"最新成交在价带外")+
      "，只核对下一次开盘首笔。目标为模拟入场后顺向 0.45%。");
    const limit=waitLimit(side,group.quote.price,group.guard.limitBp,p.stop);
    text("c1-veto","等待中"+(side>0?"跌至约 ":"升至约 ")+amount(limit)+
      " USDT 即取消。结构和方向保护取先触及者。");
  } else {
    for(const id of ["c1-band","c1-stop","c1-open","c1-deadline","c1-price-note","c1-veto"])
      text(id,"");
  }
  // A past trigger is always explicitly separated from the current verdict.
  const previous=record&&record.signal.venue===venue&&record.status!=="pending_open"?record:null;
  $("c1-past").hidden=!previous;
  if(previous){
    const p=previous.signal.plan,fill=previous.openTrade?.price;
    const opened=["entry_confirmed","observed_stop","observed_target","path_unverified","end_unverified"].includes(previous.status);
    const open=fill?" · 首笔 "+amount(fill)+(opened?" · 费后打平约 "+amount(breakEven(p.side,fill))+
      " · 目标 "+amount(fill*(1+p.side*.0045))+" · 失效 "+amount(p.stop):""):"";
    const end=previous.pathTrade?.price?" · 观察价 "+amount(previous.pathTrade.price):
      previous.endTrade?.price?" · 到期 "+amount(previous.endTrade.price):"";
    text("c1-last",stamp(p.wait_start)+(p.side>0?" 多向":" 空向")+" · "+
      (statusText[previous.status]||"证据待核")+open+end+" · 到期 "+stamp(p.deadline_ms));
  }
}

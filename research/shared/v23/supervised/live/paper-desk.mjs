import {defaults,settings,planAt,newPaper,simulate,metrics,modes} from "./paper.mjs";

const prefix="v23-paper-v1/";
const venueName={okx:"OKX",bn:"币安"};
const exitName={tp1:"1R 分批",tp2:"2R 止盈",stop:"初始止损",trail:"移动止损",expiry:"到期"};
const value=(x,d=2)=>x===null||x===undefined?"—":x.toLocaleString("en-US",{maximumFractionDigits:d,minimumFractionDigits:d});
const signed=(x,d=2)=>x===null||x===undefined?"—":(x>0?"+":"")+value(x,d);
const position=x=>x===null?"填写预算后计算":value(x,6)+" BTC";
const planRisk=x=>x===null?"—":value(x)+" USDT";
const key=r=>r.plan.venue+"/"+r.plan.t;
const previewHold={split:"多空分歧",paused:"预案暂停",withdrawn:"方向已撤回"};
const holdReason={
  split:"不同期限给出相反方向，暂不合并为一份预案。",
  paused:"等待同所新成交复核方向和撤回价。",
  withdrawn:"本根已撤回，等待下一次收盘重新判断。"
};

function gateText(signal,side,note) {
  if (!signal) return "条件入场待核验 · "+note;
  if (signal.reason!=="below_or_tie") return note;
  const {long,short}=signal.scores;
  const score=side===1?long:short;
  if (Math.max(long.joint/long.cut,short.joint/short.cut)>=1)
    return "多空评分相对各自门槛并列，暂不入场。";
  return (side===1?"做多":"做空")+"评分 "+score.joint.toFixed(4)+" / 门槛 "+score.cut.toFixed(4)+"，未达标。";
}

export function createPaperDesk({storage,byId,settlement,stamp}) {
  const fills=new Map(), bands=new Map(), attempts=new Map(), outcomes=new Map(), endings=new Map();
  let cache=null, accessError="", setup=defaults, filters=()=>{}, lastTable="", nextTry=0;

  function fault() { accessError="本机模拟账本存储不可用，请检查浏览器站点存储。"; }
  function read(name) {
    const raw=storage().getItem(prefix+name);
    return raw===null?null:JSON.parse(raw);
  }
  function save(name,data,once=false) {
    const store=storage(), path=prefix+name;
    if (once && store.getItem(path)!==null) return read(name);
    const raw=JSON.stringify(data);
    store.setItem(path,raw);
    if (store.getItem(path)!==raw) throw Error("write not retained");
    return data;
  }
  function rows() {
    if (cache!==null) return cache;
    const found=[];
    try {
      const s=storage();
      for (let i=0;i<s.length;i++) {
        const name=s.key(i);
        if (!name?.startsWith(prefix+"entry/")) continue;
        try {
          const r=read(name.slice(prefix.length));
          if (r?.version!==1 || name!==prefix+"entry/"+key(r)) throw Error("bad entry");
          found.push(r);
        } catch { fault(); }
      }
    } catch { fault(); }
    cache=found.sort((a,b)=>a.plan.t-b.plan.t);
    return cache;
  }
  function readOnce(map,name,id) {
    if (!map.has(id)) {
      try { map.set(id,read(name+"/"+id)); }
      catch { fault(); map.set(id,null); }
    }
    return map.get(id);
  }
  function ended(r) { return readOnce(outcomes,"result",key(r)); }
  function endTrade(r) { return readOnce(endings,"end",key(r)); }

  function loadConfig() {
    try { setup=settings(read("settings")??defaults); } catch { fault(); }
  }
  loadConfig();
  for (const field of ["risk","fee","spread","slip"]) byId("paper-"+field).value=String(setup[field]??"");
  byId("paper-form").onsubmit=event=>{
    event.preventDefault();
    try {
      const next={};
      for (const field of ["risk","fee","spread","slip"]) {
        const input=byId("paper-"+field).value.trim();
        next[field]=field==="risk"&&!input?null:Number(input);
      }
      setup=save("settings",settings(next));
      byId("paper-save").textContent="已保存。新入场会锁定这组参数。";
    } catch (error) {
      byId("paper-save").textContent=error.message==="检查预算和成本输入"?error.message:"保存失败，请检查站点存储。";
    }
  };
  byId("paper-side").onchange=()=>filters();

  function add(signal,trade) {
    try {
      loadConfig();
      const r=newPaper(signal,trade,setup);
      save("entry/"+key(r),r,true);
      cache=null;
      lastTable="";
    } catch { fault(); }
  }

  function observe(venue,bars) {
    const previous=bands.get(venue);
    if (!bars.length || (previous && previous.at(-1).t>bars.at(-1).t)) return;
    // Short feeds can update the front of the chart between full reads. Retain
    // the earlier checked bars so reconnecting doesn't discard available proof.
    const keep=previous?.filter(b=>b.t<bars[0].t)??[];
    bands.set(venue,keep.concat(bars).slice(-1152));
    fills.delete(venue);
  }

  function live(r) {
    const id=key(r), venue=r.plan.venue;
    if (!fills.has(venue)) fills.set(venue,new Map());
    const current=fills.get(venue);
    if (!current.has(id)) current.set(id,simulate(r,bands.get(venue)??[],endTrade(r)));
    return current.get(id);
  }

  function tick(venue,now) {
    if (!Number.isSafeInteger(now)) return;
    for (const r of rows()) {
      if (r.plan.venue!==venue || ended(r)) continue;
      const id=key(r), {due}=r.plan;
      if (now<due) continue;
      try {
        const result=live(r);
        if (result.status==="done") {
          const bars=bands.get(venue).filter(b=>r.plan.open<b.t && b.t<=due);
          outcomes.set(id,save("result/"+id,{result,bars},true));
          lastTable="";
        } else if (now>=nextTry && now<=due+90000 && !endTrade(r) && now>=(attempts.get(id)??0)) {
          // Keep one shared, paced probe in flight even across venue changes.
          nextTry=Infinity;
          attempts.set(id,now+4000);
          void Promise.resolve().then(()=>settlement(venue,due)).then(proof=>{
            if (!proof) return;
            endings.set(id,save("end/"+id,proof,true));
            fills.delete(venue);
          }).catch(()=>{}).finally(()=>{nextTry=0;});
          break;
        }
      } catch { fault(); }
    }
  }

  function exportRows(venue) {
    const complete=rows().filter(r=>r.plan.venue===venue).map(r=>{
      const saved=ended(r);
      return {...r,result:saved?.result??live(r),bars:saved?.bars??null,endTrade:endTrade(r)};
    });
    return {version:1,clock:"CT/venue; 5m close OHLC, stop first; adjacent expiry trade",venue,records:complete};
  }

  function render({venue,now,signal,ready,locked,note,reference,outlook,cancelled,hold,holdNote}) {
    const recent=rows().filter(r=>r.plan.venue===venue);
    const open=recent.findLast(r=>r.plan.due>now && !ended(r));
    let plan=open?.plan, model=open?live(open):null;
    if (!plan && ready) {
      try { plan=planAt(signal,signal.plan.reference,setup); } catch { /* Evidence card remains visible. */ }
    }
    const closed=recent.filter(r=>ended(r));
    // A G2 preview only fills the idle card. It cannot be passed to add(),
    // settle, size a position or replace an existing conditional plan.
    const idle=!open && !ready && !locked && !signal?.side && !cancelled;
    const preview=!hold && idle && outlook?.status==="preview" ? outlook : null;
    const waiting=idle && previewHold[outlook?.status];
    const openStatus=model?.paths.trail.remains===0?"移动止损方案已退出 · 等待对照":
      "模拟已入场";
    byId("paper-venue").textContent=venueName[venue];
    byId("paper-action").textContent=open?openStatus:ready?(signal.side===1?"条件多 · 等待开盘":"条件空 · 等待开盘"):
      hold?"方向冲突 · 暂缓":locked?"等待开盘证据":cancelled?"条件已撤回":signal?.side?"等待条件核验":
      preview?(preview.side===1?"看涨预案":"看跌预案"):waiting || (signal?"继续观望":"等候收盘");
    const side=plan?.side ?? preview?.side;
    byId("paper-action").className="action "+(side===1?"up":side===-1?"down":"watch");
    byId("paper-gate").hidden=!preview;
    byId("paper-gate").textContent=preview?(signal?"入场未触发":"入场待核验"):"";
    let message=note;
    if (open) message=ready?"已有模拟仓位。原条件入场卡也会显示本根的新计划。":"使用已核验开盘成交。移动价随闭合柱更新。";
    else if (preview) message="G2 · "+preview.minutes.join(" / ")+" 分钟"+(side===1?"看涨":"看跌")+"。"+
      gateText(signal,side,note);
    else if (hold) message=holdNote;
    else if (waiting) message=holdReason[outlook.status];
    else if (ready && outlook?.side && outlook.side!==side) message="G2 方向与条件入场相反，请留意分歧。"+note;
    byId("paper-note").textContent=[accessError,message].filter(Boolean).join(" ");
    byId("paper-market-price").textContent=reference ? value(reference.price,1)+" USDT" : "—";
    byId("paper-market-source").textContent=reference ? reference.label+" · "+stamp(reference.t) : "等待交易所行情";
    byId("paper-levels").hidden=!plan;
    byId("paper-reference").textContent=open?"核验入场价":preview?"参考入场（首显价）":"计算入场价带";
    byId("paper-stop-label").textContent=preview?"参考止损（撤回价）":"初始止损价";
    byId("paper-prices").classList.toggle("paper-pending",!plan && !preview);
    const levels=plan ?? preview;
    byId("paper-entry").textContent=!levels?"—":open?value(plan.entry,1)+" USDT · "+(plan.side===1?"多":"空"):
      preview?value(preview.entry,1)+" USDT":value(plan.lower,1)+" – "+value(plan.upper,1)+" USDT";
    byId("paper-stop").textContent=levels?value(levels.stop,1)+" USDT":"—";
    byId("paper-tp1").textContent=levels?value(levels.tp1,1)+" USDT"+(plan?" · 平 50%":""):"—";
    byId("paper-tp2").textContent=levels?value(levels.tp2,1)+" USDT":"—";
    if (plan) {
      byId("paper-trail-price").textContent=model?value(model.paths.trail.stop,1)+" USDT":"1R 后下一根生效";
      byId("paper-expiry").textContent=stamp(plan.due);
      byId("paper-size").textContent=position(plan.size);
      byId("paper-loss").textContent=planRisk(plan.size===null?null:plan.size*plan.stopLoss);
      byId("paper-rr").textContent=value(plan.rr)+"R";
      byId("paper-model-note").textContent=open?
        "已按核验入场价计算"+(model.barThrough?" · 路径核到 "+stamp(model.barThrough):" · 等待首根已闭合路径"):
        "系统按参考收盘价 "+value(plan.entry,1)+" 自动计算 · 开盘 "+stamp(plan.open)+" 后按核验成交价重算。";
    } else if (preview) {
      const delta=reference.price-preview.entry;
      const progress=side*(reference.price-preview.tp2)>=0?"现价已达 2R":
        side*(reference.price-preview.tp1)>=0?"现价已达 1R":"现价较首显 "+signed(delta,1)+" USDT";
      byId("paper-model-note").textContent=progress+" · "+preview.reviewAt+" 收盘重评。"+
        "触及撤回价即失效。仅作测算，未扣成本，不计入模拟账本。";
    } else {
      byId("paper-model-note").textContent=hold?"暂停生成本次入场、止损和止盈价。":locked?"开盘核验通过后自动计算止损与止盈。":
        "有明确方向时显示预案，条件入场通过核验后才计入模拟账本。";
    }
    const paint=()=>{
      const side=Number(byId("paper-side").value);
      const selected=recent.filter(r=>!side||r.plan.side===side);
      const summary=closed.filter(r=>!side||r.plan.side===side).map(r=>ended(r));
      const unfinished=selected.filter(r=>!ended(r));
      const missing=unfinished.filter(r=>now>=r.plan.due+90000).length;
      const signature=[venue,side,selected.length,summary.length,missing].join("/");
      if (signature===lastTable) return;
      lastTable=signature;
      byId("paper-ledger-count").textContent=venueName[venue]+" · 已结 "+summary.length+
        " · 待结 "+(unfinished.length-missing)+" · 缺测 "+missing;
      for (const mode of Object.keys(modes)) {
        const m=metrics(summary,mode);
        byId("paper-stat-"+mode).textContent=m.n?m.wins+"/"+m.n+" 盈利 · 平均 "+signed(m.avg)+
          " bp · 已平仓回撤 "+value(m.drawdown)+" bp"+(m.sized?" · "+m.sized+" 笔合计 "+signed(m.net)+" USDT":""):"暂无已结算";
      }
      const list=byId("paper-rows");
      list.replaceChildren();
      for (const r of selected.slice(-12).reverse()) {
        const details=document.createElement("details"), title=document.createElement("summary");
        const saved=ended(r)?.result;
        const {plan}=r;
        const paired=saved?Object.keys(modes).map(m=>signed(saved.paths[m].netBp)).join(" / ")+" bp":
          now>=plan.due+90000?"缺测 · 等待可核验证据":"待结";
        title.textContent=stamp(plan.open)+" · "+(plan.side===1?"多":"空")+" · "+paired;
        details.append(title);
        const range=document.createElement("p");
        range.textContent="起价 "+value(plan.entry,1)+" · 初始止损 "+value(plan.stop,1)+" · 到期 "+stamp(plan.due)+
          (saved?" · 到期窗口最大有利 "+value(saved.mfe)+" bp / 不利 "+value(saved.mae)+" bp":"");
        details.append(range);
        if (saved) for (const mode of Object.keys(modes)) {
          const result=saved.paths[mode], p=document.createElement("p");
          p.textContent=modes[mode]+" · 费后 "+signed(result.netBp)+" bp"+
            (result.net===null?"":" / "+signed(result.net)+" USDT")+" · 成本 "+value(result.costBp)+" bp · "+
            result.fills.map(f=>exitName[f.kind]+" "+value(f.price,1)+" × "+f.fraction*100+"%"+
              (f.ambiguous?"（同柱先止损）":"")).join(" · ");
          details.append(p);
        }
        list.append(details);
      }
    };
    filters=paint;
    paint();
  }

  function sync() { cache=null; outcomes.clear(); endings.clear(); fills.clear(); lastTable=""; }
  return {add,observe,tick,render,sync,exportRows};
}

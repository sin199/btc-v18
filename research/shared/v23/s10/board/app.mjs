import {directionMarket} from "./market.mjs";
import {loadLocal} from "./local.mjs";
import {loadD6} from "./d6.mjs";
import {loadDirection} from "./direction.mjs";
import {analyse} from "./view.mjs";
import {evidence,examples} from "./evidence.mjs";

const el=id=>document.getElementById(id);
const write=(id,x,cls)=>{el(id).textContent=x;if(cls!=null) el(id).className=cls};
const color=x=>x>0?"up":x<0?"down":"neutral";
const sign=x=>x>0?"+":"";
const fmt=x=>x.toLocaleString("en-US",{minimumFractionDigits:1,maximumFractionDigits:1});
const pct=x=>sign(x)+(x/100).toFixed(2)+"%";
const clock=t=>new Date(t+28800000).toISOString().slice(5,16).replace("T"," ");
const press=(id,on)=>el(id).setAttribute("aria-pressed",String(on));
let live=true,venue="okx",selected=0,seq=0,timer,expires;
const cached={};
async function models(v){
  if (!cached[v]) cached[v]=await Promise.all([loadDirection(v),loadD6(v),loadLocal(v)]);
  return cached[v];
}
function row(id,text,classes=[]){
  const node=document.createElement("div");
  node.className="grid";
  text.forEach((label,i)=>{
    const span=document.createElement(i?"b":"span");
    span.className=classes[i]??"";
    span.textContent=label;
    node.append(span);
  });
  el(id).append(node);
}
function graph(prices,end){
  const high=Math.max(...prices),low=Math.min(...prices);
  const points=prices.map((n,i)=>[5+257*i/48,high===low?55:101-88*(n-low)/(high-low)]);
  const stroke=prices.at(-1)>=prices[0]?"#54e0bd":"#ff928a";
  const path="M"+points.map(p=>p.join(",")).join(" L");
  const ticks=[high,(low+high)/2,low].map((value,i)=>
    '<path d="M5 '+(13+44*i)+'h258" stroke="#40556d" stroke-dasharray="3 5"/><text text-anchor="end" x="351" y="'+(17+44*i)+'">'+fmt(value)+'</text>').join("");
  const labels=[0,1,2,3,4].map(i=>'<text text-anchor="'+(i===0?"start":"middle")+'" x="'+(5+i*64.25)+'" y="130">'+clock(end-(4-i)*3600000).slice(-5)+'</text>').join("");
  el("chart").innerHTML='<defs><linearGradient id="fill" x2="0" y2="1"><stop stop-color="'+stroke+'" stop-opacity=".27"/><stop offset="1" stop-color="'+stroke+'" stop-opacity="0"/></linearGradient></defs>'+ticks+
    '<path fill="url(#fill)" d="'+path+' L262,109 L5,109 Z"/><path d="'+path+'" stroke="'+stroke+'" stroke-width="2.8" stroke-linejoin="round" fill="none"/><circle cx="262" cy="'+points.at(-1)[1]+'" r="4" fill="'+stroke+'"/>'+labels;
}
function history(v,move=null,calls=[]){
  el("history").replaceChildren();
  let matched=false;
  [30,45,60].forEach((h,i)=>{
    const w=calls[i]?.w;
    const key=w ? [v,h,move.kind,w].join("/") : v+"/"+h;
    const ref=evidence[key];
    const suffix=w?"":" · 全";
    if(w) matched=true;
    if(!ref){row("history",[h+" 分"+suffix,"无可比记录","—"]);return}
    const [n,hits,net]=ref;
    row("history",[h+" 分"+suffix,hits+" / "+n+" · "+(100*hits/n).toFixed(1)+"%",sign(net)+net.toFixed(2)+" bp"],["","",color(net)]);
  });
  write("sample",(v==="okx"?"OKX":"币安")+" · "+(matched?"按走势和方向匹配保护版 W。标有“全”的期限显示全样本。":"全样本，含全部已给方向的时点。")+"历史比例仅供复核。");
}
function clear(){
  clearTimeout(timer);clearTimeout(expires);
  write("trend","等待行情","neutral");
  for(const id of ["r15","r60","limit","price"]) write(id,"—","");
  for(const id of ["chart","rows","settled"]) el(id).replaceChildren();
  el("receipt").hidden=true;
  write("decision","尚无可靠多空结论");
  write("why","旧版在历史样本中接近五成，扣费后亏损。");
  write("facts","只使用已闭合的 5 分钟 K 线。");
  write("note","等待有效数据，未显示方向。");
  history(live?venue:"okx");
}
function display(v,x,rec){
  const {move:m,calls,prices}=x;
  write("trend",m.label,color(m.direction));
  write("price",fmt(m.close));
  write("r15",pct(m.quarter),color(m.quarter));
  write("r60",pct(m.hour),color(m.hour));
  write("limit","±"+(m.limitBp/50).toFixed(3)+"%");
  write("facts",m.note+(m.strong?"一小时已越过门槛，最近 15 分钟同向。":"强走势还需 15 分钟和 1 小时同向且一小时越过门槛。"));
  graph(prices,m.t);
  let conflict=false;
  const displayed=calls.map((a,i)=>{
    const w=rec?rec.sides[i]:a.w;
    const against=w*m.direction<0;
    const meaning=rec?(against?"逆势猜反弹":m.direction?"顺势延续":"趋势不清晰"):a.text;
    conflict ||=against;
    row("rows",[a.h+" 分钟",w===1?"看涨":w===-1?"看跌":"观望",meaning],["",color(w),against?"warn":"neutral"]);
    return {...a,w};
  });
  write("column",rec?"原首显":"旧版推算");
  write("decision",conflict?"存在逆势判断":"方向证据不足");
  write("why",conflict?"旧版押注走势反转。若行情延续，多期限可能一起判错。":"缺少稳定的费后优势。多个期限同向，也不能当成多次独立确认。");
  write("note",rec?"按原首显记录判分。后来加入的冲突保护复算会暂停这三项，不能算作当时避开了错误。":"按收盘价复算 W，不含手机端首显与盘中撤回。");
  history(v,m,displayed);
  if(rec){
    el("receipt").hidden=false;
    write("origin","首显 "+rec.issued+" · 起价 "+fmt(rec.origin)+" USDT");
    write("correct",rec.terms.filter(r=>r[1]>rec.origin).length+" / 3 判对");
    rec.terms.forEach(([h,px])=>row("settled",[h+" 分钟",fmt(px),sign(px-rec.origin)+fmt(px-rec.origin)],["","",color(px-rec.origin)]));
  }
}
async function load(){
  const request=++seq;
  const v=live?venue:"okx";
  const rec=live?null:examples[selected];
  clear();
  for(const id of ["venues","refresh"]) el(id).hidden=!live;
  for(const id of ["times","replayDate"]) el(id).hidden=live;
  press("live",live);press("replay",!live);press("okx",venue==="okx");press("bn",venue==="bn");
  press("first",selected===0);press("second",selected===1);
  el("refresh").disabled=true;
  write("status",live?"正在核验交易所时间和收盘价…":"正在读取留存记录…","");
  try{
    const [weights,data]=await Promise.all([models(v),rec?{bars:rec.bars,asOf:rec.bars.at(-1).t}:directionMarket(v)]);
    if(request!==seq) return;
    const x=analyse(v,data.bars,data.asOf,weights);
    if(live && Math.abs(Date.now()-data.asOf)>5000) throw Error("交易所校时过期");
    const left=x.move.t+300000-Math.max(data.asOf,Date.now());
    if(live && left<3000) throw Error("正在等待新收盘");
    display(v,x,rec);
    write("status",(live?"已核验 · ":"历史复盘 · 2026-")+clock(x.move.t)+" 收盘 · 北京时间"+(live?" · 每 5 分钟更新":""),"");
    if(live){
      expires=setTimeout(()=>{if(seq===request){clear();write("status","本轮收盘已过期，正在核验新行情…");timer=setTimeout(load,3500)}},Math.max(0,left-2000));
    }
  }catch(error){
    if(request!==seq) return;
    clear();
    write("trend",live?"行情未核验":"复盘未加载","warn");
    write("status",live?"未取得最新收盘 · 30 秒后重试，也可切到复盘":"复盘数据校验失败，请重试","fail");
    write("facts",error instanceof TypeError?"数据源暂不可用，未使用缓存或其他交易所的价格。":error.message);
    if(live) timer=setTimeout(load,30000);
  }finally{
    if(seq===request) el("refresh").disabled=false;
  }
}
for(const id of ["live","replay","okx","bn","first","second","refresh"]){
  el(id).onclick=()=>{
    if(id==="live"||id==="replay") live=id==="live";
    if(id==="okx"||id==="bn") venue=id;
    if(id==="first"||id==="second") selected=Number(id==="second");
    load();
  };
}
document.addEventListener("visibilitychange",()=>{if(live){if(document.hidden){seq++;clear();write("status","返回前台后重新核验")}else load()}});
window.addEventListener("pageshow",e=>{if(e.persisted && live) load()});
load();

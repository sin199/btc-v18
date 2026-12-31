// Sealed public-simulation report. No quotes, network access, or simulation code runs here.
function renderField(f){
  const days=f.observations, thresholds=["低于 50 分位","50–80 分位","80–90 分位","90–98 分位","前 2%"];
  const groups={select:"精选",aligned:"同向",weak:"偏弱",split:"分歧",quiet:"观望"};
  const reasons={strength:"30 分钟强度未达到前 2%",alignment:"45 分钟模型未同向",range:"波幅不足",
    spacing:"仍在冷却期",quota:"当日名额已用完",guard:"未通过 G2 确认",admitted:"符合模拟候选条件"};
  const terminal={wait_stop:"等候期触线",guard_touch:"方向撤回",open_stop:"开盘失效",deviation:"开盘超出价带",
    unproven:"缺开盘前回执",missing:"路径缺测",opening_mismatch:"开盘价不符",filled:"已模拟入场"};
  const ends={gap_target:"跳空达标",gap_stop:"跳空失效",stop:"触及失效价",target:"触及目标",expiry:"到期退出"};
  const modalities={c1:"C1",original:"原版",q1:"Q1"};
  const labels={quote:"起价逆向",trend:"价格保护",split:"模型不一致",agree:"通过确认"};
  const root="https://github.com/sin199/btc-v18/", path="/research/shared/v23/confidence/stream/";
  const clock=t=>t==null?"—":new Date(t+28800000).toISOString().slice(11,23);
  const anchor=(url,label)=>`<a target="_blank" rel="noopener noreferrer" href="${root}${url}">${label}</a>`;
  const ratio=(wins,n)=>n?fmt(wins)+" / "+fmt(n):"—";
  const bp=x=>x==null?"—":signed(x)+" bp";
  const tag=(k,v)=>`<div class="audit-line"><dt>${k}</dt><dd>${v}</dd></div>`;
  const key=i=>"field-tick-"+i;
  const getPlans=i=>f.plans.filter(p=>p.t===days[i].t);
  const point=i=>days[i].calls?.[j];
  const reached=(p)=>p.status==="filled"?ends[p.reason]:terminal[p.status];
  const groupTitle=(k)=>({select:"精选",g2:"全部 G2",weak:"偏弱",split:"分歧",aligned:"同向档",other:"其余 G2",d1:"原始 D1"})[k];
  const baseHeader=$("subtitle").textContent;
  let j=0, sample="all", current=-1, matches=[];
  function classification(x){
    if(!x) return ["missing","缺测",""];
    if(!x.g2) return ["idle","观望","·"];
    const mark=x.g2>0?"↑":"↓";
    if(x.truth==null)return ["unverified","未核",mark];
    return x.truth===x.g2?["hit","命中",mark]:["miss",x.truth?"未中":"持平",mark];
  }
  function eligible(i){
    const a=point(i);
    switch($("field-search").value){
      case "missing":return days[i].missing===true;
      case "select":return a?.group==="select";
      case "long":return a?.g2===1;
      case "short":return a?.g2===-1;
      case "miss":return classification(a)[0]==="miss";
      case "rejected":return days[i].tag==="guard";
      case "plans":return getPlans(i).length>0;
      default:return true;
    }
  }
  function describeWindow(){
    const horizon=[30,45,60][j], s=f.stats[horizon][sample], sel=s.select, ref=s.g2;
    const costs=f.directions[horizon][sample], total=days.length;
    html("field-tiles",`<div class="hero"><div class="row between"><h3>${horizon} 分钟精选 · 命中 / 已结</h3>
      <span class="badge">C1</span></div><b>${ratio(sel.hits,sel.n)}</b><p>${sel.n?sel.n<10?"样本过少，不能推断胜率":"方向命中率 "+rate(sel):"没有已结算的精选"}</p>
      <p class="foot">共筛出 ${sel.calls} 格，${sel.calls-sel.n} 格未核</p></div>
      <div><h3>全部 G2 方向命中率</h3><b>${rate(ref)}</b><p>${ref.n?count(ref)+" 次判断正确":"没有已结算的方向"}</p>
      <p class="foot">观望 ${s.quiet.calls} 格，方向未核 ${ref.calls-ref.n} 格</p></div>
      <div><h3>整个窗口签发覆盖</h3><b>${pct(f.observed/total,1)}</b><p>${f.observed} / ${total} 格</p>
      <p class="foot">到期前留有回执 ${f.timely} 格，缺测 ${total-f.observed} 格</p></div>`);
    const definition=sample==="all"?"全部原件":sample==="grid"?"从窗口首格按期限等距抽样":"按签发和到期时刻选取不重叠原件";
    text("field-scope",definition+"，取到 "+s.observations+" 格，其中 "+s.settled+
      " 格有有效结算。所有期限都用同一批行情，不能相加。");
    text("field-limit","窗口只有 20 小时，时点相互重叠。"+(total>f.observed?
      "缺失的 "+(total-f.observed)+" 格没有补发。":"")+"各方向和计划均为模拟。样本不足以判断长期优势。");
    const inTop=days.filter(r=>r.calls?.[j].level>=3);
    text("field-screen",sample==="all"?"在 "+horizon+" 分钟的 "+inTop.length+" 个前 10% 时点中，"+
      inTop.filter(r=>r.calls[j].reason==="trend").length+" 个被趋势保护拦下，"+
      inTop.filter(r=>r.calls[j].group==="select").length+" 个获得同向确认。":"");
    $("field-examples").hidden=j!==0||sample!=="all";
    html("field-groups",["select","aligned","weak","split","g2","d1"].map(k=>
      `<tr class="${k==="select"?"chosen":""}"><td>${groupTitle(k)}</td><td>${s[k].calls}</td><td>${ratio(s[k].hits,s[k].n)}</td><td>${s[k].n&&s[k].n<10?"样本少":rate(s[k])}</td></tr>`).join(""));
    text("field-matched",ref.n?"只看 G2 已给方向且结算的同一批 "+ref.n+" 格，原始 D1 命中 "+
      ref.same_d1+" 次，G2 命中 "+ref.hits+" 次。":"没有可对照的 G2 方向。");
    text("field-side",sel.n?"已结算的精选中，多向命中 "+ratio(sel.up_hits,sel.up)+"，空向命中 "+ratio(sel.down_hits,sel.down)+"。":"");
    text("field-baseline",sel.n?"同一批精选时点，G2 命中 "+sel.hits+" 次，原始 D1 命中 "+sel.same_d1+
      " 次，按上小时反向命中 "+sel.reverse_hits+" 次。":"当前抽样没有已结算的精选。");
    const describe=(s,m)=>s.n?m+"中 "+ratio(s.wins,s.n)+" 次超过往返费用，平均净变动 "+bp(s.mean)+"。":m+"没有可计分样本。";
    text("field-cover",describe(costs.select,"精选")+describe(costs.g2,"全部 G2")+
      "按方向起价至到期成交直接测算，进出各 7 bp。这里没有使用开盘条件、目标或止损。");
    const curve=f.calibration[horizon];
    text("field-score",sample!=="all"?"分档校准和签发延迟只按全部时点复核。切回全部签发时点查看。":
      curve.brier_band==null?"已给方向的已结算样本不足，无法检验分档。":
      "用此前一年的同档命中率作参照。统一参照的平均平方误差为 "+curve.brier_flat.toFixed(6)+
      "，分档后为 "+curve.brier_band.toFixed(6)+"。越小越好。");
    const price=f.prices?.totals[horizon].select;
    text("field-second",sample!=="all"?"":!price?"未取得独立的签发后价格对照。":
      !price.n?"没有可配对的精选起价。":"改用签发时或之后的第一笔成交作为起价，保持原方向和到期不变。"+
      "按同一批 "+price.n+" 个精选比较，命中从 "+price.hits+" 次变为 "+price.after_hits+
      " 次，扣费正变动从 "+price.issued.wins+" 次变为 "+price.after.wins+" 次。另有 "+price.missing+" 次未配对。");
    $("field-second").hidden=sample!=="all";
    text("field-map-label",horizon+" 分钟 · ↑ 多向 · ↓ 空向");
  }
  function drawMap(){
    let board="<span>时</span>";
    for(let i=0;i<12;i++)board+="<span>"+String(i*5).padStart(2,"0")+"</span>";
    days.forEach((r,i)=>{
      if(i%12===0)board+="<span>"+clock(r.t).slice(0,2)+"</span>";
      const call=point(i), [state,desc,letter]=classification(call);
      const label=clock(r.t).slice(0,5)+" "+(call?name(call.g2)+" "+groups[call.group]+" ":"")+desc;
      const styles=state+(call?.group==="select"?" picked":"")+(eligible(i)?"":" dimmed");
      board+=`<button class="tick ${styles}" aria-label="${label}" title="${label}" id="${key(i)}" data-idx="${i}" aria-pressed="${i===current}" tabindex="${i===(current<0?0:current)?0:-1}">${letter}</button>`;
    });
    html("field-map",board);
  }
  const tape=new Map((f.tape||[]).map(([t,...bar])=>[t,bar]));
  let phase="end";
  function drawPath(){
    const r=days[current], a=point(current);
    const visible=Boolean(r&&a&&tape.size);
    $("field-path").hidden=!visible;
    if(!visible){
      html("field-candles","");
      for(const k of ["path-heading","path-first","path-summary","path-note"])text(k,"");
      return;
    }
    const end=phase==="end", waiting=phase!=="issue", s=a.g2;
    const tail=end?a.h/5:waiting?1:0;
    const bars=Array.from({length:12+tail},(_,i)=>{
      const t=r.t+(i-11)*300000;
      return [t,...tape.get(t)];
    });
    const balanced=s?r.price*(10000+s*7)/(10000-s*7):null;
    const last=end&&a.end!=null?a.end_price:null;
    const all=bars.flatMap(b=>[b[2],b[3]]).concat([r.price,balanced,last].filter(p=>p!=null));
    const low=Math.min(...all),high=Math.max(...all),span=Math.max(1,high-low);
    const svg=$("field-candles"),w=Math.max(235,svg.clientWidth||550),h=w<540?192:232;
    const left=65,right=w-16,top=17,bottom=h-31;
    const stepPx=(right-left)/(12+a.h/5);
    const x=min=>left+(min+60)/5*stepPx;
    const y=price=>bottom-(price-low+span*.08)/(span*1.16)*(bottom-top);
    const tick=ms=>x((ms-r.t)/60000);
    const line=(x1,y1,x2,y2,color,dash="")=>`<line x1="${x1}" x2="${x2}" y1="${y1}" y2="${y2}" stroke="${color}" stroke-dasharray="${dash||"none"}"/>`;
    const label=(u,v,msg,anchor="middle")=>`<text text-anchor="${anchor}" x="${u}" y="${v}">${msg}</text>`;
    const dot=(t,v,c,k)=>`<circle cx="${tick(t)}" cy="${y(v)}" r="4.4" fill="${c}" stroke="white" stroke-width="1.4"><title>${k} · ${clock(t)} · ${amount(v)}</title></circle>`;
    let chart=waiting?`<rect x="${x(0)}" y="${top}" width="${stepPx}" height="${bottom-top}" fill="#f9e8c5"/>`:"";
    for(const d of [0,.5,1]){
      const value=low+(high-low)*d,at=y(value);
      if(high===low&&d!==.5)continue;
      chart+=line(left,at,right,at,"#dbe3e9")+label(left-5,at+4,amount(value),"end");
    }
    chart+=line(x(0),top,x(0),bottom,"#556677","4 3");
    for(const [t,o,hi,lo,c] of bars){
      const u=tick(t)-stepPx/2,body=stepPx*.58,color=c>=o?"#017264":"#b94641";
      const details=clock(t).slice(0,5)+" 收盘 · 开 "+amount(o)+" 高 "+amount(hi)+" 低 "+amount(lo)+" 收 "+amount(c);
      chart+=`<g data-close="${t}"><title>${details}</title>${line(u,y(hi),u,y(lo),color)}<rect x="${u-body/2}" y="${Math.min(y(o),y(c))}" width="${body}" height="${Math.max(1,Math.abs(y(o)-y(c)))}" fill="${color}" rx="1"/></g>`;
    }
    chart+=line(left,y(r.price),right,y(r.price),"#1b4a79","5 3");
    if(balanced!=null)chart+=line(left,y(balanced),right,y(balanced),"#985706","2 3");
    chart+=label(left,h-9,"−60 分","start")+label(x(0),h-9,"收盘")+label(right,h-9,"+"+a.h+" 分","end");
    chart+=dot(r.quoted,r.price,"#1b4a79","起价");
    if(last!=null)chart+=dot(a.end,last,"#171b2d","到期成交");
    svg.setAttribute("viewBox","0 0 "+w+" "+h);
    svg.setAttribute("height",String(h));
    html("field-candles",chart);
    text("path-heading",clock(r.t).slice(0,5)+" 收盘 · "+a.h+" 分钟 · "+name(s));
    text("path-first","蓝点为起价 "+amount(r.price)+" USDT。"+(s?
      "棕色虚线为该方向扣费打平价 "+amount(balanced)+"，按每边 7 bp 测算。":"该期限 G2 观望，无方向打平价。"));
    let result="签发时已知最近一小时的 12 根收盘，末根收盘价 "+amount(r.ref)+"。";
    if(waiting){
      const wait=bars[12];
      result="收盘后第一根五分钟柱最低 "+amount(wait[3])+"，最高 "+amount(wait[2])+"。";
      if(s){
        const bound=r.price*(1-s*r.limit/10000);
        result+="整柱"+(s*(wait[s===1?3:2]-bound)<=1e-8?"涵盖或越过":"未触及")+"方向撤回界限 "+amount(bound)+"。";
      }
    }
    if(end)result+=" "+(last==null?"缺少到期成交。":
      "黑点是到期成交 "+amount(last)+"。"+(s&&a.truth!=null?"按起价计方向净变动 "+
        bp(10000*s*(last/r.price-1)-7*(1+last/r.price))+"。":""));
    text("path-summary",result);
    text("path-note","图中时间按北京时间。"+(waiting?"浅黄为等待柱，包含签发前数秒，不能单凭整柱认定签发后曾触线。":"当前只画签发前已收盘的行情。")+
      (end?"按签发后 "+a.h+" 分钟取首笔，可能晚于图中末根收盘。":"后续价格已在图中隐藏。")+
      "图中涨跌与条件入场分别核对。");
  }
  multi("path-phase","phase",v=>{phase=v;drawPath()});
  window.addEventListener("resize",()=>{if(tab==="proof")drawPath()});
  function showPoint(){
    drawPath();
    const pos=matches.indexOf(current);
    $("field-choice").disabled=pos<0;
    $("field-prev").disabled=pos<=0;
    $("field-next").disabled=pos<0||pos+1>=matches.length;
    if(pos<0){
      html("field-detail",'<p class="small">当前筛选没有记录。可以切换筛选，或直接点击任一时点。</p>');
      return;
    }
    $("field-choice").value=String(current);
    const r=days[current], a=point(current), ack=f.batches[r.batch-1];
    const proof=anchor("commit/"+ack.commit,"第 "+r.batch+" 批 · "+ack.commit.slice(0,7));
    const link=`<p class="small footerrow">${proof} · ${ack.push?bjt(ack.push,true)+" 北京时间":"缺服务端回执"}</p>`;
    if(!a){
      html("field-detail",`<h3>${bjt(r.t)} 缺测</h3><p>此格没有按时签发，也未补发。保留在计划覆盖分母内，不计作方向判断。</p>${link}`);
      return;
    }
    const [,result]=classification(a);
    const gross=a.end_price==null||!a.g2?null:10000*a.g2*(a.end_price/r.price-1);
    const note=a.group==="split"?"方向分歧":a.g2?groups[a.group]:"未产生可用方向";
    const cancel=a.g2?r.price*(1-a.g2*r.limit/10000):null;
    const side=a.g2===1?"跌至 ":"升至 ";
    const guard=cancel?tag("撤回界限",side+amount(cancel)):"";
    const rule=thresholds[a.level]+" · "+(labels[a.reason]||"观望");
    let block=`<h3>${a.h} 分钟 · ${name(a.g2)} · ${result}</h3><p class="small">${bjt(r.t)} 收盘 · ${note}</p>
      <dl>${tag("签发时刻",clock(r.issued))}${tag("强度与保护",rule)}${tag("起价 / 成交号",amount(r.price)+" / "+r.trade)}
       ${tag("签发时价龄",((r.issued-r.quoted)/1000).toFixed(3)+" 秒")}${guard}
       ${tag("公布状态",r.timely?"早于最短到期":"未证明早于到期")}
       ${tag("开盘前回执",r.before?"早于下一根开盘":"无开盘前证明")}
       ${tag("应结时刻",clock(a.due))}${tag("到期成交时刻",clock(a.end))}
       ${tag("到期价 / 成交号",a.end_id?amount(a.end_price)+" / "+a.end_id:"—")}
       ${tag("实际涨跌",a.truth==null?"未核":a.truth>0?"上涨":a.truth<0?"下跌":"持平")}
       ${tag("方向净变动",bp(a.truth==null||gross==null?null:gross-7*(1+a.end_price/r.price)))}</dl>
       <p class="small wide">30 分钟 C1 入场检查 · ${reasons[r.tag]||"待核验"}。</p>`;
    for(const p of getPlans(current)){
      const isFill=p.status==="filled";
      block+=`<div class="invoice"><b>${modalities[p.model]} · ${name(p.side)} · ${reached(p)}</b>
       <p class="small">${clock(p.open_at).slice(0,5)} 首笔 · 价带 ${amount(p.lower)} 至 ${amount(p.upper)}，触及失效价 ${amount(p.stop)} 即取消或退出。</p>
       <p class="small">首笔 ${amount(p.opening)}${isFill?" · 目标 "+amount(p.target)+" · 退出 "+amount(p.exit)+" · 净 "+bp(p.net):" · 未计入开仓"}</p></div>`;
    }
    html("field-detail",block+link+`<p class="small">${anchor("blob/"+ack.commit+path+"issues/"+r.t+".json.gz","签发原件")}${a.end_id?" · "+anchor("blob/"+f.tip+path+"results/"+r.t+"-"+a.h+".json","到期取价"):""} · 回执事件 ${ack.event??"未核"}</p>`);
  }
  function choose(i,focus=false){
    if(!Number.isInteger(i)||i<0||i>=days.length)return;
    if(!matches.includes(i)){
      $("field-search").value="all";
      current=i;
      filter();
    } else {
      current=i;
      drawMap();showPoint();
    }
    if(focus)$(key(i))?.focus?.();
  }
  function filter(){
    matches=days.map((_,i)=>i).filter(eligible);
    if(!matches.includes(current))current=matches[0]??-1;
    html("field-choice",matches.length?matches.map((i,k)=>
      `<option value="${i}">${clock(days[i].t).slice(0,5)} · ${k+1} / ${matches.length}</option>`).join(""):'<option>暂无记录</option>');
    drawMap();showPoint();
  }
  function plans(){
    html("field-plans",["c1","original","q1"].map(k=>{
      const v=f.entries[k], a=v.net;
      return `<tr><td>${modalities[k]}</td><td>${v.n}</td><td>${a.n}</td><td>${ratio(a.wins,a.n)}</td><td>${bp(a.mean)}</td><td>${a.pf==null?"—":a.pf.toFixed(2)}</td></tr>`;
    }).join(""));
    if(f.gate_counts){
      const p=f.gate_counts.passed;
      text("field-funnel","按实际签发的 "+p.observed+" 格检查 C1。30 分钟强度达前 2% 的有 "+p.strong+
        " 格，其中 45 分钟也同向 "+p.aligned+" 格，经过冷却剩 "+p.spaced+" 格，仍有名额 "+p.quota+
        " 格，获 G2 确认 "+p.admitted+" 格。开盘前有回执的 C1 计划 "+f.gate_counts.plans_before_open+
        " 个。缺测 "+f.gate_counts.missing+" 格未计为观望。");
    }
    const v=f.entries.c1;
    const why=Object.entries(v.status).filter(([k])=>k!=="filled").map(([k,n])=>terminal[k]+" "+n+" 次").join("，");
    text("field-counts",!v.n?"观察期间没有 C1 条件计划。没有入场样本，无法估计盈利概率。":
      "C1 "+(why?why+"。":"")+(v.net.n?"入场后 30 分钟方向命中 "+ratio(v.hit30,v.net.n)+
      "，目标先到 "+v.target+" 次。每边 15 bp 压力下净均值 "+bp(v.stress.mean)+"。":"没有完成入场的样本。"));
    html("field-order-list",!f.plans.length?"":'<table><thead><tr><th>回看时点</th><th>计划</th><th>方向</th><th>首笔</th><th>结果</th><th>净变动</th></tr></thead><tbody>'+
      f.plans.map(p=>`<tr><td><button data-jump="${(p.t-f.first)/300000}">${clock(p.t).slice(0,5)}</button></td><td>${modalities[p.model]}</td>
       <td>${name(p.side)}</td><td>${amount(p.opening)}</td><td>${reached(p)}</td><td>${bp(p.net)}</td></tr>`).join("")+"</tbody></table>");
  }
  for(const [id,desc,match] of [
    ["field-rejected","前 2% 被拦下",r=>r.tag==="guard"],
    ["field-selected","首条精选",r=>r.calls?.[0].group==="select"]
  ]){
    const at=days.findIndex(match);
    if(at<0)continue;
    text(id,"回看 "+clock(days[at].t).slice(0,5)+" · "+desc);
    $(id).hidden=false;
    $(id).onclick=()=>{
      $("field-search").value="all";
      filter();
      choose(at);
      $("field-search").scrollIntoView?.({block:"center"});
      $("field-choice").focus?.({preventScroll:true});
    };
  }
  $("field-order-list").onclick=e=>{
    if(e.target.dataset.jump==null)return;
    choose(+e.target.dataset.jump);
    $("field-search").scrollIntoView?.({block:"center"});
    $("field-choice").focus?.({preventScroll:true});
  };
  $("field-map").onclick=e=>{if(e.target.dataset.idx!=null)choose(+e.target.dataset.idx,true)};
  $("field-map").onkeydown=e=>{
    if(e.target.dataset.idx==null)return;
    const i=+e.target.dataset.idx;
    const at={ArrowLeft:i-1,ArrowRight:i+1,ArrowUp:i-12,ArrowDown:i+12,Home:0,End:days.length-1}[e.key];
    if(at!=null){e.preventDefault();choose(at,true)}
  };
  $("field-prev").onclick=()=>choose(matches[matches.indexOf(current)-1]);
  $("field-next").onclick=()=>choose(matches[matches.indexOf(current)+1]);
  $("field-choice").onchange=()=>choose(+$("field-choice").value);
  $("field-search").onchange=filter;
  $("sample-method").value=sample;
  $("field-search").value="all";
  $("sample-method").onchange=()=>{sample=$("sample-method").value;describeWindow()};
  multi("field-terms","term",v=>{j=[30,45,60].indexOf(+v);describeWindow();filter()});
  const m=f.prices;
  text("field-timing",m?"共复查 "+m.verified+" 个起始成交编号、"+fmt(m.verified_input_bars)+
    " 根不同的输入行情。签发时价龄中位数 "+(m.age_ms.median/1000).toFixed(3)+" 秒，收盘至签发中位数 "+
    (m.issue_ms.median/1000).toFixed(3)+" 秒。"+f.observed+" 格中有 "+f.before+
    " 格的回执早于下一次开盘。其他方向仍按是否早于最短到期核对。":"对应价格复核结果见研究记录。");
  html("field-files",anchor("tree/"+f.tip+path,"固定版本的完整账本")+" · "+anchor("blob/"+f.tip+path+"closed.json","封存清单"));
  multi("tabs","tab",v=>{
    tab=v;
    $("history").hidden=v!=="history";$("proof").hidden=v!=="proof";
    if(v==="proof"){
      text("subtitle","OKX · 20 小时独立观察已结束，以下为历史记录。");
      text("when",bjt(f.first)+" 至 "+bjt(f.last).slice(11)+" · 北京时间");
      describeWindow();filter();plans();
    }else{
      text("subtitle",baseHeader);describe();
      if(cases[at])drawTape(cases[at],+$("progress").value);
    }
  });
  current=days.findIndex((r,i)=>point(i)?.group==="select");
  if(current<0)current=days.findIndex(r=>!r.missing);
  $("tabs").hidden=false;
  if(window.location?.hash==="#forward")$("tabs").querySelectorAll("button")[1].onclick();
}
if(evidence.proof)renderField(evidence.proof);

const S={mode:'replay',tab:'board',venue:'okx',j:0,i:171,frame:5,ma:true,vol:true,signals:true,
  expanded:false,speed:1,playing:false,filter:'all',page:0,cost:7,sample:'field',loading:false,
  live:{bars:[],rows:[],venue:'okx'}};
const multiple=v=>v<1&&v>=.995?'＜1.00×':fmt(v,2)+'×';
const num=n=>fmt(n,0), labelVenue=v=>v==='bn'?'币安':'OKX';
const labels={quiet:'观望',weak:'普通',split:'分歧',aligned:'同向',select:'精选'};
const reasons={split:'短线与其他模型缺少共识',trend:'近期反向波动触发保护',quote:'起始成交偏离收盘价',conflict:'与 T9 价格结构冲突',agree:'局部方向获得模型确认'};
const gates={strength:'30 分钟强度未进前 2%',alignment:'30 与 45 分钟未同向',range:'波动幅度不足',spacing:'仍在冷却期',quota:'已达日内上限',guard:'方向保护拦截',admitted:'达到研究门槛，仅记录'};
const planLabel={pending_open:'等待开盘',wait_stop:'等待期触线',open_stop:'开盘触线',deviation:'开盘超出价带',entry_confirmed:'模拟入场已确认',awaiting_open_evidence:'核验开盘中',opening_window_elapsed:'开盘证据缺失',filled:'模拟入场'};
const titles={board:'信号看板',history:'信号记录',validation:'策略验证'};
const rank=['低于 50 分位','50–80 分位','80–90 分位','90–98 分位','前 2%'];
let ctx,run;
const isReplay=()=>S.mode==='replay';
const getContext=()=>isReplay()?replay(S.i):S.live;
const arrowLabel=v=>v>0?'多向':v<0?'空向':'观望';
const active=(test)=>test?'active':'';
const heading=(name,title,right='')=>`<div class="head"><h2>${icon(name,21)}${title}</h2>${right}</div>`;
const hrTabs=()=>`<div class="seg small">${H.map((h,j)=>action('h:'+j,h+' 分',active(j===S.j))).join('')}</div>`;
const table=(heads,body,cls='')=>`<div class="scroll"><table class="${cls}"><thead><tr>${heads.map(h=>'<th>'+h+'</th>').join('')}</tr></thead><tbody>${body}</tbody></table></div>`;
const stat=(k,v,cls='')=>`<div class="stat ${cls}"><span>${k}</span><strong>${v}</strong></div>`;
const pair=(a,b)=>`<div class="pair"><span>${a}</span><b>${b}</b></div>`;
const ext=(url,label)=>`<a class="link" href="${url}" target="_blank" rel="noopener noreferrer">${label}</a>`;
const gh='https://github.com/sin199/btc-v18/';
const rootGH=gh+'blob/'+DB.evidence+'/research/shared/v23/confidence/';
function chrome(){
  fill('nav',Object.entries(titles).map(([id,label])=>`<a href="#${id}" class="${active(id===S.tab)}" ${id===S.tab?'aria-current="page"':''}>${icon(id)}${label}</a>`).join(''));
  fill('modes',[['live','实时监测'],['replay','历史回放']].map(([id,label])=>action('mode:'+id,icon(id,17)+label,active(id===S.mode),'aria-pressed="'+(S.mode===id)+'"')).join(''));
  const dark=document.documentElement.dataset.theme==='dark';
  fill('theme',icon(dark?'sun':'moon',20));
  $('theme').title=dark?'切换浅色':'切换深色';$('theme').setAttribute('aria-label',$('theme').title);
  fill('help',icon('help',20));
  Object.keys(titles).forEach(t=>$(t).hidden=t!==S.tab);
  $('market').hidden=S.tab!=='board';$('notice').hidden=S.tab!=='board';
}
function marketHeader(c) {
  const valid=c.bars.length>=289,prices=c.bars.slice(-288);
  const latest=c.price||prices.at(-1)?.close;
  const move=valid?latest/c.bars.at(-289).close-1:null;
  const v=isReplay()?'OKX':select('venue','公开行情来源',[['okx','OKX'],['bn','币安']],S.venue);
  const src=isReplay()?'历史回放':c.price?'实时监测':S.loading?'校验中':'已暂停';
  const pctTag=valid?`<b class="return ${tone(move)}">${sign(100*move)}%</b>`:'';
  const dt=c.row?.t;
  const html=`<div class="instrument">${icon('coin',42)}<div><div class="ticker">BTC/USDT <span>永续</span></div>
    <div class="venue">${v} <em></em> ${c.venue==='bn'?'BTCUSDT':'BTC-USDT-SWAP'}</div></div></div>
    <div class="price"><strong>${fmt(latest)}</strong><span>${pctTag} ${valid?'24h':''}</span></div>
    <div class="quotes">${stat('24h 最高',valid?fmt(Math.max(...prices.map(x=>x.high))):'—')}${stat('24h 最低',valid?fmt(Math.min(...prices.map(x=>x.low))):'—')}${stat('24h 成交量 · BTC',valid?num(prices.reduce((s,b)=>s+b.volume,0)):'—')}</div>
    <div class="when"><strong class="${isReplay()?'purple':c.price?'pos':'neutral'}">${icon(isReplay()?'replay':'radio',17)} ${src}</strong>
    <div>${dt?(isReplay()?day(dt)+' '+time(dt):time(c.now,true))+' 北京时间':'仅模拟 · 公开行情'}</div></div>`;
  if (document.activeElement?.id==='venue' && $('market')._value!==html) {
    const current=$('venue');
    if (current.value===c.venue) current.blur();
  }
  fill('market',html);
  const warn=invalidStore?'本机账本存在异常，请先导出记录。':memoryOnly?'浏览器存储不可用，关闭页面后本次监测记录将丢失。':'';
  fill('notice',!isReplay()&&(c.message||warn)?`<div class="warning">${icon('alert')}<span>${c.message||warn}</span>${c.message&&!restricted.has(c.venue)?action('refresh','重新连接','btn'):''}${action('mode:replay','历史回放','link')}</div>`:'');
}
function chartControls() {
  fill('snapshot',icon('save',18));$('snapshot').disabled=!ctx?.row?.calls;
  fill('chartIcon',icon('chart',22));fill('layers',icon('layers',19));
  fill('frames',[5,15,60].map(n=>action('frame:'+n,n===60?'1 小时':n+' 分',active(S.frame===n),'aria-pressed="'+(S.frame===n)+'"')).join(''));
  fill('expand',icon(S.expanded?'shrink':'expand',18));
  $('expand').title=S.expanded?'退出全屏':'放大图表';$('expand').setAttribute('aria-label',$('expand').title);
  $('chartPanel').classList.toggle('expanded',S.expanded);
  document.body.classList.toggle('full',S.expanded);
  fill('options',[['ma','EMA 7 / 25'],['vol','成交量'],['signals','5 分钟信号标记']].map(([k,label])=>action('opt:'+k,label+(S[k]?icon('check',17):''),active(S[k]))).join(''));
}
function transport() {
  if (!isReplay()) {
    const t=ctx.row?.t;
    fill('transport',`<div class="monitor">${icon('live',22)}<span>${t?'收盘 '+time(t)+'　·　下次计算 '+time(t+STEP):'正在等待有效报价'}</span>${action('mode:replay','查看归档','link')}</div>`);return;
  }
  if(!$('progress')){
    fill('transport',`<div class="controls"><div class="player">
      ${tool('prev','prev','上一根')}<button id="play" data-do="play"></button>${tool('next','next','下一根')}</div>
      <div class="playTime"></div><div class="slider"><input id="progress" aria-label="回放时点" type="range" min="0" max="239" value="${S.i}"></div>
      <button data-do="speed" id="speed" title="调整播放速度"></button>
      ${select('jump','定位信号案例',[['','关键时点'],[16,'02:20 首次签发'],[55,'05:35 保护观望'],[58,'05:50 精选空向'],[87,'08:15 条件计划'],[102,'09:30 条件计划'],[108,'10:00 条件计划'],[171,'15:15 三档同向'],[239,'20:55 最后签发']],'')}</div>`);
  }
  $('progress').value=S.i;
  $('progress').style.setProperty('--pct',pct(S.i/239));
  $('progress').setAttribute('aria-valuetext',time(REPLAY[S.i].t));
  document.querySelector('.playTime').innerHTML='<b>'+time(REPLAY[S.i].t)+'</b><small>'+(S.i+1)+' / 240</small>';
  fill('play',icon(S.playing?'pause':'play',18));$('play').title=S.playing?'暂停':'播放';
  $('play').setAttribute('aria-label',$('play').title);
  fill('speed',S.speed+'×');
  document.querySelector('[data-do="prev"]').disabled=S.i===0;
  document.querySelector('[data-do="next"]').disabled=S.i===239;
}
function gauge(c) {
  const n=!activeSide(c)||c.group==='split'||!Number.isInteger(c.level)?0:c.level+1;
  const label=n?['较弱','一般','中等','较强','强'][n-1]:c?.group==='split'?'分歧':'暂无';
  const point=a=>[68+54*Math.cos(a),67+54*Math.sin(a)].join(' ');
  const arc=i=>`<path d="M ${point(Math.PI+i*Math.PI/5+.096)} A 54 54 0 0 1 ${point(Math.PI+(i+1)*Math.PI/5-.096)}" fill="none" stroke="${i<n?'var(--accent)':'var(--track)'}" opacity="${i<n?.5+.125*i:1}" stroke-linecap="round" stroke-width="8"/>`;
  return `<div class="gauge"><svg viewBox="0 0 136 79" aria-label="信号强度 ${label}" role="img">${[0,1,2,3,4].map(arc).join('')}<text x="68" y="50" fill="var(--ink)" text-anchor="middle" font-size="20" font-weight="700">${label}</text><text x="68" y="70" text-anchor="middle" fill="var(--muted)" font-size="13">信号强度</text></svg></div>`;
}
function directionCard(r) {
  const c=r?.calls?.[S.j],side=activeSide(c),b=c&&band(c,r.venue);
  const head=heading('radio','方向信号',tool('proof','info','查看判定依据'));
  const list=H.map((h,j)=>{
    const it=r?.calls?.[j];
    return action('h:'+j,`<span>${h} 分钟</span>${it?badge(activeSide(it)):'<b>—</b>'}`,active(S.j===j),'aria-pressed="'+(j===S.j)+'"');
  }).join('');
  const note=!c?(r?.missing?'当时未签发，保留缺失':'等待可用行情'):
    c.withdrawn?'本期限已撤回，原判断保留计分':
    !side?reasons[c.reason]||'未通过方向筛选':
    c.group==='split'?'C1 与 G2 方向分歧':!c.group?'当前强度缺失':
    'C1 同向 · '+rank[c.level];
  const status=!c?r?.missing?'未签发':'暂无信号':c.withdrawn?'已撤回':dir(side);
  const result=b?`<div class="ref"><div>${icon('validation',17)} 同档历史命中率 ${tool('band','info','查看分档与区间')}</div><span>${num(b.hits)} / ${num(b.n)}</span><b>${pct(b.rate)}</b></div>`:`<div class="ref">${c?.withdrawn?'已触及方向保护价':'当前没有可对照的方向分组'}</div>`;
  const subtitle=r?.preview?'观察快照 · 未签发':isReplay()?'历史签发':'本机签发';
  fill('direction',`${head}<div class="bias"><div><div class="mainSide ${tone(side)}">${c?icon(trend(side),36):''}${status}</div><div class="sub">${note}</div></div>${gauge(c)}</div>
    <div class="horizons" ${isReplay()?'':'id="liveStrip"'}>${list}</div>${result}
    <div class="bounds">${stat(r?.preview?'观察价':'起始价',fmt(r?.price))}${stat('方向失效价',fmt(limitPrice(r,side)))}${stat('到期时间',time(c?.due,true))}</div>
    <div class="signalMeta">${c?`<span>${icon('clock',15)} ${subtitle} ${r.issued?time(r.issued,true):''}</span>${action('proof','判定依据','link')}`:note}</div>`);
}
function paperSummary(p) {
  const review=p.review;
  const ready=review?.status==='done';
  const unit=Math.abs(p.opening-p.stop);
  const stat=ready?'已结算':review?.status==='gap'?'中途数据不符':'等待完整路径与到期核验';
  return `<div class="paper"><h3>模拟退出对照 · ${stat}</h3>
    ${pair('1R / 2R 目标',fmt(p.opening+p.side*unit,2)+' / '+fmt(p.opening+p.side*2*unit,2))}
    ${pair('到期时间',time(p.deadline))}
    ${ready?Object.entries(Paper.modes).map(([id,title])=>pair(title,sign(review.paths[id].netBp)+' bp')).join(''):''}
    <p>1R 为入场价到初始失效价的距离。比较固定 2R、1R 减半后等 2R 及减半后移动止损。按已确认五分钟柱复核，同柱冲突按止损优先。每边计手续费 5、价差 1、滑点 1 bp。</p></div>`;
}
function planSummary(p) {
  const waiting=['pending_open','awaiting_open_evidence'].includes(p.status),filled=p.status==='entry_confirmed';
  const stop=p.status==='wait_stop'||p.status==='open_stop';
  return `<div class="planBox"><div class="spread"><strong class="${tone(p.side)}">${time(p.t)}　${arrowLabel(p.side)}计划</strong><b>${planLabel[p.status]||'待核验'}</b></div>
  ${pair('允许价带',fmt(p.lower,2)+' – '+fmt(p.upper,2))}${pair('失效价',fmt(p.stop,2))}
  ${pair('核验开盘',time(p.open_at))}${!waiting&&p.opening?pair('开盘首笔',fmt(p.opening)):''}
  ${filled?pair('参考目标',fmt(p.opening*(1+p.side*.0045),2)):''}
  <div class="explain">${waiting?'等待期触线即取消。首笔须在允许范围内，止损边界不含，目标相对首笔顺向 0.45%。':filled?'原版固定目标仅供参考，下方另列按风险距离计算的模拟退出。':stop?'已触及失效价，取消模拟入场。':p.status==='deviation'?'开盘偏离参考价超过 0.15%，取消模拟入场。':'缺少首笔成交证明，未确认入场。'}</div>${filled?paperSummary(p):''}</div>`;
}
function entryCard(r) {
  const p=r?.plan,extra=r?.extra||EXPLAIN[r?.t],scores=extra?.scores;
  const wait=p && ['pending_open','awaiting_open_evidence'].includes(p.status);
  const label=wait?'等待确认':p?.status==='entry_confirmed'?'模拟已确认':p?'已取消':!scores?'未评估':'等待机会';
  const bySide=(key,name)=>{
    const s=scores[key],v=s.joint/s.cut;
    return `<div class="score"><span>${name}</span><div><i class="${key}" style="width:${pct(Math.min(v,1))}"></i></div><b>${multiple(v)}</b></div>`;
  };
  const prior=ctx.rows.filter(x=>x.plan&&x.t<r?.t).at(-1);
  const problem=ctx.planWarning||(!scores?(r?.missing?'本时点没有原始签发记录。':'需要完整的 1,152 根已收盘 K 线。'):
    {below_or_tie:(Math.max(...Object.values(scores).map(x=>x.joint/x.cut))>=1?'两侧得分打平，未产生计划。':'多空两侧均未达到触发门槛。'),cooldown:'仍在 30 分钟冷却期。',quota:'当日已达 3 次上限。'}[extra.reason]);
  fill('entry',heading('target','入场计划',`<span class="status ${wait?'focus':''}">${icon(wait?'clock':p?'shield':'clock',16)}${label}</span>`)+
    `<div class="entryBody">${p?planSummary(p):''}${scores?`<div class="spread"><span>条件得分 / 触发门槛 ${tool('gates','info','了解入场门槛')}</span><b>触发 ≥ 1.00×</b></div>
    ${bySide('long','多向')}${bySide('short','空向')}`:''}
    ${!p?`<div class="explain">${problem||'尚未确认计划。'}</div>`:''}
    ${r?.tag?`<div class="gate">${icon('shield',17)}<span>C1 研究筛选 · ${gates[r.tag]||'未通过'}</span></div>`:''}
    ${prior&&!p?`<div class="lastPlan"><span>上次计划　${time(prior.t)} ${arrowLabel(prior.plan.side)}</span>${action('row:'+prior.t,planLabel[prior.plan.status]+' · 详情','link')}</div>`:''}
    ${isReplay()&&p?action('next','查看下一根','btn wide'):!p?action('gates','查看触发与取消规则','link criteria'):''}</div>`);
}
function outcome(c,r) {
  if (!c?.g2) return '—';
  if(!c.end)return r.live&&Date.now()>c.due+15000?'待复核':'待到期';
  const hit=c.truth===c.g2;
  return `<span class="outcome ${hit?'pos':'neg'}">${icon(hit?'tick':'cross',15)}${hit?'命中':'未中'}</span>`;
}
function rowMarkup(r,more=false) {
  const c=r.calls?.[S.j],v=net(r,c);
  const at=more&&r.live?day(r.t).slice(5)+' '+time(r.t):time(r.t);
  return `<tr data-do="row:${r.t}"><td><button class="timeLink" data-do="row:${r.t}">${at}</button></td><td>${fmt(r.price)}</td>
    <td>${c?badge(c.g2):'缺失'}${c?.withdrawn?' · 已撤回':''}</td>
    <td>${c?.g2?`<span class="classLabel ${c.group}">${labels[c.group]||'—'}</span>`:'—'}</td>
    <td>${r.plan?arrowLabel(r.plan.side)+' · '+planLabel[r.plan.status]:r.calls?(r.live?'无计划记录':'未触发'):'—'}</td>
    ${more?'<td>'+fmt(c?.end_price)+'</td>':''}<td>${outcome(c,r)}</td>${more?`<td class="${tone(v)}">${v==null?'—':sign(v)}</td>`:''}
  </tr>`;
}
function recordsTable(rows,more=false) {
  return rows.length?table(['时点','起始价',H[S.j]+' 分方向','C1 分档','入场计划',...(more?['到期价']:[]),'方向结果',...(more?['净变动 · bp']:[])],
    rows.map(r=>rowMarkup(r,more)).join(''),'rows'):
    '<div class="empty">暂无符合条件的记录</div>';
}
function renderBoard(){
  if(S.tab!=='board') return;
  ctx=getContext();
  if(!isReplay()&&ctx.price&&(!session?.clock()||session.clock()>=ctx.expires)) {
    paused('报价已过期，等待重新核验');return;
  }
  marketHeader(ctx);chartControls();directionCard(ctx.row);entryCard(ctx.row);transport();
  plotChart(ctx);
  const last=ctx.rows.slice(-5).reverse();
  fill('recent',heading('list','最近信号',action('log','全部记录','link'))+recordsTable(last)+
    `<div class="caption">${isReplay()?'回放仅展示截至游标的结果。全部记录包含完整封存结果。':'按本机首次可见时记录。过期、后台与关页期间不补发。'}</div>`);
}
function filtered() {
  return (isReplay()?REPLAY:records(S.venue)).filter(r=>{
    const c=r.calls?.[S.j];
    return ({all:true,long:c?.g2===1,short:c?.g2===-1,quiet:c?.g2===0,
      select:c?.group==='select',plan:!!r.plan,missing:!c,win:c?.g2&&c.end&&c.truth===c.g2,loss:c?.g2&&c.end&&c.truth!==c.g2})[S.filter];
  }).slice().reverse();
}
function pageBar(count) {
  const pages=Math.ceil(count/12)||1;
  return `<div class="pageBar"><span>共 ${num(count)} 条</span><div>${action('page:0','首页','',S.page===0?'disabled':'')}${action('page:'+(S.page-1),'上页','',S.page===0?'disabled':'')} ${S.page+1} / ${pages} ${action('page:'+(S.page+1),'下页','',S.page>=pages-1?'disabled':'')}${action('page:'+(pages-1),'末页','',S.page>=pages-1?'disabled':'')}</div></div>`;
}
function renderLog() {
  const rows=filtered(),s=statistics(rows,S.j);
  const details=isReplay()?'2026-12-31 · 北京时间 01:00–20:55 · OKX 完整归档，含回放游标后的结果':
    labelVenue(S.venue)+' · 此浏览器的本机记录，切回信号看板继续监测';
  const opts=select('filter','筛选信号',[['all','全部记录'],['long','偏多'],['short','偏空'],['quiet','观望'],['select','精选'],['plan','条件计划'],['missing','缺少方向记录'],['win','方向命中'],['loss','方向未中']],S.filter);
  fill('history',`<div class="pageTitle"><div><h1>信号记录</h1><p>${details}</p></div>${action('csv',icon('save')+' 导出 CSV','btn',!rows.length?'disabled':'')}</div>
    <article class="summary">${stat('筛选时点',rows.length)}${stat('已签发',s.issued)}${stat('给出方向',s.shown)}
    ${stat('命中 / 已结算',s.hits+' / '+s.n)}${stat('方向命中率',pct(s.hits/s.n))}${stat('变动覆盖双边费用',s.positive+' / '+s.n)}</article>
    <article>${heading('history','逐条复核','<div class="filters">'+hrTabs()+opts+'</div>')}
    ${recordsTable(rows.slice(S.page*12,S.page*12+12),true)}${pageBar(rows.length)}
    <div class="caption">点击时点核对三档方向和取价证据。方向净变动按起止成交各扣 7 bp，不代表计划实际成交。观望不计命中，撤回仍核原信号。</div></article>`);
}
const ratio=(n,d)=>num(n)+' / '+num(d);
const annual=j=>DB.bands['okx-year'].scores[H[j]];
function bandsTable(venue,j) {
  const all=DB.bands[venue==='bn'?'bn-hold90':'okx-year'].scores[H[j]].counts;
  return table(['C1 与 G2','命中 / 给出方向','命中率',...(venue==='okx'?['95% 区间']:[])],
    ['split',0,1,2,3,4].map(k=>{
      const b=all[k];
      return `<tr><td>${k==='split'?'方向分歧':'同向 · '+rank[k]}</td><td>${ratio(b.hits,b.n)}</td><td><b>${pct(b.rate)}</b></td>${b.ci?'<td>'+b.ci.map(n=>pct(n)).join(' – ')+'</td>':''}</tr>`;
    }).join(''));
}
function renderValidation() {
  const j=S.j, h=H[j],s=statistics(REPLAY,j,S.cost),counts=annual(j).counts;
  const selected=counts[3].n+counts[4].n,hits=counts[3].hits+counts[4].hits;
  const trialList=DB.trials.slice().reverse();
  const filled=trialList.filter(x=>x.status==='filled'),key=S.cost===7?'net':'stress';
  const wins=filled.filter(x=>+x[key]>0).length,avg=filled.reduce((n,x)=>n+Number(x[key]),0)/filled.length;
  const pf=filled.reduce((n,x)=>n+Math.max(0,+x[key]),0)/-filled.reduce((n,x)=>n+Math.min(0,+x[key]),0);
  const tabs=`<div class="seg small">${[7,15].map(f=>action('fees:'+f,'单边 '+f+' bp',active(S.cost===f))).join('')}</div>`;
  const archives=H.map((h,j)=>{
    const a=statistics(REPLAY,j,S.cost);
    return `<tr><td>${h} 分钟</td><td>${ratio(a.hits,a.n)} · ${pct(a.hits/a.n)}</td><td>${ratio(a.d1,a.n)}</td><td>${ratio(a.correct,a.selected)}</td><td>${ratio(a.positive,a.n)}</td><td class="${tone(a.sum)}">${sign(a.sum/a.n)} bp</td></tr>`;
  }).join('');
  const cand=table(['北京时间','方向','起点参考价','失效价','开盘首笔','状态','退出价','净变动 · bp'],
    trialList.slice(S.page*12,S.page*12+12).map(x=>`<tr><td>${stamp(+x.t).slice(0,-3)}</td><td>${badge(+x.side)}</td><td>${fmt(x.reference)}</td><td>${fmt(x.stop,2)}</td><td>${fmt(x.opening)}</td><td>${planLabel[x.status]||x.status}</td><td>${x.exit?fmt(x.exit,2):'—'}</td><td class="${tone(+x[key])}">${x[key]?sign(+x[key]):'—'}</td></tr>`).join(''));
  fill('validation',`<div class="pageTitle"><div><h1>策略验证</h1><p>OKX · BTC-USDT-SWAP　|　区分判断方向、模拟入场和交易成本</p></div>${hrTabs()}</div>
  <article class="summary">
    ${stat(h+' 分 · 年度 G2',pct(counts.g2.rate))}${stat('年度 C1 精选',pct(hits/selected))}${stat('年度精选覆盖',pct(selected/annual(j).total))}
    ${stat('前瞻 G2 命中',ratio(s.hits,s.n))}${stat('前瞻 C1 精选命中',ratio(s.correct,s.selected))}${stat('前瞻模拟入场','0 笔')}</article>
  <article>${heading('shield','20 小时前瞻核验',tabs)}
    <p>2026-12-31 北京时间 01:00 至 20:55。共 240 格，签发 224 格，缺失 16 格。每份回执都早于首次到期，其中 47 份早于下一次开盘。</p>
    ${table(['期限','G2 命中','同批 D1 命中','C1 精选命中','顺向超过费用','净均变动'],archives)}
    <p>三个期限的精选是同一次空向，全部判错。同批时点 D1 命中更多，暂时无法确认强度筛选能提高未来正确率。C1 没有生成计划，原版的 3 个计划全部取消。未产生入场盈利率分母。</p>
    <div class="examples">${action('seek:55','保护观望 · 05:35','btn')}${action('seek:58','精选空向 · 05:50','btn')}${action('seek:87','等待期触线 · 08:15','btn')}${action('seek:102','开盘偏离 · 09:30','btn')}</div>
    <div class="caption">各期限及连续签发取样重叠。净变动按起价与到期成交额分别扣 ${S.cost} bp，无资金费及额外冲击。1 bp = 0.01%。</div></article>
  <div class="validationGrid"><article>${heading('validation',h+' 分钟 · 年度强度分档')}
    ${bandsTable('okx',j)}
    <p>2025-12-16 至 2026-12-15，按 UTC 开盘日滚动检验。${num(annual(j).total)} 格中精选 ${ratio(hits,selected)}。区间基于七日分块抽样。历史采用收盘价，前瞻采用实际签发时的成交价。</p></article>
  <article>${heading('target','C1 入场模拟',tabs)}
    <p>固定 30 分钟研究门槛。268 个候选中，26 个等待期触线，11 个开盘超出价带，231 个模拟入场。</p>
    <div class="metrics">${stat('扣费盈利',ratio(wins,filled.length))}${stat('净均变动',sign(avg)+' bp',tone(avg))}${stat('盈利因子',fmt(pf,3))}</div>
    <p>年度模拟未覆盖成本。C1 只作强度参考，入场计划沿用独立的原版模型。当前结果不支持按强度直接入场。</p>
    <div class="examples">${action('trials',S.sample==='trials'?'收起候选明细':'查看 268 个候选','btn')}${action('trialcsv',icon('save')+' CSV','link')}</div></article></div>
  ${S.sample==='trials'?`<article id="trials">${heading('list','年度 C1 候选',tabs)}${cand}${pageBar(trialList.length)}</article>`:''}
  <article class="sources">${heading('book','模型与证据')}
    <div>${ext(rootGH+'HISTORY.md','年度检验')}${ext(rootGH+'FORWARD.md','前瞻核验')}${ext(gh+'pull/18','C1 研究分支')}${ext('https://btc-v23-trade-desk.daring-stoat-1533.chatgpt.site/research.html','B14 研究记录')}${ext('https://btc-v23-direction.daring-stoat-1533.chatgpt.site/','原方向站')}</div></article>`);
}
function openDialog(title,body) {
  pause();
  const d=$('modal');
  d.innerHTML=`<div class="head"><h2 id="dialogTitle">${title}</h2>${tool('close','close','关闭')}</div><section>${body}</section>`;
  if(!d.open)d.showModal();
  d.scrollTop=0;
}
function details(t) {
  const r=(S.tab==='history'?(isReplay()?REPLAY:records(S.venue)):ctx.rows).find(x=>x.t===t);
  if (!r)return;
  const batch=DB.batches.find(b=>b.batch===r.batch);
  const known=batch&&(S.tab==='history'||batch.push+999<=ctx.now);
  const proof=known?pair('GitHub 回执',ext(gh+'commit/'+batch.commit,time(batch.push,true)+' · '+batch.commit.slice(0,7)))+
    pair('回执时间范围',r.before?'早于下一次开盘':'早于首次到期')+pair('事件编号',batch.event):
    !r.live&&r.issued?pair('GitHub 回执','游标时尚未收到'):'';
  openDialog(time(r.t)+' · 信号明细',`<p>${day(r.t)} 北京时间　·　${labelVenue(r.venue)}　·　${r.live?'本机记录':'归档回放'}</p>
    ${r.calls?`<div class="facts">${pair('签发时间',time(r.issued,true))}${pair('起价 / 交易编号',fmt(r.price)+' / '+r.trade)}${proof}</div>
    ${table(['期限','G2 方向','C1 分档','到期价','结果','净变动'],r.calls.map(c=>`<tr><td>${c.h} 分</td><td>${dir(c.g2)}${c.withdrawn?' · 撤回':''}</td><td>${labels[c.group]||'—'}</td><td>${fmt(c.end_price)}</td><td>${outcome(c,r)}</td><td>${net(r,c)===null?'—':sign(net(r,c))+' bp'}</td></tr>`).join(''))}
    <div class="facts">${r.calls.map(c=>pair(c.h+' 分 · '+time(c.due,true),c.end?time(c.end,true)+' / '+c.end_id:'待核验')).join('')}</div>
    <p>以上为到期时间、实际取价时间和成交编号。方向净变动按每边 7 bp 计费，仅作对照。</p>`:'<p>当时没有签发方向，保留空缺。</p>'}
    ${r.plan?planSummary(r.plan):''}
    ${!r.live?action('seek:'+r.i,'从此处回放','btn primary wide'):''}`);
}
function proof() {
  const r=ctx.row,c=r?.calls?.[S.j],x=r?.extra||EXPLAIN[r?.t],j=S.j;
  if(!c)return openDialog('判定依据','<p>当前没有可核验的方向。缺失时点不回填。</p>');
  openDialog(H[j]+' 分钟 · 判定依据',`<p>${r.preview?'临时观察，未计入本机签发。':stamp(r.issued)+' 北京时间'}　·　${labelVenue(r.venue)}</p>
    <div class="facts">${pair('D1 原始模型',badge(c.d1))}${pair('D6 趋势模型',badge(x?.d6[j]))}${pair('L1 局部模型',badge(x?.local[j]))}
    ${pair('G2 初始方向',badge(c.g2))}${pair('C1 对照',c.c1?dir(c.c1)+' · '+rank[c.level]:'缺少分档')}
    ${pair('反向保护距离',fmt(r.limit)+' bp')}${pair('当时收盘价',fmt(r.ref))}</div>
    <p>${reasons[c.reason]}。${c.withdrawn?'此方向现已撤回。':''}L1 至少需要 D1 或 D6 同向，并通过价格保护。${r.live?'实时模式还用 T9 拦截结构冲突。':'封存记录维持当时规则，未追加 T9 过滤。'}</p>
    <p>保护距离按最近 12 根五分钟平均振幅确定，限制在 15–45 bp。实时签发后至下一根收盘，前台采样到反向触线才撤回。归档只显示起始判断。</p>
    ${action('band','查看历史分档','btn')}`);
}
function info(which) {
  if (which==='band')return openDialog('C1 强度与历史频率',`<p>${labelVenue(ctx.venue)} · ${H[S.j]} 分钟 · ${ctx.venue==='okx'?'年度滚动检验':'末 90 天历史检验'}。只统计相同方向关系与分档。未给方向的时点没有命中率。</p>
    ${bandsTable(ctx.venue,S.j)}<p>强度为模型绝对分数在训练末 30 日的相对位置。精选需与 G2 同向且位于前 10%。历史同档频率无法代表这一次的胜率。不同期限和相邻样本有重叠。</p>${action('validate','查看前瞻与扣费结果','btn')}`);
  if(which==='gates')return openDialog('入场计划如何触发',`<h3>原版条件模型</h3>
    <p>每 5 分钟收盘判断一次。多空分别计算提前启动得分与条件入场得分的乘积，再除以各自冻结门槛。较高一侧达到 1.00 倍且不打平才成为候选。两次信号至少间隔 30 分钟，每个 UTC 开盘日最多 3 次。实时结构反向时 T9 拦截计划。</p>
    <h3>下一次开盘核验</h3><p>等待一根 5 分钟 K 线，期间触及失效价即取消。用下一次开盘 15 秒内的相邻成交核实首笔。偏离收盘价超过 0.15%、越过失效价或无法取证均不确认。失效距离按最近三根高低点限制在 0.15% 至 0.45%。目标为开盘价顺向 0.45%，观察至信号后 60 分钟。</p>
    <h3>C1 研究筛选</h3><p>30 分钟强度取前 2%，另看 45 分钟同向、冷却、名额和 G2 确认。历史扣费后均值为负，该筛选只供核验，不派发入场计划。</p>
    ${action('seek:102','回放 09:30 条件计划','btn primary')}`);
  openDialog('使用 V23 信号台',`<h3>查看信号</h3>
    <p>点击 30、45、60 分钟切换方向。方向与入场计划独立判断，可以方向一致但没有入场机会。强度来自 C1 分档，只代表历史排序。</p>
    <h3>历史回放</h3><p>默认停在 2026 年 12 月 31 日 15:15 的三档同向案例。拖动时间条，或点“关键时点”查看精选和取消。圆形标记表示原版条件计划或 C1 精选。价格栏用当时成交，K 线按已确认收盘，24 小时统计取最近 288 根收盘柱。切换图表周期不会改变模型的 5 分钟输入。所有时间均为北京时间。</p>
    <h3>实时监测</h3><p>在浏览器前台读取 OKX 或币安公开成交。保持方向卡三个期限在可见区域，收盘 90 秒内仅首次绘制且逐笔报价不超过 5 秒时记录。错过窗口后仅展示观察快照，快照可随报价变化，无法计入命中率。切页或后台会暂停采样，可能错过盘中触线或入场。</p>
    <p>本机账本只留在当前浏览器与地址。到期按同所 15 秒内相邻逐笔核对，无法证明则保留未核验。记录不等于第三方提前存证。仅供公开行情模拟，不接入账户、不下单。</p>
    ${action('gates','入场规则','btn')} ${action('validate','策略验证','btn')}`);
}
function download(data,filename){
  const safe=x=>{const s=String(x??'');return '"'+(/^[=+@-]/.test(s)&&!Number.isFinite(+s)?"'":'')+s.replaceAll('"','""')+'"';};
  const content='\ufeff'+data.map(r=>r.map(safe).join(',')).join('\r\n');
  const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([content],{type:'text/csv;charset=utf-8'}));
  a.download=filename;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
}
function exportRecords(){
  const all=[['来源','交易所','收盘北京时间','签发时间毫秒','起价','成交编号','期限分钟','D1','G2','撤回','C1方向','C1档','分组','到期毫秒','取价毫秒','成交编号','到期价','方向命中','净变动bp(单边7)','计划方向','计划状态','GitHub提交']];
  for(const r of filtered()) for(const [j,h] of H.entries()) {
    const c=r.calls?.[j];
    all.push([r.live?'本机':'封存',r.venue,stamp(r.t),r.issued,r.price,r.trade,h,c?.d1,c?.g2,c?.withdrawn,c?.c1,c?.level,c?.group,c?.due,c?.end,c?.end_id,c?.end_price,
      c?.g2&&c.end?Number(c.truth===c.g2):'',net(r,c),r.plan?.side,r.plan?.status,DB.batches.find(x=>x.batch===r.batch)?.commit]);
  }
  download(all,'V23-'+S.mode+'-'+S.filter+'-'+H[S.j]+'m.csv');
}
function pause() { clearInterval(run);S.playing=false;if(S.tab==='board'&&isReplay())transport(); }
function play() {
  clearInterval(run);
  if(S.i===239) S.i=0;
  S.playing=true;renderBoard();
  run=setInterval(()=>{S.i++;if(S.i>=239)pause(); renderBoard();},1400/S.speed);
}
function render(){
  chrome();
  if(S.tab==='board')renderBoard();
  else if(S.tab==='history')renderLog();
  else renderValidation();
}
function closeDialog(){if($('modal').open)$('modal').close();}
function goto(tab) {
  pause();closeDialog();endSession();
  S.expanded=false;document.body.classList.remove('full');
  S.tab=Object.hasOwn(titles,tab)?tab:'board';
  S.filter='all';S.page=0;
  $('options').hidden=true;
  if(location.hash.slice(1)!==S.tab) { try { history.replaceState(null,'','#'+S.tab); } catch {} }
  document.title=titles[S.tab]+' · V23 BTC';
  if(S.tab==='board'&&!isReplay()) {chrome();activate();}else render();
  window.scrollTo(0,0);
}
function seek(i) {
  S.mode='replay';S.i=Math.min(239,Math.max(0,i));S.frame=5;
  goto('board');
}
function act(key) {
  const [a,id]=key.split(':'),i=Number(id);
  switch(a) {
    case 'mode': S.mode=id;goto('board');break;
    case 'theme':{
      const d=document.documentElement;
      d.dataset.theme=d.dataset.theme==='dark'?'light':'dark';
      try{localStorage.setItem('v23-theme',d.dataset.theme);}catch{}
      chrome();break;
    }
    case 'h': S.j=i;S.page=0;render();break;
    case 'seek': seek(i);break;
    case 'prev':case 'next':
      pause();S.i=Math.max(0,Math.min(239,S.i+(a==='prev'?-1:1)));renderBoard();break;
    case 'play': S.playing?pause():play();break;
    case 'speed': S.speed=S.speed===4?1:S.speed*2;S.playing?play():transport();break;
    case 'frame':S.frame=i;chartControls();plotChart(ctx);break;
    case 'layers':$('options').hidden=!$('options').hidden;$('layers').setAttribute('aria-expanded',!$('options').hidden);break;
    case 'opt': if(['ma','vol','signals'].includes(id)){S[id]=!S[id];chartControls();plotChart(ctx);}break;
    case 'expand':S.expanded=!S.expanded;chartControls();plotChart(ctx);break;
    case 'row': details(i);break;
    case 'proof':proof();break;
    case 'help':case 'band':case 'gates':info(a);break;
    case 'close':closeDialog();break;
    case 'log':goto('history');break;
    case 'validate':goto('validation');break;
    case 'page':S.page=i;render();if(S.tab==='validation')$('trials')?.scrollIntoView();else window.scrollTo(0,0);break;
    case 'fees':S.cost=i;renderValidation();break;
    case 'trials':S.sample=S.sample==='trials'?'field':'trials';S.page=0;renderValidation();$('trials')?.scrollIntoView();break;
    case 'snapshot':saveImage();break;
    case 'csv':exportRecords();break;
    case 'trialcsv':download([Object.keys(DB.trials[0]),...DB.trials.map(r=>Object.values(r))],'V23-p98.csv');break;
    case 'refresh':activate();break;
  }
}
document.addEventListener('click',e=>{
  const node=e.target.closest('[data-do]');
  if(!e.target.closest('.pop')){$('options').hidden=true;$('layers').setAttribute('aria-expanded','false');}
  if(node&&!node.disabled)act(node.dataset.do);
  else if(e.target===$('modal')) {
    const b=$('modal').getBoundingClientRect();
    if(e.clientX<b.left||e.clientX>b.right||e.clientY<b.top||e.clientY>b.bottom)closeDialog();
  }
});
document.addEventListener('input',e=>{
  if(e.target.id==='progress'){S.i=Number(e.target.value);pause();renderBoard();}
});
document.addEventListener('change',e=>{
  const t=e.target;
  if(t.id==='venue'){S.venue=t.value;activate();}
  if(t.id==='jump'&&t.value!==''){const i=+t.value;t.value='';seek(i);}
  if(t.id==='filter'){S.filter=t.value;S.page=0;renderLog();}
});
document.addEventListener('keydown',e=>{
  if(e.target.closest('.pin')&&e.key==='Enter'){act(e.target.closest('.pin').dataset.do);return;}
  if($('modal').open||S.tab!=='board')return;
  if(e.key==='Escape'){if(S.expanded)act('expand');$('options').hidden=true;}
  if(!isReplay()||e.target.closest('input,button,select,a'))return;
  const command=({ArrowLeft:'prev',ArrowRight:'next',' ':'play'})[e.key];
  if(command){e.preventDefault();act(command);}
});
document.addEventListener('visibilitychange',()=>{
  if(document.hidden) {pause();endSession();if(!isReplay()&&S.tab==='board')paused('已暂停监测');}
  else if(!isReplay()&&S.tab==='board')activate();
});
function route(){
  const hash=location.hash.slice(1);
  if(hash==='live'){S.mode='live';goto('board');return;}
  if(/^case-\d{1,3}$/.test(hash)){seek(+hash.slice(5));return;}
  goto(hash);
}
window.addEventListener('hashchange',route);
window.addEventListener('pagehide',()=>{pause();endSession();});
window.addEventListener('pageshow',e=>{if(e.persisted&&!isReplay()&&S.tab==='board')activate();});
if(typeof ResizeObserver==='function')new ResizeObserver(()=>{if(S.tab==='board'&&ctx)plotChart(ctx);}).observe($('plot'));
else window.addEventListener('resize',()=>{if(S.tab==='board')plotChart(ctx);});
try{if(localStorage.getItem('v23-theme')==='dark')document.documentElement.dataset.theme='dark';}catch{}
route();

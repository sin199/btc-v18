const ema=(bars,n)=>{
  let value=bars[0].close;
  return bars.map(b=>value+=(b.close-value)*2/(n+1));
};
function plotChart(ctx,exporting=false) {
  const container=$('plot'),w=exporting?870:Math.floor(container.clientWidth),h=exporting?436:Math.floor(container.clientHeight);
  if(w<80||h<80)return;
  const small=w<570;
  const data=aggregate(ctx.bars,S.frame);
  if (!data.length) {
    fill('plot',`<div class="emptyPlot">${icon('chart',36)}<b>${S.loading?'正在核对交易所时间和收盘价':'等待公开行情'}</b><span>${S.loading?'取得有效行情后更新图表':'目前没有可用的实时价格'}</span>${action('mode:replay','打开历史回放','btn')}</div>`);
    fill('legend','');return;
  }
  const count=Math.min(data.length,small?Math.max(28,Math.floor(w/9)):Math.min(118,Math.max(86,Math.floor(w/10))));
  const bars=data.slice(-count),fast=ema(data,7).slice(-count),slow=ema(data,25).slice(-count);
  const left=small?9:20,right=w-(small?74:88),range=right-left,dx=range/(count+1.7);
  const x=i=>left+dx*(i+.55),cw=Math.min(14,dx*.69);
  const peak=Math.max(...bars.map(b=>b.high)),trough=Math.min(...bars.map(b=>b.low));
  let top=Math.max(peak,...(S.ma?fast.concat(slow):[])),bottom=Math.min(trough,...(S.ma?fast.concat(slow):[]));
  const spread=Math.max(top-bottom,1);
  top+=spread*.12;bottom-=spread*.105;
  const vb=h-32,vt=S.vol?vb-Math.min(72,h*.16):vb+6,ph=vt-12;
  const y=n=>10+(top-n)/(top-bottom)*(ph-16);
  const highV=Math.max(1,...bars.map(b=>b.volume));
  const line=(x1,y1,x2,y2,color='var(--grid)',dash='',width=1)=>`<line x1="${x1}" x2="${x2}" y1="${y1}" y2="${y2}" stroke="${color}" stroke-width="${width}" stroke-dasharray="${dash||'none'}"/>`;
  const txt=(x,y,s,color='var(--muted)',anchor='middle',weight=500)=>`<text x="${x}" y="${y}" fill="${color}" font-size="12" font-weight="${weight}" text-anchor="${anchor}">${s}</text>`;
  const last=bars.at(-1),lc=y(last.close),col=last.close>=last.open?'var(--green)':'var(--red)';
  let g='';
  const ticks=small?4:6;
  const unit=10**Math.floor(Math.log10(spread/ticks)),tick=[1,2,2.5,5,10].map(k=>unit*k).find(v=>v>=spread/ticks);
  for(let n=Math.ceil(bottom/tick)*tick;n<=top;n+=tick) {
    const pos=y(n);
    g+=line(left,pos,right,pos);
    if(Math.abs(pos-lc)>17)g+=txt(right+10,pos+4,fmt(n,tick<10?1:0),'var(--muted)','start');
  }
  const desired= Math.max(2,Math.floor(range/(S.frame===60?110:86)));
  const spacing=[1,2,3,4,6,8,12,16,24,36,48,72,96,144].find(s=>s>=count/desired)??count;
  bars.forEach((b,i)=>{
    const a=x(i);
    if (a>(S.frame===60?36:21) && a<right-26 && Math.round((b.t+28800000)/(S.frame*60000))%spacing===0) {
      g+=line(a,5,a,vb,'var(--grid)','2 4');
      g+=txt(a,h-9,S.frame===60?day(b.t).slice(5)+' '+time(b.t).slice(0,2)+'时':time(b.t));
    }
  });
  if(S.vol)g+=line(left,vt-5,right,vt-5);
  bars.forEach((b,i)=>{
    const a=x(i),color=b.close>=b.open?'var(--green)':'var(--red)',v=b.volume/highV*(vb-vt-2);
    g+=line(a,y(b.high),a,y(b.low),color,'',Math.min(cw,1.3));
    g+=`<rect x="${a-cw/2}" y="${Math.min(y(b.open),y(b.close))}" rx=".7" width="${cw}" height="${Math.max(1.25,Math.abs(y(b.open)-y(b.close)))}" fill="${color}"/>`;
    if(S.vol)g+=`<rect x="${a-cw/2}" y="${vb-v}" width="${cw}" height="${v}" rx=".8" fill="${color}" opacity=".53"/>`;
  });
  if (S.ma) for(const [color,series] of [['var(--gold)',slow],['var(--accent)',fast]]) {
    g+=`<polyline points="${series.map((v,i)=>x(i)+','+y(v)).join(' ')}" fill="none" stroke="${color}" stroke-width="1.65" stroke-linejoin="round"/>`;
  }
  const events=S.signals&&S.frame===5 ? ctx.rows.filter(r=>r.plan||r.calls?.[S.j]?.group==='select') : [];
  for (const [val,up] of [[peak,true],[trough,false]]) {
    const a=x(bars.findIndex(b=>b[up?'high':'low']===val)),b=y(val);
    const spaceTaken=events.some(r=>{
      const i=bars.findIndex(b=>b.t===r.t);
      return i>=0 && x(i)>a && x(i)-a<86 && Math.abs(y(bars[i][up?'high':'low'])-b)<45;
    });
    const side=a>right-95 || (a>left+90&&spaceTaken) ? -1 : 1;
    const off=up?-11:13;
    g+=`<path d="M${a} ${b}v${off}h${side*12}" fill="none" stroke="var(--muted)"/>`+txt(a+side*16,b+off+4,fmt(val),'var(--ink)',side>0?'start':'end',600);
  }
  g+=line(x(count-1)+cw/2,lc,right+6,lc,col,'4 3')+line(left,lc,x(count-1),lc,col,'2 5',.65);
  g+=`<rect x="${right+2}" y="${lc-12}" width="${small?70:77}" height="24" rx="5" fill="${col}"/>`+txt(right+(small?37:40),lc+4,fmt(last.close),'white','middle',650);
  let markerCount=0;
  if(events.length) {
    for (const r of events) {
      const i=bars.findIndex(b=>b.t===r.t);
      if (i<0)continue;
      markerCount++;
      const side=r.plan?.side||r.calls[S.j].g2, a=x(i);
      const b=side<0?Math.max(12,y(bars[i].high)-25):Math.min(ph-10,y(bars[i].low)+25);
      const t=r.plan?(side<0?'空':'多'):'选',color=r.plan?(side>0?'var(--green)':'var(--red)'):'var(--accent)';
      g+=`<g class="pin" data-do="row:${r.t}" tabindex="0" role="button" aria-label="${time(r.t)} ${r.plan?'条件计划':'精选记录'}"><title>${time(r.t)} · ${r.plan?'条件计划':'精选方向'}，点击查看</title><path d="M-5 0 0 ${-side*15} 5 0" fill="${color}" transform="translate(${a} ${b})"/><circle cx="${a}" cy="${b}" r="10.5" fill="${color}"/>${txt(a,b+4,t,'white','middle',650)}</g>`;
    }
  }
  if(S.vol)g+=txt(right+10,vt+11,fmt(highV,0),'var(--muted)','start')+txt(right+10,vb-1,'BTC','var(--muted)','start');
  if (exporting) return {g,last,fast:fast.at(-1),slow:slow.at(-1)};
  fill('plot',`<svg width="${w}" height="${h}" role="img" aria-label="${S.frame} 分钟 K 线，最高 ${fmt(peak)}，最低 ${fmt(trough)}，最后收盘 ${fmt(last.close)}">${g}<g id="cross" pointer-events="none"></g></svg><div id="ohlc" hidden></div>`);
  function legend(i){
    fill('legend',`<span>收盘 <b class="${tone(bars[i].close-bars[i].open)}">${fmt(bars[i].close)}</b></span>${S.ma?`<span class="fast">EMA 7 <b>${fmt(fast[i])}</b></span><span class="slow">EMA 25 <b>${fmt(slow[i])}</b></span>`:''}${S.vol?`<span class="vol">成交量 <b>${fmt(bars[i].volume)} BTC</b></span>`:''}${markerCount?'<span class="markerLegend">圆标可查看信号</span>':''}`);
  }
  legend(count-1);
  container.onpointermove=e=>{
    if(!$('cross'))return;
    const box=container.getBoundingClientRect(),a=e.clientX-box.left,b=e.clientY-box.top;
    const i=Math.max(0,Math.min(count-1,Math.floor((a-left)/dx)));
    const bar=bars[i];
    legend(i);
    $('cross').innerHTML=line(x(i),0,x(i),vb,'var(--muted)','4 4')+line(left,b,right,b,'var(--muted)','4 4');
    const o=$('ohlc');
    o.hidden=false;
    o.style.left=a>right/2?'12px':Math.max(10,right-176)+'px';
    o.innerHTML='<b>'+day(bar.t).slice(5)+'　'+time(bar.t)+'</b>'+['开盘','最高','最低','收盘','成交量'].map((v,j)=>`<div>${v}<strong>${fmt(bar[['open','high','low','close','volume'][j]])}</strong></div>`).join('');
  };
  container.onpointerleave=()=>{if($('cross')){$('cross').innerHTML='';$('ohlc').hidden=true;legend(count-1);}};
}

// Draw from the same cursor and series as the interactive chart. No external fonts or resources.
function signalImage(c) {
  const {g,last,fast,slow}=plotChart(c,true),r=c.row,it=r.calls[S.j],v=activeSide(it),history=band(it,c.venue);
  const ink='#181f35',muted='#68758d',purple='#6249df',green='#048668',red='#d93855',line='#e3e7f2';
  const color=x=>x>0?green:x<0?red:muted;
  const rect=(x,y,w,h,bg='#fff',rad=18,border='none')=>`<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${rad}" fill="${bg}" stroke="${border}"/>`;
  const t=(x,y,s,size=16,col=ink,weight=500,anchor='start')=>`<text x="${x}" y="${y}" fill="${col}" font-size="${size}" font-weight="${weight}" text-anchor="${anchor}">${esc(s)}</text>`;
  const row=(x,y,k,z)=>t(x,y,k,15,muted)+t(x,y+30,z,21,ink,650);
  const group=(x,y,a)=>`<g transform="translate(${x},${y})">${a}</g>`;
  const key=(x,y,k,col)=>group(x,y,icon(k,24).replaceAll('currentColor',col));
  const head=(x,y,k,label)=>key(x,y-20,k,purple)+t(x+34,y,label,21,ink,700);
  const cut=c.bars.slice(-288),price=c.price;
  const change=100*(price/c.bars.at(-289).close-1);
  const hint=it.withdrawn?'已撤回':!v?reasons[it.reason]:it.group==='split'?'C1 分歧':it.group?'C1 同向 · '+rank[it.level]:'缺少分档';
  const plan=r.plan, scores=(r.extra||EXPLAIN[r.t])?.scores;
  const gradient=gauge(it).match(/<svg[^>]*>(.*)<\/svg>/)[1];
  let svg=`<svg xmlns="http://www.w3.org/2000/svg" width="1400" height="874" viewBox="0 0 1400 874" font-family="Inter, Arial, Noto Sans CJK SC, sans-serif">`+
    rect(0,0,1400,874,'#f3f5fb',0)+rect(0,0,1400,78,'white',0)+
    group(34,18,'<path d="M2 7h10l9 17-5 9z" fill="#9785fa"/><path d="M16 33 29 7h10L25.5 33zM16 7h9l-4.5 9z" fill="#6047dc"/>')+
    t(83,49,'V23',29,ink,800)+t(151,48,'信号台',21,ink,700)+t(254,46,'BTC 永续合约  /  信号快照',17,muted)+
    rect(905,20,125,38,'#f1eeff',10)+key(918,27,isReplay()?'replay':'live',purple)+
    t(951,46,isReplay()?'历史回放':r.preview?'未签发':'本机签发',16,purple,600)+t(1360,46,stamp(c.now)+'  北京时间',18,ink,550,'end')+
    group(36,113,icon('coin',47))+t(97,134,'BTC/USDT',23,ink,700)+t(97,159,labelVenue(c.venue)+' · 永续',16,muted)+
    t(300,149,fmt(price),38,ink,700)+rect(497,118,104,37,change>0?'#dff6ef':'#ffeaf0',9)+
    t(549,143,sign(change)+'%',19,color(change),600,'middle')+
    row(697,128,'24h 最高',fmt(Math.max(...cut.map(b=>b.high))))+row(891,128,'24h 最低',fmt(Math.min(...cut.map(b=>b.low))))+
    row(1082,128,'24h 成交量 · BTC',num(cut.reduce((s,b)=>s+b.volume,0)))+
    rect(32,197,899,603,'#fff',20,line)+head(59,243,'chart','价格走势')+
    rect(798,215,102,38,'#f1eeff',9)+t(849,241,S.frame+' 分钟',17,purple,650,'middle')+
    t(60,285,'收盘  '+fmt(last.close),16,ink,600)+
    (S.ma?t(222,285,'EMA 7  '+fmt(fast),16,purple,600)+t(407,285,'EMA 25  '+fmt(slow),16,'#c47b13',600):'')+
    (S.vol?t(894,285,'成交量  '+fmt(last.volume)+' BTC',16,muted,500,'end'):'')+
    group(44,302,g)+rect(59,752,845,1,line,0)+
    t(60,782,S.signals&&S.frame===5?'圆标表示条件计划或精选方向，实际入场另行核验。':'模型使用已确认的 5 分钟收盘。',15,muted)+
    t(897,782,'截至 '+time(last.t)+' 收盘',15,muted,500,'end')+
    rect(951,197,417,348,'#fff',20,line)+head(976,243,'radio',H[S.j]+' 分钟方向')+
    group(978,271,icon(trend(v),40).replaceAll('currentColor',color(v)))+t(1030,307,dir(v),35,color(v),700)+
    t(979,337,hint||'观望',16,muted)+group(1209,259,gradient);
  r.calls.forEach((call,i)=>{
    const x=978+i*125,n=activeSide(call),on=i===S.j;
    svg+=rect(x,360,113,77,on?'#f3f1ff':'#fafbfe',11,on?purple:line)+
      t(x+56,388,call.h+' 分钟',15,on?purple:muted,550,'middle')+t(x+56,418,dir(n),20,color(n),650,'middle');
  });
  svg+=t(979,477,'同档历史命中率',16,muted)+t(1341,477,history?ratio(history.hits,history.n)+' · '+pct(history.rate):'—',18,ink,650,'end')+
    t(979,514,'方向失效价',16,muted)+t(1341,514,fmt(limitPrice(r,v)),18,ink,650,'end')+
    rect(951,562,417,238,'#fff',20,line)+head(976,609,'target','入场计划')+
    t(1340,609,plan?planLabel[plan.status]:scores?'等待机会':'未评估',17,'#976018',600,'end');
  if (plan) {
    svg+=row(980,651,'允许价带 · USDT',fmt(plan.lower,2)+' – '+fmt(plan.upper,2))+
      row(980,725,'失效价',fmt(plan.stop,2))+row(1188,725,'核验开盘',time(plan.open_at));
  } else if(scores) {
    svg+=t(980,646,'条件得分 / 触发门槛',15,muted)+t(1340,646,'触发 ≥ 1.00×',15,muted,550,'end');
    for (const [i,k] of ['long','short'].entries()) {
      const y=682+i*41,part=scores[k].joint/scores[k].cut;
      svg+=t(980,y,i?'空向':'多向')+rect(1030,y-11,228,9,'#edf0fa',5)+rect(1030,y-11,228*Math.min(part,1),9,i?'#ef506c':'#0fb28b',5)+t(1340,y,multiple(part),17,ink,650,'end');
    }
    svg+=t(980,772,r.tag?'C1 研究筛选 · '+gates[r.tag]:'研究模拟 · 计划独立判断',15,muted);
  }else svg+=t(980,663,'条件计划尚未通过核验',16,muted);
  svg+=t(36,844,'仅供公开行情模拟。强度按历史分档，不能代表本次胜率。',16,muted)+t(1360,844,'V23    /    '+(isReplay()?'OKX 归档':'本机快照')+'    ·    '+day(r.t),16,muted,500,'end')+'</svg>';
  return svg.replace(/var\(--(\w+)\)/g,(match,k)=>({accent:purple,ink,muted,grid:'#e8edf5',red:'#ef506c',
    green:'#0ead86',track:'#e6eaf4',gold:'#eba135'})[k]||ink);
}
function saveImage() {
  if(!ctx?.row?.calls)return;
  if(!isReplay()&&(!session?.clock()||session.clock()>=ctx.expires))return;
  const img=new Blob([signalImage(ctx)],{type:'image/svg+xml;charset=utf-8'}),a=document.createElement('a');
  a.href=URL.createObjectURL(img);a.download='V23-'+ctx.venue+'-'+ctx.row.t+'.svg';
  document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
}

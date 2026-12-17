const pullUI=(()=>{
 const key='bn.observer.17.1';
 let ledger=[],memory=false,problem='',cached=null,rows=[],lastDisplay='';
 const fmt=o=>o.n?o.correct+' / '+o.n+' · '+(100*o.correct/o.n).toFixed(1)+'%':'尚无到期';
 try{ledger=observerBook.checked(JSON.parse(localStorage.getItem(key)||'[]'))}catch{memory=true}
 function record(at){
  const next=observerBook.update(ledger,rows,data,at);
  if(JSON.stringify(next)!==JSON.stringify(ledger)){
   ledger=next;
   if(!memory)try{localStorage.setItem(key,JSON.stringify(next))}catch{memory=true}
  }
 }
 function clear(failure){
  cached=null;rows=[];lastDisplay='';
  const s=failure?'暂停':'核对中';
  for(const id of ['confirmDir','briefConfirm'])put(id,s);
  $('confirmCard').dataset.tone='idle';$('briefConfirm').className='muted';
  put('confirmWhy',failure||'等待币安永续行情');
  put('confirmBadge',failure?'未核验':'等数据');
  for(const id of ['confirmAt','confirmFrom','confirmEnd','confirmNext','confirmTotal','observeAll','observeKept'])put(id,'—');
  for(const id of ['confirmPlan','confirmEvidence','confirmRows'])$(id).replaceChildren();
  $('confirmRisk').hidden=true;put('confirmFoot','模拟研究');put('observeNote','无有效行情，不计分')
 }
 function history(z){
  const status=z.phase==='等待复核'?'待复核':z.invalid?'首次复核已失效':z.pass?'通过':'观望';
  const hit=z.finish!=null&&!z.invalid?z.finish===z.reference?'持平':(z.finish-z.reference)*z.s>0?'同向':'反向':'';
  const val=z.reference!=null&&!z.invalid?money(z.reference)+' → '+(z.finish!=null?money(z.finish):'待到期'):'';
  return '<div class="observation"><div class="line"><b>'+stamp(z.t)+' · 原'+side(z.s)+'</b><b class="'+(z.pass?tone(z.s):'watch')+'">'+status+'</b></div>'+
   (val?'<div class="line meta"><span>'+val+'</span><span>'+hit+'</span></div>':'')+
   '<div class="meta">'+(z.shape||'等 '+hm(z.at)+' 收盘')+(z.risk&&!z.invalid?' · 触线风险高':'')+
   (z.lost&&!z.invalid?' · '+hm(z.lost)+' 失效':'')+'</div></div>'
 }
 function write(at){
  if(!data||!quoteValid()||data.cut!==Math.floor(at/F)*F){
   clear(quoteReason||feedReason||(quote&&at-quote.at>=12000?'最新成交过期':'')||($('direction').textContent==='暂停'?'行情验证暂停':''));return
  }
  if(cached!==data.info){
   const out=V17.scan(data.xs,data.hs,data.info.rows,pullModel,'bn');
   rows=out;cached=data.info;lastDisplay=''
  }
  record(at);
  const r=rows[0],current=r&&r.due>data.cut?r:null;
  const s=current?.active?current.s:0;
  const price=data.q.price,waiting=current?.phase==='等待复核';
  const nowLost=current?.lost;
  const sample=current&&ledger.find(o=>o.at===current.at);
  const delta=current&&(price-current.limit)*current.s;
  const signature=[data.cut,s,sample?.tradeTime,ledger.length,memory,!!current&&delta<=0].join('.');
  if(signature!==lastDisplay){
   lastDisplay=signature;
   const dir=side(s);
   put('confirmDir',dir);put('briefConfirm',dir);
   $('briefConfirm').className=tone(s);$('confirmCard').dataset.tone=tone(s);
   put('confirmBadge',current?current.phase:r?'已到期':'等待触发');
   let why='等待 V15 触发新的多空信号';
   if(current){
    why=waiting?'原方向为'+side(current.s)+'，等 '+hm(current.at)+' 收盘复核':
     nowLost?hm(nowLost)+' 收盘触线，原方向结束':current.pass?current.shape:current.move<0?'有回调，方向未通过':'未确认原方向延续'
   }
   put('confirmWhy',why);
   put('confirmFrom',current?hm(current.t)+' '+side(current.s):'—');
   put('confirmAt',current?hm(current.at):'—');put('confirmEnd',current?hm(current.due):'—');
   put('confirmNext',hm(data.cut+F)+' 复查');
   $('confirmPlan').innerHTML=current?fact('触发收盘',money(current.price))+
     (!waiting?fact('复核收盘',money(current.reference)):'')+
     (sample?fact('本机记录价',money(sample.quote)):'')+
     fact('5 分钟收盘失效',(current.s>0?'≤ ':'≥ ')+money(current.limit)):'';
   const risk=current?.risk&&!nowLost;
   $('confirmRisk').hidden=!risk;
   put('confirmRisk',risk?'触线风险偏高 · 保持方向独立判断':'');
   $('confirmEvidence').innerHTML=current&&!waiting?
    fact('复核形态',current.move<0?'先逆向':'顺向或持平')+fact('小时趋势与波动',current.environment)+
    fact('复核量比',current.rvol.toFixed(2)+'×')+fact('近 3 根主动量差比',(current.imbalance*100).toFixed(1)+'%')+
    fact('触发时 1 小时成交均价',money(current.vwap))+
    fact('触线风险',current.invalid?'已经失效':current.risk?'偏高':'未升高'):'';
   const a=observerBook.summary(ledger,data.cut);
   put('observeAll',fmt(a.all));put('observeKept',fmt(a.selected));
   put('observeNote','正确 / 到期 · 等待 '+a.waiting+' 次 · 缺价 '+a.missing+' 次'+(memory?' · 本次打开期间暂存':' · 仅本机'));
   put('confirmTotal',rows.length+' 次');
   $('confirmRows').innerHTML=rows.length?rows.map(history).join(''):'<p>这段时间没有新的原始信号。</p>'
  }
  put('confirmFoot',!current?'5 分钟收盘复核':nowLost?'跟踪已结束':waiting?'等待复核，不提前确认':
    !s?'未通过 · 不反手':delta>0?'距失效线 '+money(delta)+' USDT':'盘中已越线，等收盘')
 }
 function sync(){
  try{write(now());problem=''}catch(e){
   problem=typeof e.message==='string'&&e.message.startsWith('V17 ')?e.message:'V17 复核暂不可用';
   clear(problem)
  }
 }
 return {sync}
})();

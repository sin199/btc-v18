function watchRecord(w){
 return '<details data-id="w'+w.t+'"><summary><span class="chip radar">警</span><span>'+stamp(w.t)+'<small>'+(w.s>0?'上行':'下行')+'启动预警</small></span><span>'+money(w.price)+'<small>'+(w.lead?'提前 '+w.lead+' 分钟':w.seen?'未达标':'观察中')+'</small></span></summary><div class="facts">'+fact('观察截至',stamp(w.due))+fact('达标条件','1 小时异动且再走 0.20%')+'</div></details>'
}
function show(){
 const {xs,cut,info:{rows,active:r,last,hourly:h,watch,warnings}}=data,latest=rows[0],b=xs.at(-1);
 const lost=latest?.lost&&latest.due>=cut;
 const dedup=last.s&&!last.call;
 const why=last.why==='方向与延迟幅度不一致'?'方向和幅度判断不一致':last.why==='逆势未确认'?'逆势反转尚未确认':last.why;
 const special=r&&(r.reverse||r.fade);
 $('signal').dataset.tone=special?'watch':tone(r?.s||0);put('direction',r?side(r.s):'观望');
 put('badge',r?(r.reverse?'反转预警':r.fade?'动能衰减':'已确认'):watch?'启动预警':lost?'已失效':'等待确认');
 put('reason',r?((special?'原信号仍未失效':r.why)+' · '+hm(r.t)+' 至 '+hm(r.due)):watch?(watch.s>0?'上行':'下行')+'异动风险，尚未确认方向':lost?hm(latest.lost)+' 触及失效线，等待新信号':dedup?'近期有候选，等待新信号':why);
 $('plan').innerHTML=r?fact('触发收盘价',money(r.price)+' USDT')+fact('30 分钟波动参考',r.band.map(money).join(' – '))+fact('锚定均价',money(r.average))+fact('5 分钟收盘失效',(r.s>0?'≤ ':'≥ ')+money(r.limit)):fact('最近收盘 · '+hm(cut),money(b.c)+' USDT')+(watch?fact('预警观察期',hm(watch.t)+' 至 '+hm(watch.due)):'');
 const review=cut+F+15000;put('review',hm(review)+' 收盘后复核');nextCut=review;
 put('total',rows.length+' 次方向 · '+warnings.length+' 次预警');
 const old=new Set(Array.from(document.querySelectorAll('#records details[open]')).map(el=>el.dataset.id));
 const list=rows.concat(warnings).sort((a,b)=>b.t-a.t);
 $('records').innerHTML=list.length?list.map(r=>r.band?record(r):watchRecord(r)).join(''):'<p>近 6 小时没有符合条件的新信号。</p>';
 document.querySelectorAll('#records details').forEach(el=>el.open=old.has(el.dataset.id));
 const flow=orderFlow(data);
 put('metricVol',b.rvol.toFixed(2)+'×');put('metricOfi',flow.ofi);put('metricTrend',h.s===1?'偏多':h.s===-1?'偏空':'中性');
 $('metricOfi').className=data.ofi===null?'idle':tone(data.ofi);
 $('metricTrend').className=tone(h.s);
 $('details').innerHTML=fact('5 分钟收盘',stamp(cut))+fact('永续收盘价',money(b.c))+fact('指数收盘价',money(b.index))+fact('标记收盘价',money(b.mark))+fact('1 小时趋势 · '+hm(h.t),h.s===1?'偏多':h.s===-1?'偏空':'中性')+fact('小时 ADX',h.adx.toFixed(1))+fact('方向分数绝对值',Math.abs(last.z).toFixed(3)+' / 门槛 '+MODEL.cut.toFixed(2))+fact('本根判断',last.call?'新信号 · '+side(last.call):dedup?'冷却中':why)+fact('主动量差比',flow.ofi)+fact('盘口采样',data.book?bj(data.book.t).slice(11):'未核验')+fact('十档买量',flow.bid)+fact('十档卖量',flow.ask)+fact('买卖价差',flow.spread);
 price();updateTimer()
}

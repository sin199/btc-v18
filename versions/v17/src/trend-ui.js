const trendUI=(()=>{
 const step=15*M,dec=x=>x.toFixed(1),signed=(x,n=1)=>(x>0?'+':'')+x.toFixed(n);
 let snapshot=null,extras=null,reason='',timer,previous='',lastCut=0;
 const tabs=()=>({Intra:$('tabIntra'),Trend:$('tabTrend'),Confirm:$('tabConfirm')});
 function switchTo(tab){
  const trend=tab==='Trend',confirm=tab==='Confirm',intra=tab==='Intra';
  $('trendBody').hidden=$('trendCard').hidden=!trend;
  $('confirmBody').hidden=$('confirmCard').hidden=!confirm;
  $('intradayBody').hidden=$('signal').hidden=!intra;
  for(const [t,node] of Object.entries(tabs())){
   node.ariaPressed=node.dataset.picked=String(t===tab)
  }
 }
 function bind(){
  const route=()=>{
   const v=window.location?.pathname?.split('/')[1];
   switchTo(v==='v17'?'Confirm':v==='v16'?'Trend':'Intra')
  };
  route();
  for(const [tab,path] of Object.entries({Intra:'/v15/signals',Trend:'/v16',Confirm:'/v17'})){
   tabs()[tab].onclick=()=>{
    switchTo(tab);
    try{window.history.replaceState(null,'',path)}catch{}
   }
  }
  window.addEventListener('popstate',route)
 }
 function paintSide(id,s,missing){
  put(id,s==null?missing:side(s));$(id).className=s==null?'muted':tone(s)
 }
 function compareSides(x,y){
  if(x==null||y==null)return '等待两套数据核验';
  if(!x&&!y)return '两个周期都在观望';
  if(!x||!y)return x?'盘中已确认，趋势观望':'趋势已确认，盘中观望';
  return x===y?'两周期同向 · 有效时间不同':'方向分歧 · 各自跟踪，不互相覆盖'
 }
 function gap(v){
  const delta=(quote.price-v.stop)*v.s;
  put('trendGap',delta>0?'距跟踪线 '+money(delta)+' USDT · '+(delta/quote.price*100).toFixed(2)+'%':'已越线，等 15 分钟收盘确认')
 }
 function render(){
  const at=now(),next=at-at%step;
  const msg=!clockAt?quoteReason:!quoteValid()?(quoteReason||'等待最新成交核验'):reason;
  let r=clockAt&&quoteValid()&&snapshot?.t===next?snapshot:null;
  const checked=data?.xs.find(b=>b.t+F===next);
  const mismatch=r&&checked&&r.c!==checked.c;
  if(mismatch)r=null;
  const failure=mismatch?'5 分钟与 15 分钟收盘冲突':msg;
  const short=data&&data.cut===at-at%F&&quoteValid()?data.info.active?.s||0:null;
  const trend=r?r.live?.s||0:null;
  const key=JSON.stringify([r?.t,short,trend,failure,extras,!!data]);
  paintSide('briefIntra',short,$('direction').textContent||'核对中');
  if(previous===key){if(r?.live)gap(r.live);return}
  previous=key;
  paintSide('briefTrend',trend,failure?'暂停':'核对中');
  const mix='V15 / V16 · '+compareSides(short,trend);
  put('agreement',mix);$('agreement').className=short*trend<0?'watch':'meta';
  $('trendCard').dataset.tone=r?tone(trend):'idle';
  $('trendRisk').hidden=true;
  put('trendHistory','');
  if(!r){
   put('trendDir',failure?'暂停':'核对中');put('trendWhy',failure||'正在核对已收盘的行情');
   put('trendPhase',failure?'未核验':'等待数据');
   for(const id of ['trendFour','trendDay','trendAdx','trendNext']){put(id,'—');$(id).className='muted'}
   $('trendPlan').replaceChildren();put('trendProof','等待行情核验');put('trendContext','等待行情核验');
   put('trendAt','15 分钟收盘确认');return
  }
  const {a,d,h,live:v,ended:e}=r;
  const recent=e&&r.t-e.end<4*H;
  put('trendDir',side(trend));
  put('trendPhase',v?'已确认 · '+v.phase:recent?'趋势结束':'等待确认');
  put('trendWhy',v?(v.phase==='衰减'?'跟进变弱，跟踪线仍有效':v.trigger)+' · 最长 '+v.days+' 天':r.why);
  paintSide('trendFour',a.strong,'未就绪');paintSide('trendDay',d?.strong,'未就绪');
  put('trendAdx',dec(a.adx)+(a.adx>a.prev?' ↑':a.adx<a.prev?' ↓':' →'));
  $('trendAdx').className=a.adx>25?'':'watch';
  $('trendPlan').innerHTML=v?fact('确认收盘',stamp(v.t)+' · '+money(v.price))+
   fact('15 分钟收盘失效',(v.s>0?'≤ ':'≥ ')+money(v.stop))+
   '<div class="gapLabel" id="trendGap"></div>'+fact('最晚结束',stamp(v.due)):
   recent?fact('上次'+side(e.s)+'结束',stamp(e.end))+fact('结束原因',e.out):'';
  if(v)gap(v);
  put('trendAt',hm(r.t)+' 收盘 · 北京时间');
  put('trendNext',hm(r.t+step)+' 复核');
  const stack=z=>[z.fast,z.medium,z.slow].map(money).join(' / ');
  const cv=x=>signed(x)+' BTC';
  $('trendProof').innerHTML=fact('4 小时收盘',stamp(a.t)+' · '+money(a.c))+
   fact('EMA 20 / 50 / 200',stack(a))+fact('DI+ / DI−',dec(a.plus)+' / '+dec(a.minus))+
   fact('布林带 20, 2',(a.open?'扩张':'收窄或持平')+' · '+(a.aligned?'三轨':'中轨')+(a.mid>0?'向上':a.mid<0?'向下':'持平'))+
   fact('4 小时 ATR14',money(a.atr)+' × '+a.mult)+
   fact('日线收盘',d?stamp(d.t)+' · '+money(d.c):'未满 200 根')+
   (d?fact('日线 EMA',stack(d))+fact('日线 ADX / DI+ / DI−',[d.adx,d.plus,d.minus].map(dec).join(' / ')):'')+
   fact('小时收盘 / EMA20',money(h.c)+' / '+money(h.ema))+
   fact('现货 CVD 变化',cv(h.spot))+fact('永续 CVD 变化',cv(h.perp))+
   fact('最新 15 分钟收盘',money(r.c));
  put('trendHistory','量差统计截至 '+stamp(h.t)+' 的 4 个完整小时。正值代表主动买量更大，无法识别净入金。');
  const {delta,rate,oiAt,feeAt}=extras||{};
  $('trendContext').innerHTML=fact('4 小时持仓变化',delta==null?'暂无数据':stamp(oiAt)+' · '+signed(delta,2)+'%')+
    fact('最近结算费率',rate==null?'暂无数据':stamp(feeAt)+' · '+signed(rate,4)+'%');
  const risk=delta!=null&&rate!=null&&Math.abs(rate)>=.05?(delta>=5?(rate>0?'多':'空')+'侧拥挤风险':delta<0?'费率偏高且持仓量下降':''):'';
  $('trendRisk').hidden=!risk;put('trendRisk',risk)
 }
 async function refresh(id){
  if(!running(id))return;
  const at=now(),cut=at-at%step;
  let delay=30000;
  const active=()=>running(id)&&now()>=cut&&now()<cut+step;
  trendFeed.risk(at).then(x=>{if(active()){extras=x;render()}}).catch(()=>{});
  try{
   must(cut>=lastCut,'趋势收盘时间倒退');
   const result=await trendFeed.load(cut);
   if(!running(id))return;
   if(active()){
    snapshot=result;reason='';lastCut=cut;delay=cut+step+1700-now()
   }else delay=1800
  }catch(e){
   if(!running(id))return;
   snapshot=null;reason=e.message&&/收盘|行情|校时|历史|资金|现货|永续|量差|时间|趋势|成交量/.test(e.message)?e.message:'趋势数据未通过核验';
   delay=delayFor(reason,now()%step<10000?3500:30000)
  }
  render();
  timer=setTimeout(()=>refresh(id),Math.max(750,delay))
 }
 function clear(){clearTimeout(timer);snapshot=null;extras=null;reason='';previous=''}
 return {bind,render,clear,refresh,compareSides}
})();

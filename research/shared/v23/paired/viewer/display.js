let personal=false, horizon=60, filter='all', selected=null, pageNo=0;
const size=8;
const repo='https://github.com/sin199/btc-v18/';
const mainKey=MODEL_KEYS.at(-1), baseKey=MODEL_KEYS.at(-2);
const mainName=mainKey.toUpperCase(),baseName=baseKey.toUpperCase();
const branch=MODELS.d3?'research/v23-confirm-34740a5/research/shared/v23/paired/confirmation/window/':
  'research/v23-d2-ledger-118cb2b/research/shared/v23/paired/window/';
const head='research/shared/research/shared/v23/paired/'+(MODELS.d3?'confirmation/':'');
const asDate=t=>new Date(t+28800000).toISOString();
const clock=(t,ms=true)=>asDate(t).slice(11,ms?23:16);
const stamp=(t,ms=true)=>asDate(t).slice(5,10)+' '+clock(t,ms);
const price=x=>Number(x).toLocaleString('en-US',{minimumFractionDigits:1,maximumFractionDigits:4});
const percent=(n,d)=>d?(n/d*100).toFixed(2)+'%':'—';
const pp=x=>(x>0?'+':x<0?'−':'')+Math.abs(x*100).toFixed(2);
const direction=x=>x===1?'涨':x===-1?'跌':'平';
const done=r=>r.state==='verified';
const waiting=r=>r.state==='pending'?'待核':'缺测';
const hits=(rows,key)=>rows.reduce((n,r)=>n+Number(r[key]===1),0);
const count=(rows,fn)=>rows.filter(fn).length;
const small=(n,d)=>d?n+'/'+d+'<small>'+percent(n,d)+'</small>':'—';
const selectors={
  all:['全部',()=>true],
  diff:['分歧',r=>r[mainKey]!==r[baseKey]],
  fixed:['改对',r=>done(r)&&r['hit_'+mainKey]>r['hit_'+baseKey]],
  lost:['改错',r=>done(r)&&r['hit_'+mainKey]<r['hit_'+baseKey]],
  gap:['未核',r=>!done(r)]
};
const currentRows=()=>personal?localRows(horizon):STUDY.rows.filter(r=>r.horizon===horizon);
function displayError(text) {
  $('failure').textContent=text;
  $('failure').hidden=!text;
}
function renderSummary(rows) {
  const v=rows.filter(done), n=v.length;
  const primary=hits(v,'hit_'+mainKey), prior=hits(v,'hit_'+baseKey);
  const up=count(v,r=>r.actual===1), down=count(v,r=>r.actual===-1);
  const pending=count(rows,r=>r.state==='pending'), missing=count(rows,r=>r.state==='missing');
  const stats=personal?null:STUDY.results[horizon];
  if(stats) {
    check(stats.issued===rows.length && stats.verified===n && MODEL_KEYS.every(k=>stats[k].correct===hits(v,'hit_'+k)) && stats.up===up && stats.down===down,
          '原件与汇总不一致，暂停展示');
  }
  $('scoreTitle').textContent=mainName+' · '+horizon+' 分钟';
  $('accuracy').textContent=percent(primary,n);
  $('ratio').textContent=n?primary+' 对 / '+n+' 已核验':'等待到期核验';
  $('compare').innerHTML=[...MODEL_KEYS.slice().reverse().map(k=>[k.toUpperCase(),hits(v,'hit_'+k)]),['固定涨',up],['固定跌',down]].map(([name,x])=>
    '<div class="benchmark"><span>'+name+'</span><div class="track"><div style="width:'+
    (n?x*100/n:0)+'%"></div></div><strong>'+percent(x,n)+'</strong></div>').join('');
  $('comparison').textContent=n?mainName+' 相对 '+baseName+' '+pp((primary-prior)/n)+' 个百分点，较同批较强固定方向 '+
      pp((primary-Math.max(up,down))/n)+' 个百分点。':'只有到期且核对过相邻成交的记录才计分。';
  const metrics=[[personal?'本机首显':'已签发',rows.length],['已核验',n],['待核',pending],['缺测',missing]];
  if(stats) metrics.push(['漏发',stats.missed]);
  $('counts').innerHTML=metrics.map(([k,x])=>'<div><b>'+x+'</b>'+k+'</div>').join('');
  let info=personal?'本机记录只在这里计分，不计入研究样本。':'研究程序签发计时，所有方向按同一起点核验。';
  if(stats?.intervals?.lift) info+=' D2 减 D1 的 95% 区间为 '+stats.intervals.lift.map(pp).join(' 至 ')+' 个百分点。';
  info+='时点重叠，不能当作长期胜率。';
  $('context').textContent=info;
  $('directionMetrics').innerHTML='<table><thead><tr><th>分组</th>'+
    MODEL_KEYS.map(k=>'<th>'+k.toUpperCase()+'</th>').join('')+'</tr></thead><tbody>'+
    [['判涨时正确',1,'signal'],['判跌时正确',-1,'signal'],['实际涨，识别出',1,'recall'],['实际跌，识别出',-1,'recall']].map(([label,sign,basis])=>
    '<tr><td>'+label+'</td>'+MODEL_KEYS.map(k=>{
      const sub=v.filter(r=>(basis==='signal'?r[k]:r.actual)===sign);
      return '<td>'+small(hits(sub,'hit_'+k),sub.length)+'</td>';
    }).join('')+'</tr>').join('')+'</tbody></table>';
  const same=v.filter(r=>r[mainKey]===r[baseKey]);
  $('changed').textContent=mainName+' 与 '+baseName+' 分歧 '+(n-same.length)+' 次，'+mainName+
    ' 改对 '+count(v,selectors.fixed[1])+' 次，改错 '+count(v,selectors.lost[1])+' 次。'+
    (same.length?'两版同向时对 '+hits(same,'hit_'+mainKey)+'/'+same.length+'。':'');
  const apart=v.filter(r=>r.spaced);
  $('spaced').textContent=apart.length?'非重叠抽查　'+MODEL_KEYS.map(k=>
    k.toUpperCase()+' '+hits(apart,'hit_'+k)+'/'+apart.length).join('，')+'。':'目前没有可核验的非重叠样本。';
}

function choice(r,k) {
  if(!done(r)) return direction(r[k]);
  const ok=r['hit_'+k]===1;
  return '<span class="'+(ok?'positive':'negative')+'">'+direction(r[k])+(ok?' ✓':' ×')+'</span>';
}
function detail(r) {
  const state=r.state==='missing'?'缺少有效相邻成交':r.state==='pending'?'待核验':direction(r.actual);
  const kv=(a,b)=>'<dt>'+a+'</dt><dd>'+b+'</dd>';
  const link=personal?'':'<a href="'+repo+'blob/'+branch+'issues/okx-'+r.bar+'.json" target="_blank" rel="noopener">查看签发原件 ↗</a>';
  const expiry=done(r)?
    kv('到期前一笔',stamp(r.previous_t)+' · '+price(r.previous_price))+
    kv('到期首笔',stamp(r.end_t)+' · '+price(r.end_price))+
    kv('连续编号',r.previous_id+' → '+r.end_id)+kv('首笔延迟',r.end_delay_ms+' 毫秒'):
    kv('核验',state);
  $('detail').innerHTML='<div class="row"><h3>'+stamp(r.issued)+'</h3><span class="hint">'+
    (personal?'本机首显':'研究签发')+' · '+horizon+' 分钟</span></div>'+
    '<div class="dir">'+MODEL_KEYS.map(k=>'<span>'+k.toUpperCase()+' '+choice(r,k)+'</span>').join('')+
    '<span>实际 '+state+'</span></div><dl>'+kv('所属收盘',stamp(r.bar,false))+
    kv('起点成交',stamp(r.start_t)+' · '+price(r.price))+kv('起点编号','#'+r.start_id+' · 距'+
    (personal?'首显':'签发')+' '+r.quote_age_ms+' 毫秒')+kv('到期时刻',stamp(r.due))+expiry+'</dl>'+link;
}

function drawChart(rows) {
  const root=$('chart');
  if(!rows.length) {root.replaceChildren();return;}
  const width=Math.max(250,Math.round(root.getBoundingClientRect().width));
  const first=rows[0].issued,last=rows.at(-1).issued;
  const values=rows.map(r=>r.price),lo=Math.min(...values),hi=Math.max(...values);
  const left=6,right=width-5,top=22,bottom=115;
  const x=r=>first===last?width/2:left+(right-left)*(r.issued-first)/(last-first);
  const y=r=>hi===lo?(top+bottom)/2:top+(bottom-top)*(hi-r.price)/(hi-lo);
  const sel=rows.find(r=>r.slot===selected)||rows.at(-1);
  const gap=rows.length>1?(right-left)*INTERVAL/(last-first):12;
  const cell=Math.max(.7,Math.min(13,gap*.84));
  let trace='',squares='';
  rows.forEach((r,i)=>{
    trace+=(i===0||r.bar-rows[i-1].bar>INTERVAL?'M':'L')+x(r).toFixed(2)+' '+y(r).toFixed(2)+' ';
    const color=!done(r)?'#abbaba':r['hit_'+mainKey]?'#138572':'#c45c44';
    squares+='<rect x="'+(x(r)-cell/2)+'" y="129" width="'+cell+'" height="13" fill="'+color+'"/>';
  });
  const n=rows.length;
  $('timelineSummary').textContent=stamp(first,false)+' 至 '+stamp(last,false)+' · '+n+' 组';
  root.innerHTML='<svg viewBox="0 0 '+width+' 171" role="img" aria-label="各组起点价及 '+mainName+' 命中情况">'+
    [top,(top+bottom)/2,bottom].map(v=>'<path d="M0 '+v+'H'+width+'" stroke="#e2ebe8" stroke-dasharray="3 3"/>').join('')+
    '<text x="0" y="12">高 '+price(hi)+'</text><text x="'+width+'" y="12" text-anchor="end">低 '+price(lo)+'</text>'+
    '<path d="'+trace+'" stroke="#22697e" stroke-width="1.8" fill="none" stroke-linejoin="round"/>'+
    squares+'<path d="M'+x(sel)+' 19V146" stroke="#142e39" stroke-dasharray="2 2"/>'+
    '<circle cx="'+x(sel)+'" cy="'+y(sel)+'" r="4" fill="#123f4d" stroke="#fff" stroke-width="1.5"/>'+
    '<text x="0" y="163">'+clock(first,false)+'</text><text x="'+width+'" y="163" text-anchor="end">'+
    clock(last,false)+'</text></svg>';
  root.onclick=ev=>{
    const pos=ev.clientX-root.getBoundingClientRect().left;
    const r=rows.reduce((a,b)=>Math.abs(x(a)-pos)<Math.abs(x(b)-pos)?a:b);
    selected=r.slot;
    filter='all';
    pageNo=Math.floor((rows.length-1-rows.indexOf(r))/size);
    render();
  };
}

function list(rows) {
  const subset=rows.filter(selectors[filter][1]).reverse();
  const pages=Math.max(1,Math.ceil(subset.length/size));
  pageNo=Math.min(pageNo,pages-1);
  $('filters').innerHTML=Object.entries(selectors).map(([k,[label,fn]])=>
    '<button data-filter="'+k+'" aria-pressed="'+(filter===k)+'">'+label+' '+count(rows,fn)+'</button>').join('');
  $('itemRows').innerHTML=subset.slice(pageNo*size,(pageNo+1)*size).map(r=>
    '<tr data-id="'+r.slot+'" class="'+(r.slot===selected?'active':'')+'"><td><button>'+
    stamp(r.issued,false)+'</button></td>'+MODEL_KEYS.map(k=>'<td>'+choice(r,k)+'</td>').join('')+
    '<td>'+(done(r)?direction(r.actual):waiting(r))+'</td><td>'+price(r.price)+'</td></tr>').join('')||
    '<tr><td class="empty" colspan="'+(MODEL_KEYS.length+3)+'">此分组暂无记录</td></tr>';
  $('page').textContent=(pageNo+1)+' / '+pages+' 页';
  $('prev').disabled=!pageNo;
  $('next').disabled=pageNo+1>=pages;
}
function render() {
  const rows=currentRows();
  const r=rows.find(x=>x.slot===selected)||rows.at(-1);
  $('research').setAttribute('aria-pressed',String(!personal));
  $('personal').setAttribute('aria-pressed',String(personal));
  $('livePanel').hidden=!personal;
  $('sourceLabel').textContent=personal?'本机独立样本 · 仅限当前浏览器':'研究样本 · 程序签发';
  $('sourceTitle').textContent=personal?'从首次可见开始计时':(MODELS.d3?'同一时刻，三种方向判断':'同一时刻，两种方向判断');
  const range='北京时间 '+asDate(STUDY.start).slice(0,5)+stamp(STUDY.start,false)+' 至 '+stamp(STUDY.last,false);
  $('period').textContent=personal?'北京时间 · 只在本机保存，不上传个人记录。':
    (STUDY.complete ? range+' · 签发窗口已结束' :
      STUDY.asof ? '北京时间 '+stamp(STUDY.asof,false)+' 的离线快照 · 尚未完成，未含后续核验' : range+' · 等待开始');
  for(const b of document.querySelectorAll('[data-h]')) {
    const h=Number(b.dataset.h);
    b.setAttribute('aria-pressed',String(h===horizon));
    const outcomes=(personal?localRows(h):STUDY.rows.filter(item=>item.horizon===h)).filter(done);
    b.innerHTML=h+' 分钟<small>'+(outcomes.length?mainName+' '+hits(outcomes,'hit_'+mainKey)+'/'+outcomes.length:'待核验')+'</small>';
  }
  $('timelinePanel').hidden=!rows.length;
  $('export').disabled=!rows.length;
  renderSummary(rows);
  if(r) {drawChart(rows);detail(r);}
  list(rows);
}
function switchMode(next) {
  if(personal===next) return;
  stopObserving();
  personal=next;
  filter='all';
  pageNo=0;
  selected=null;
  displayError('');
  render();
  if(personal) {updateLive();prepareLocal();}
}
function download() {
  const data=personal?personalData():{source:MODELS.d3?'V23-D1-D2-D3-signed':'V23-D1-D2-signed',...STUDY};
  const url=URL.createObjectURL(new Blob([JSON.stringify(data)],{type:'application/json'}));
  const a=document.createElement('a');
  a.href=url;
  a.download=personal?'V23-visible-'+Date.now()+'.json':'V23-paired-research.json';
  a.click();
  setTimeout(()=>URL.revokeObjectURL(url),1500);
}
if(MODELS.d3) {
  document.body.classList.add('three');
  document.querySelector('.liveHeader').innerHTML='<span>期限</span><span>D1</span><span>D2</span><span>D3</span>';
  document.querySelector('#items thead tr').innerHTML='<th>北京时间</th><th>D1</th><th>D2</th><th>D3</th><th>实际</th><th>起点价</th>';
  document.querySelector('.legend').innerHTML='<span><i class="ok"></i>D3 正确</span><span><i class="bad"></i>D3 错误</span><span><i></i>未核</span><span>点选查看原件</span>';
  $('method').querySelectorAll('p')[0].textContent='每个五分钟收盘取三种方向。D1 为原版，D2 使用涨跌对称特征，D3 加入连续两小时的趋势修正。三者共用一笔起点报价和同一时钟。到期后 15 秒内的首笔成交才计分，前一笔须早于到期且编号连续。平价算错，缺测单列。';
  $('method').querySelectorAll('p')[1].textContent='改对指 D2 错、D3 对，改错反之。固定方向在同一批记录计分。非重叠抽查从首组开始，下一条距离上条至少一个期限加 15 秒。';
  $('method').querySelectorAll('p')[2].textContent='次日复核与本机首显记录分开统计。前者按研究程序签发时间，后者按判断区首次准备显示的时间。两个连续画面只能核实浏览器可见状态，无法确认用户实际看到。短时样本不能证明稳定胜率。';
}
$('research').onclick=()=>switchMode(false);
$('personal').onclick=()=>switchMode(true);
$('toggle').onclick=toggleObserving;
$('sourceLink').href=repo+'blob/'+head+'PLAN.md';
$('proofLink').href=repo+'tree/'+branch;
$('digest').textContent='研究清单 SHA-256 · '+STUDY.lock;
$('filters').onclick=e=>{
  const k=e.target.closest('button')?.dataset.filter;
  if(!Object.hasOwn(selectors,k)) return;
  filter=k;
  pageNo=0;
  const match=currentRows().filter(selectors[k][1]).at(-1);
  if(match) selected=match.slot;
  render();
};
$('itemRows').onclick=e=>{
  const tr=e.target.closest('tr[data-id]');
  if(!tr) return;
  selected=+tr.dataset.id;
  render();
  $('detail').scrollIntoView({block:'nearest'});
};
$('prev').onclick=()=>{pageNo=Math.max(pageNo-1,0);list(currentRows());};
$('next').onclick=()=>{pageNo++;list(currentRows());};
$('export').onclick=download;
for(const el of document.querySelectorAll('[data-h]')) el.onclick=()=>{
  horizon=+el.dataset.h;
  filter='all';pageNo=0;
  render();
};
new ResizeObserver(()=>{if(!$('timelinePanel').hidden) drawChart(currentRows());}).observe($('chart'));
try {render();setInterval(tick,400);} catch(err) {displayError(err.message);}

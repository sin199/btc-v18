'use strict';
const header = 'version,venue,model_start_utc,signal_utc,observed_utc,side,signal_close,long_score,short_score,threshold,expires_utc,status,checked_utc,entry_5m,close_60m,right_from_signal,right_after_5m,net_bp_5m_fee5_slip2';
const names = {bn:'币安',okx:'OKX'};
function outcome([t,side,entry,exit,hit]) {
  const a = entry*(1+side*.0002), b = exit*(1-side*.0002);
  const gross = side*10000*(exit-entry)/entry;
  const net = (side*10000*(b-a)-5*(a+b))/entry;
  return {t,side,entry,exit,hit,gross,net};
}
function summarize(rows) {
  const count = fn => rows.filter(fn).length;
  const n = rows.length;
  return {
    n, right:count(r=>r.gross>0), wins:count(r=>r.net>0), hits:count(r=>r.hit>0), early:count(r=>r.hit===2),
    gross:n ? rows.reduce((s,r)=>s+r.gross,0)/n : null, net:n ? rows.reduce((s,r)=>s+r.net,0)/n : null
  };
}
function parseJournal(raw) {
  const need = ok => {if(!ok) throw new Error('格式或记录不符，请直接选择 V19 原始导出的 CSV。')};
  const date = s => {
    const ms = Date.parse(s);
    need(ms>0 && new Date(ms).toISOString()===s);
    return ms;
  };
  const num = s => {
    need(s!=='' && Number.isFinite(+s) && String(+s)===s);
    return +s;
  };
  const [head,...lines] = raw.replace(/^\uFEFF/,'').trimEnd().split(/\r?\n/);
  need(head===header);
  if(!lines.length) throw new Error('这份文件还没有提醒。');
  const data = {bn:{rows:[],pending:0},okx:{rows:[],pending:0}};
  const seen = new Set();
  for(const line of lines) {
    const c = line.split(',');
    need(c.length===18 && c[0]==='V19-W08' && Object.hasOwn(names,c[1]));
    const start=date(c[2]), t=date(c[3]), seenAt=date(c[4]), expires=date(c[10]);
    const id = c[1]+'-'+t;
    need(!seen.has(id) && start%300000===0 && t%300000===0 && t>start && t-start<=30*86400000 &&
      seenAt>=t && seenAt<t+90000 && expires===t+3600000);
    seen.add(id);
    const [side,price,up,down,cut] = c.slice(5,10).map(num);
    need(Math.abs(side)===1 && price>0 && Math.sign(up-down)===side && Math.max(up,down)>=cut &&
      Math.min(up,down)>=0 && Math.max(up,down)<=1 && cut>0);
    const group = data[c[1]];
    if(c[11]==='pending') {
      need(c.slice(12).every(s=>s===''));
      group.pending++;
      continue;
    }
    need(c[11]==='settled' && date(c[12])>=expires);
    const entry=num(c[13]), exit=num(c[14]);
    need(entry>0 && exit>0);
    const row = [t/1000,side,entry,exit,null];
    const {gross,net} = outcome(row);
    need(String(side*(exit-price)>0)===c[15] && String(gross>0)===c[16] && Number.isFinite(gross) &&
      Math.abs(net-num(c[17]))<1e-7);
    group.rows.push(row);
  }
  return data;
}
function main() {
  const get = id=>document.getElementById(id);
  const data = JSON.parse(get('dataset').textContent);
  let mode='clean', venue='bn', rows=[], page=0, generation=0;
  const amount = bp=>bp*(+get('size').value)/10000;
  const cash = bp=>{
    const v=amount(bp);
    return (v>0?'+':v<0?'−':'')+Math.abs(v).toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2});
  };
  const pct = (x,n)=>(100*x/n).toFixed(1)+'%';
  const tone = x=>x>0?'green':x<0?'red':'';
  const meter = (title,x,n,alt=false) => `
    <div class="meter"><div class="key"><span>${title}</span><b>${x} 次 · ${pct(x,n)}</b></div>
    <div class="track ${alt?'alt':''}"><i style="width:${100*x/n}%"></i></div></div>`;
  function sideText(sign) {
    const r = summarize(rows.filter(x=>x.side===sign));
    return (sign===1?'看多':'看空')+' '+(r.n?r.right+'/'+r.n+' · '+pct(r.right,r.n):'暂无记录');
  }
  function eventCard(d,s) {
    const flow=mode==='flow';
    const note = flow
      ? '每个工作日只在纽约时间 9:15、10:15 做判断。这里统计全天的大行情，大部分都在观察范围外。'
      : '同样的 90 天，V18 提前抓到 '+d.prev+' 次，V19 提前抓到 '+s.early+' 次。更早的 180 天，两版分别抓到 '+d.older[0]+' 和 '+d.older[1]+' 次。';
    return `<section class="card compare">
      <div><h2>大行情抓住了多少？</h2>
      <div class="row subline"><strong class="big">${s.hits}<small>/ ${d.events} 次</small></strong><b>捕捉率 ${pct(s.hits,d.events)}</b></div>
      <div class="track subline"><i style="width:${100*s.hits/d.events}%"></i></div>
      <p class="note">其中 ${s.early} 次至少提前了 10 分钟。</p></div>
      <div><div class="key"><span>漏掉的大行情</span><b>${d.events-s.hits} 次 · ${pct(d.events-s.hits,d.events)}</b></div>
      <div class="key"><span>没匹配到启动的提醒</span><b>${s.n-s.hits} 次 · ${pct(s.n-s.hits,s.n)}</b></div>
      <div class="callout">${note}</div></div>
    </section>`;
  }
  function render(reset=true) {
    const local=mode==='local', flow=mode==='flow';
    for(const b of get('modes').children) b.setAttribute('aria-pressed',String(b.dataset.mode===mode));
    for(const b of get('venues').children) b.setAttribute('aria-pressed',String(b.dataset.venue===venue));
    get('personal').hidden=!local;
    get('board').hidden=!data[mode];
    if(reset){page=0;get('filter').value='all';get('ledger').open=false}
    if(!data[mode]) return;
    const d=data[mode][venue];
    rows=d.rows.map(outcome).sort((a,b)=>b.t-a.t);
    const s=summarize(rows), place=names[venue];
    get('period').textContent=place+'  ·  '+(local?
      '本机导入，已核对 '+s.n+' 条，待核对 '+d.pending+' 条。只统计已核对的记录。':flow?
      '2025.12.18 – 2026.12.17 UTC  ·  W13 量价实验，未接入 V19':
      '2026.09.17 – 12.15 UTC  ·  '+(mode==='clean'?'已修正数据筛选，和原看板数字有差异':'原看板历史数据，保留当时的筛选方式'));
    get('ledger').hidden=!s.n;
    if(!s.n){
      get('result').innerHTML='<p class="card subline">该市场还没有已核对的提醒，无法计算正确率和盈亏。</p>';
      get('rows').replaceChildren();
      return;
    }
    const label=local?'本机样本只覆盖看板打开时收到的信号，无法据此统计全天漏报。':
      flow?'两所一赚一亏。更早近四年，币安按同样金额平均每笔 '+cash(-15.351758434727717)+' USDT。':
      '即便免掉手续费和滑点，平均每笔仍会亏损。';
    get('result').innerHTML=`
    <div class="grid">
      <section class="card"><div class="row"><h2>平均每笔${s.net<0?'亏':'赚'}多少？</h2><small>${place} · ${s.n} 笔模拟</small></div>
      <div class="amount big ${tone(s.net)}">${cash(s.net)}<small>USDT</small></div>
      <div class="key"><span>扣费前平均盈亏</span><b>${cash(s.gross)}</b></div>
      <div class="key"><span>手续费和滑点</span><b>${cash(s.net-s.gross)}</b></div>
      <div class="callout">${label}</div><p class="note">每次等 5 分钟入场，持有 55 分钟。未计资金费。</p></section>
      <section class="card"><h2>${s.n} 次提醒中，几次赚到钱？</h2>
      ${meter('方向正确',s.right,s.n)}${meter('扣费后盈利',s.wins,s.n,true)}
      <p class="note">有 ${s.right-s.wins} 次方向看对了，涨跌幅却没能覆盖成本。</p><div class="rule"></div>
      <div class="row"><b>方向正确率</b><small>多看涨，空看跌</small></div>
      <div class="row note"><span>${sideText(1)}</span><span>${sideText(-1)}</span></div></section>
    </div>${local?'':eventCard(d,s)}`;
    get('count').textContent=' · '+s.n+' 条';
    ledger();
  }
  function ledger() {
    const filter={all:()=>true, lost:r=>r.gross>0&&r.net<=0, profit:r=>r.net>0,
      wrong:r=>r.gross<=0,long:r=>r.side===1,short:r=>r.side===-1}[get('filter').value];
    const selected=rows.filter(filter);
    const n=selected.length, pages=Math.ceil(n/8);
    const fmt=x=>x.toLocaleString('en-US',{maximumFractionDigits:5});
    const list=selected.slice(page*8,page*8+8).map(r=>{
      const at=new Date(r.t*1000+28800000).toISOString();
      return `<tr><td>${at.slice(0,10)}<small>${at.slice(11,16)}</small></td><td>${r.side>0?'看多':'看空'}</td>
      <td class="wide">${fmt(r.entry)} → ${fmt(r.exit)}</td>
      <td class="narrowCell">${cash(r.gross)}</td><td class="${tone(r.net)}"><b>${cash(r.net)}</b></td></tr>`;
    });
    get('rows').innerHTML= n ? `<p class="note">按北京时间从新到旧 · 金额单位 USDT</p>
      <table><thead><tr><th>提醒时间</th><th>方向</th><th class="wide">入场价 → 到期价</th><th>扣费前</th><th>扣费后</th></tr></thead><tbody>${list.join('')}</tbody></table>`:
      '<p class="note">这个条件下没有记录。</p>';
    get('page').textContent=n?'共 '+n+' 条 · '+(page+1)+' / '+pages+' 页':'0 条';
    get('back').disabled=page===0;
    get('next').disabled=page+1>=pages;
  }
  for(const b of get('modes').children) b.onclick=()=>{mode=b.dataset.mode;render()};
  for(const b of get('venues').children) b.onclick=()=>{venue=b.dataset.venue;render()};
  get('size').onchange=()=>render(false);
  get('filter').onchange=()=>{page=0;ledger()};
  get('back').onclick=()=>{if(page){page--;ledger()}};
  get('next').onclick=()=>{if(!get('next').disabled){page++;ledger()}};
  function clearLocal() {
    generation++;
    delete data.local;
    rows=[];
    get('forget').hidden=true;
    get('feedback').textContent='';
    get('result').replaceChildren();
    get('rows').replaceChildren();
    get('count').textContent=get('page').textContent=get('period').textContent='';
  }
  get('load').onclick=()=>get('file').click();
  get('forget').onclick=()=>{clearLocal();render()};
  get('file').onchange=async e=>{
    const file=e.target.files[0];
    if(!file) return;
    e.target.value='';
    clearLocal();render();
    const token=generation;
    try{
      if(file.size>5*1024*1024) throw new Error('请选择小于 5 MB 的 CSV 文件。');
      const raw=await file.text();
      if(token!==generation) return;
      data.local=parseJournal(raw);
      const pick=['bn','okx'].find(v=>data.local[v].rows.length) || (data.local.bn.pending?'bn':'okx');
      if(mode==='local') venue=pick;
      get('forget').hidden=false;
      get('feedback').textContent='已在本页读取。'+['bn','okx'].map(v=>names[v]+' '+(data.local[v].rows.length+data.local[v].pending)+' 条').join('，')+'。';
    }catch(err){
      if(token!==generation) return;
      get('feedback').textContent=err instanceof Error ? err.message : '读取失败，请重试。';
    }
    render();
  };
  render();
}
if(typeof document!=='undefined') main();
if(typeof module!=='undefined') module.exports={outcome,summarize,parseJournal};

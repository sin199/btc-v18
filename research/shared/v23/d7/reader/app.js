// Pure, read-only exploration of the published, immutable research sample.
(() => {
  'use strict';
  const el = id => document.getElementById(id);
  const {report, metrics, slots} = JSON.parse(el('dataset').textContent);
  const {comparisons} = report;
  const delays = {display:0, first:0, delay2:2, delay5:5};
  const starts = {display:'签发报价', first:'签发后首笔', delay2:'晚 2 分钟', delay5:'晚 5 分钟'};
  const modelNames = {g2:'G2 对照',g3:'G3 候选',d1:'D1 原始',d7:'D7 原始'};
  const ballot = {agree:'给出方向', quote:'报价逆向', trend:'走势冲突', split:'模型分歧',
                  clocks:'两个起点分歧', weak:'强度不足', unavailable:'输入缺失'};
  const absence = {missed:'该位置漏发', 'not due':'该位置尚未到时','no receipt':'缺收据','late receipt':'收据逾期'};
  const fmt = new Intl.NumberFormat('zh-CN',{minimumFractionDigits:1,maximumFractionDigits:2}).format;
  const price = n => n==null?'—':fmt(n);
  const pct = x => x==null?'—':(x*100).toFixed(2)+'%';
  const ratio = (n,d) => d?n+'/'+d:'—';
  const change = x => x==null?'—':(x>0?'+':'')+x.toFixed(2)+' bp';
  const side = x => x==null?'缺输入':x>0?'判涨':x<0?'判跌':'观望';
  const result = x => x==null?'—':x>0?'上涨':x<0?'下跌':'持平';
  const time = (n,short=false) => n==null?'—':new Date(n+28800000).toISOString().slice(5,short?16:23).replace('T',' ');
  const tag = (s,cls='bright') => '<b class="'+cls+'">'+s+'</b>';
  const p = s => '<p>'+s+'</p>';
  const line = (t,v) => '<div class="row"><span>'+t+'</span>'+tag(v)+'</div>';
  const stamp = entries => '<div class="stamp">'+entries.map(([k,v])=>'<div>'+k+tag(v)+'</div>').join('')+'</div>';
  const grid = (heads,rows) => '<table><thead><tr>'+heads.map(h=>'<th scope="col">'+h+'</th>').join('')+
    '</tr></thead><tbody>'+rows.map(([label,...cells])=>'<tr><th scope="row">'+label+'</th>'+
      cells.map(x=>'<td>'+x+'</td>').join('')+'</tr>').join('')+'</tbody></table>';
  const box = (title,note,small) => '<article><small>'+title+'</small><strong>'+note+'</strong><small>'+small+'</small></article>';
  const streak = v => !v.n?'0 组':v.n+' 组 · 序号 '+v.start+(v.end===v.start?'':'–'+v.end);
  const at = (d,h,m) => comparisons[h][d][el('scope').value][m];
  let matches = [], position = -1;

  function read() {
    const minutes=Number(el('h').value), i=[30,45,60].indexOf(minutes), m=el('model').value;
    const c=el('clock').value, scope=el('scope').value;
    return {m,c,minutes,i,spaced:scope==='separate',name:modelNames[m],
      label:modelNames[m]+' · '+minutes+' 分钟 · '+starts[c]+' · '+(scope==='all'?'全部':'错开持有期')};
  }

  function observation(z,opts) {
    if(!z.issued) return {z,state:'absent',verdict:absence[z.status]??'无合格原件'};
    const {c,i,minutes,m}=opts, call=z.calls[i], vote=call[m];
    const d=delays[c], from=z.issued+d*60000, due=from+minutes*60000;
    const start=c==='display'?z.quote:z.points[d], end=z.points[d+minutes];
    const a=Array.isArray(start)?start:null, b=Array.isArray(end)?end:null;
    const truth=a && b?Math.sign(b[2]-a[2]):null;
    const missing=end==='pending'?'pending':'missing';
    const state=vote==null?'absent':!vote?'watch':truth==null?missing:vote===truth?'correct':'wrong';
    const verdict={absent:'缺输入',watch:'观望',missing:'取价缺测',pending:'待到期',correct:'正确',
                   wrong:truth===0?'持平计错':'错误'}[state];
    return {z,state,verdict,a,b,from,due,truth,vote,call,move:truth==null?null:(b[2]/a[2]-1)*10000};
  }

  function displayComparison(opt) {
    const {c,minutes:h,m,name,spaced}=opt;
    const x=at(c,h,m), g=at(c,h,'g3'), pair=g.paired.g2;
    el('selected').innerHTML='<div class="boxes">'+
      box(name+' · 准确率',pct(x.accuracy),'正确 '+x.correct+' / 已核 '+x.checked)+
      box('给出方向的覆盖率',pct(x.coverage),'表态 '+x.calls+' / 有输入 '+x.available)+'</div>'+
      grid(['模型','正确/已核','准确率','观望','缺测'],Object.keys(modelNames).map(k=>{
        const v=at(c,h,k);
        return [k.toUpperCase(),ratio(v.correct,v.checked),pct(v.accuracy),v.watch,v.missing];
      }))+
      p(name+' 给出 '+x.calls+' 次方向，待核 '+x.pending+' 次，缺输入 '+x.absent+' 组。'+
        (x.missing?'若缺测全错或全对，准确率范围为 '+pct(x.low)+' 至 '+pct(x.high)+'。':''));
    el('common').innerHTML=line('G2 与 G3 共同表态',pair.n+' 次')+
      p(pair.n?'同批 G2 对 '+tag(pair.comparator)+' 次，G3 对 '+tag(pair.correct)+' 次。G3 改对 '+
          pair.corrected+' 次，改错 '+pair.broken+' 次。':'没有双方都给方向且已核验的共同记录。');
    const labels=[['up','固定涨'],['down','固定跌'],['trend','顺上小时'],['fade','逆上小时'],['d1','原始 D1']];
    const counts=[[name,x.correct],...labels.filter(([k])=>k!==m).map(([k,v])=>[v,x.same[k]])];
    el('baselines').innerHTML=x.checked?'<div class="bars">'+counts.map(([key,n],i)=>
      line(key,ratio(n,x.checked)+' · '+pct(n/x.checked))+'<div class="track'+(i?' control':'')+
      '"><span style="width:'+(100*n/x.checked).toFixed(4)+'%"></span></div>').join('')+'</div>':
      p('没有可用于同批比较的已核记录。');
    const costs=x.economics.expiry;
    const interval=comparisons[h][c].intervals[m];
    el('sides').innerHTML=grid(['原判','已表态','正确/已核','准确率'],[['long','判涨'],['short','判跌']].map(([k,label])=>{
      const v=x.sides[k];
      return [label,v.calls,ratio(v.correct,v.n),pct(v.accuracy)];
    }))+
      p('到期前后的费用证据齐全 '+costs.priced+' 组。扣除资金费用及 14 / 30 bp 双边摩擦后，模拟平均为 '+
        tag(change(costs.net14))+' / '+tag(change(costs.net30))+'。')+
      (!spaced && interval?.usable?p('两小时区块重抽的描述范围为 '+pct(interval.low)+' 至 '+pct(interval.high)+
        '，共 '+interval.usable+' 次重抽可以计算。'):'');
    el('sampling').textContent=spaced?'从第一份合格签发起按所选期限加 15 秒错开。先选位置再看表态，观望和缺测也占位，仍可能相关。':
      '全部合格签发按各自起点计分。多次判断可能对应同一段涨跌。切换上方样本可按期限错开。';
  }

  function displayPatterns(opt) {
    const {minutes:h,m,name}=opt;
    const d=metrics[h][m], x=d.all, a=d.consecutive, v=d.matched, k=d.legs;
    const e=comparisons[h].display.all[m].economics;
    const touch=d.firstTouch;
    el('extra-scope').textContent=name+' · '+h+' 分钟 · 全部签发';
    el('pattern').innerHTML=stamp([
      ['判涨 / 判跌',x.up+' / '+x.down],['连续两次同向',a.sameSide+' 对 / 两次表态 '+a.bothCalled+' 对'],
      ['最长连续判涨',streak(d.longest.up)],['最长连续判跌',streak(d.longest.down)],
      ['最长连续判错',streak(d.longest.wrong)],['相邻原件的成交编号相同',a.sameId+' 对 / '+a.n+' 对']
    ])+p('连续同向只数相邻五分钟内的新原件。相邻签发价格相同 '+a.samePrice+' 对，其中连续同向又同价 '+a.repeatedPrice+' 对。');
    el('regime').innerHTML=grid(['实际走势','判涨','判跌','观望','缺输入'],
      [['up','实际涨'],['down','实际跌'],['flat','持平'],['unknown','尚无终点']].map(([k,title])=>{
        const n=d.realised[k];
        return [title,n.up,n.down,n.watch,n.absent];
      }))+
      grid(['签发前一小时','判涨','判跌','正确/已核'],[['rising','涨 ≥ 20 bp'],['falling','跌 ≥ 20 bp'],['middle','其余']].map(([k,title])=>{
        const n=d.hour[k];
        return [title,n.up,n.down,ratio(n.correct,n.checked)];
      }))+p('第一张表按已经发生的终点走势复查。第二张只按签发时已知的上小时变动分组。');
    el('remaining').innerHTML=p('三档齐全 '+v.n+' 组。各自持满 '+h+' 分钟，签发、晚 2 分钟、晚 5 分钟分别判对 '+
         v.correct.join(' / ')+' 组。三档都对 '+v.allCorrect+' 组，仅签发时对 '+v.firstOnly+' 组。')+
      p('改看原到期时刻。两段证据齐全 '+k.n+' 组，其中 '+k.correct+' 组原判正确，'+k.correctSpent+
        ' 组原判正确但从第五分钟到原终点的方向价差已不再为正。')+
      stamp([['前五分钟平均变动',change(k.firstLegBp)],['第五分钟至原到期的均值',change(k.remainingBp)],
             ['平均有利幅度',change(e.path.favourable)],['平均不利幅度',change(e.path.adverse)]])+
      p('两段都沿原判计算，未扣费。完整路径 '+touch.n+' 组，按五分钟样点先到 +14 bp 有 '+touch.favourable+
        ' 组，先到 −14 bp 有 '+touch.adverse+' 组。未到任一边 '+touch.neither+' 组。')+
      p('预先固定在第 15 分钟退出，成本齐全 '+e.fixed15.priced+' 组。扣除资金费用及 14 / 30 bp 后均值分别为 '+
        change(e.fixed15.net14)+' / '+change(e.fixed15.net30)+'。');
  }

  function pair(title,target,q) {
    return '<div><h4>'+title+' · 目标 '+time(target)+'</h4>'+
      (q?tag(price(q[2])+' USDT')+p('编号 #'+q[0]+' · 成交 '+time(q[1]))+
        (q.length>4?p('前笔 #'+q[4]+' · '+time(q[5])+' · '+price(q[6])+' USDT')+
                    p('首笔迟到 '+(q[1]-target)+' 毫秒。核到 '+time(q[3])+'。'):
                    p('这是签发时已经收到的报价。收到 '+time(q[3])+'。')):
         p('没有合格成交，保留空值。'))+'</div>';
  }

  function detail(row,opts) {
    const {z,a,b,call,truth,move,from,due,vote,verdict,state}=row;
    const t=line('序号 '+z.slot,'收盘 '+time(z.bar,true));
    if(!z.issued) return '<div class="proof-card">'+t+p(verdict+'。没有可核验的新签发。')+'</div>';
    const color=state==='correct'?'positive':state==='wrong'?'negative':'warning';
    const why=ballot[call[opts.m+'Reason']];
    const votes=Object.keys(modelNames).map(m=>[modelNames[m],side(call[m])]);
    let answer='<div class="proof-card">'+t+
      '<h3>'+side(vote)+' · '+result(truth)+' · '+tag(verdict,color)+'</h3>'+
      p('实际变动 '+change(move)+(why?'。原判依据为'+why+'。':''))+
      stamp([['研究机签发',time(z.issued)],['校准落盘',time(z.saved)],
             ['签发报价',price(z.quote[2])+' USDT'],['签发价龄',(z.issued-z.quote[1])+' 毫秒']])+
      pair('起点',from,a)+pair('终点',due,b)+'</div>';
    answer+='<details><summary>签发原件与四种原判</summary>'+stamp(votes)+
      p('收盘核对 '+time(z.asOf)+'，第 '+z.attempt+' 次尝试取得合格数据。原报价 #'+z.quote[0]+
        '，成交 '+time(z.quote[1])+'，接收 '+time(z.quote[3])+'。')+
      p('上小时变动 '+change(z.hour)+'。签发原件 SHA-256')+
      '<p class="hash">'+z.hash+'</p></details>';
    const paths=[['签发报价',price(z.quote[2]),'0.00 bp']];
    for(let k=5;k<=opts.minutes;k+=5) {
      const v=z.points[k];
      paths.push([k+' 分钟',Array.isArray(v)?price(v[2]):'—',
        Array.isArray(v)?change((v[2]/z.quote[2]-1)*10000):'—']);
    }
    return answer+'<details><summary>从签发报价开始的五分钟路径</summary>'+
      grid(['时点','价格 USDT','实际涨跌'],paths)+p('实际涨跌均相对原报价，不乘持仓方向，未计费用。')+'</details>';
  }

  function drawRecord(pos,opts=read()) {
    position=matches.length?Math.min(Math.max(pos,0),matches.length-1):-1;
    el('prev').disabled=position<=0;
    el('next').disabled=position<0 || position===matches.length-1;
    el('export').disabled=el('slot').disabled=!matches.length;
    el('page').textContent=matches.length?(position+1)+' / '+matches.length:'无匹配项';
    el('slot').value=String(position);
    el('proof').innerHTML=position>=0?detail(matches[position],opts):p('本条件下没有对应记录。可调整筛选。');
  }

  function show() {
    const opts=read(), chosen=matches[position]?.z.slot, filter=el('filter').value;
    displayComparison(opts);
    displayPatterns(opts);
    el('detail-scope').textContent=opts.label;
    matches=slots.filter(z=>!opts.spaced||z.spaced?.[opts.i]).map(z=>observation(z,opts))
      .filter(obj=>filter==='all' || obj.state===filter);
    el('slot').replaceChildren(...matches.map(({z},i)=>{
      const option=document.createElement('option');
      option.value=String(i);
      option.textContent='#'+z.slot+' · '+time(z.bar,true);
      return option;
    }));
    drawRecord(matches.findIndex(r=>r.z.slot===chosen),opts);
  }

  function csvText(rows,opts) {
    const header=['序号','模型','所选期限分','起价规则','原判','实际','判定','收盘UTC毫秒','签发UTC毫秒','签发成交编号','签发报价',
                  '目标起点','目标终点','起点前笔编号','起点前笔毫秒','起点编号','起点毫秒','起价','终点前笔编号','终点前笔毫秒',
                  '终点编号','终点毫秒','终价','原件SHA256'];
    const values=rows.map(({z,vote,truth,verdict,from,due,a,b})=>
      [z.slot,opts.m.toUpperCase(),opts.minutes,starts[opts.c],z.issued?side(vote):'',truth==null?'':result(truth),verdict,
       z.bar,z.issued,z.quote?.[0],z.quote?.[2],from,due,
       a?.[4],a?.[5],a?.[0],a?.[1],a?.[2],b?.[4],b?.[5],b?.[0],b?.[1],b?.[2],z.hash]);
    const quote=cell=>'"'+String(cell??'').replaceAll('"','""')+'"';
    return '\ufeff'+[header,...values].map(row=>row.map(quote).join(',')).join('\r\n')+'\r\n';
  }

  function download() {
    if(!matches.length) return;
    const opt=read();
    const blob=new Blob([csvText(matches,opt)],{type:'text/csv;charset=utf-8'});
    const a=document.createElement('a');
    const url=URL.createObjectURL(blob);
    a.href=url;
    a.download='V23-OKX-'+opt.m+'-'+opt.minutes+'m-'+opt.c+'-'+el('scope').value+'-'+el('filter').value+'.csv';
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(()=>URL.revokeObjectURL(url),1500);
  }
  for(const key of ['h','model','clock','scope','filter']) el(key).onchange=show;
  el('slot').onchange=()=>drawRecord(Number(el('slot').value));
  el('prev').onclick=()=>drawRecord(position-1);
  el('next').onclick=()=>drawRecord(position+1);
  el('export').onclick=download;
  show();
})();

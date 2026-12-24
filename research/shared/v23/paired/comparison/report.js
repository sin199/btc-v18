const $=id=>document.getElementById(id);
const text=(id,x)=>{$(id).textContent=x};
const html=(id,x)=>{$(id).innerHTML=x};
let study=studies.at(-1).complete||studies.at(-1).rows.some(r=>r.ends?.some(x=>x.state==="verified"))?studies.length-1:0, j=2, mode='all', page=0, current=0;
const horizons=[30,45,60], chunk=6;
const sample=()=>studies[study], names=()=>sample().models.map(k=>k.toUpperCase());
const date=t=>new Date(t+28800000).toISOString();
const stamp=t=>date(t).slice(5,10)+' '+date(t).slice(11,23);
const tm=t=>date(t).slice(11,23);
const short=t=>date(t).slice(11,16);
const label={missed:'漏发',pending:'待核验',missing:'到期未核',upcoming:'未到窗口',verified:'已核验'};
const ratio=(n,d)=>d?(100*n/d).toFixed(2)+'%':'—';
const direction=x=>x===1?'涨':x===-1?'跌':x===0?'平':'—';
const color=x=>x>0?'pos':x<0?'neg':'';
const known=r=>r.state==='verified';
const count=(rs,pred)=>rs.filter(pred).length;
const rowset=h=>sample().rows.map(r=>r.ends?{...r,...r.ends[h]}:r);
const scoped=rs=>$('scope').value==='all'?rs:rs.filter(r=>r[$('scope').value]);
const right=(rs,i)=>count(rs,r=>known(r)&&r.sides.at(i)===r.actual);
const changed=r=>r.sides&&r.sides.at(-1)!==r.sides.at(-2);
function call(r,i=-1) {
  if(!r.issued)return '';
  if(!r.prior_sides)return '无前条';
  const x=r.sides.at(i);
  return (r.prior_sides.at(i)===x?'再次判':'改判')+direction(x);
}
const ref=(href,label)=>`<a href="${href}" target="_blank" rel="noreferrer noopener">${label}</a>`;
const go=(s,file)=>s.repo+'blob/research/shared/'+s.folder+file;
const filterModes={
  all:['全部',()=>true],
  change:['方向分歧',r=>!!changed(r)],
  fixed:['改对',r=>changed(r)&&known(r)&&r.actual===r.sides.at(-1)],
  broke:['改错',r=>changed(r)&&known(r)&&r.actual===r.sides.at(-2)],
  flipUp:['改判涨',r=>call(r)==='改判涨'],
  flipDown:['改判跌',r=>call(r)==='改判跌'],
  repeatUp:['再次判涨',r=>call(r)==='再次判涨'],
  repeatDown:['再次判跌',r=>call(r)==='再次判跌'],
  upDown:['涨后跌',r=>known(r)&&r.trend===1&&r.actual===-1],
  downUp:['跌后涨',r=>known(r)&&r.trend===-1&&r.actual===1],
  late:['未提前存证',r=>!!r.issued&&!r.early],
  gap:['漏发或缺测',r=>r.state==='missed'||r.state==='missing']
};
const shown=()=>scoped(rowset(j)).filter(r=>r.state!=='upcoming'&&filterModes[mode][1](r));
function choice(id,items,selected,callback) {
  $(id).replaceChildren(...items.map(([key,title])=>{
    const btn=document.createElement('button');
    btn.setAttribute('aria-pressed',String(selected===key));
    btn.innerHTML=title;
    btn.onclick=()=>callback(key);
    return btn;
  }));
}
function summary() {
  const s=sample(), h=horizons[j], n=names(), target=n.at(-1), base=n.at(-2);
  const all=rowset(j), rows=scoped(all), valid=rows.filter(known), size=valid.length;
  text('version','V23 · '+(s.complete?'核验结果':'阶段数据'));
  choice('studies',studies.map((x,i)=>[i,x.label+' · '+x.models.at(-1).toUpperCase()]),study,
         i=>{study=i;reset()});
  text('when',date(s.start).slice(0,4)+' 年 · '+stamp(s.start).slice(0,11)+' 至 '+stamp(s.rows.at(-1).bar).slice(0,11));
  const last=s.rows.findLast(r=>r.issued);
  text('note',s.note);
  const latest=$('asof');
  latest.hidden=s.complete;
  if(!s.complete){
    const latestEnd=Math.max(0,...s.rows.flatMap(r=>(r.ends||[]).map(x=>x.end_t||0)));
    latest.textContent=(last?'快照最后签发 '+stamp(last.issued):'本批尚未签发')+
      (latestEnd?' · 最近到期成交 '+tm(latestEnd):' · 等待到期成交')+' · 北京时间';
  }
  choice('horizons',horizons.map((x,i)=>{
    const v=scoped(rowset(i)).filter(known);
    const y=right(v,-1);
    return [i,`${x} 分钟<strong>${ratio(y,v.length)}</strong><small>${target} · ${y} / ${v.length}</small>`];
  }),j,i=>{j=i;reset()});
  const counts=['预定 '+s.count,'已签发 '+count(all,r=>!!r.issued),'漏发 '+count(all,r=>r.state==='missed'),
     '到期未核 '+count(all,r=>r.state==='missing')];
  if(!s.complete) counts.push('待核验 '+count(all,r=>r.state==='pending'),'未到窗口 '+count(all,r=>r.state==='upcoming'));
  counts.push('当前分母 '+size);
  html('coverage',counts.map(s=>'<span>'+s+'</span>').join(''));
  text('benchmark',h+' 分钟 · 同批起点');
  const hits=n.map((name,i)=>[name,right(valid,i),i===n.length-1?'main':'']);
  hits.push(['固定涨',count(valid,r=>r.actual===1),'ref'],['固定跌',count(valid,r=>r.actual===-1),'ref'],
    ['顺势 1h',count(valid,r=>r.actual*r.trend>0),''],['逆势 1h',count(valid,r=>r.actual*r.trend<0),'']);
  html('bars',hits.map(([name,x,kind])=>`<div class="bar ${kind}"><span>${name}</span><div><i style="width:${size?x*100/size:0}%"></i></div><small>${x}/${size}</small><strong>${ratio(x,size)}</strong></div>`).join(''));
  const gap=right(valid,-1)-right(valid,-2), diff=size?gap*100/size:0;
  const gain=count(valid,filterModes.fixed[1]), loss=count(valid,filterModes.broke[1]);
  const above=right(valid,-1)-Math.max(hits[n.length][1],hits[n.length+1][1]);
  text('compare',target+' 相对 '+base+' · '+h+' 分钟');
  html('delta',size?`<span class="${color(gap)}">${diff>0?'+':''}${diff.toFixed(2)}</span><small>个百分点</small>`:'暂无到期结果');
  text('switches',size?`改对 ${gain} 次，改错 ${loss} 次。相比同批较强的固定方向，${above?(above>0?'多对 ':'少对 ')+Math.abs(above)+' 次':'正确数相同'}。`:'只对到期且有相邻成交证明的记录计分。');
  const s60=s.summary[60], entry=s.summary[h];
  const ci=entry.interval;
  const full=$('scope').value==='all';
  text('interval',ci&&full?`${target} 与 ${base} 的差值区间为 ${(ci[0]*100).toFixed(2)} 至 ${(ci[1]*100).toFixed(2)} 个百分点。按两小时块重抽，仅描述本批。`:'顺势与逆势均以签发前一小时已收盘涨跌为准。');
  let verdict='主项为 60 分钟。当前证据不足以推断稳定胜率。';
  if(s.complete&&s60.improved!==null&&full) {
    verdict='60 分钟全批'+(s60.improved?'达到':'未达到')+'预设改善条件。窗口重叠，不能据此推断稳定胜率。';
  } else if(!full) verdict='本页仅显示选中范围。主项按全部核验记录评定，子集不改变结论。';
  text('rule',verdict);
  const signedRows=rows.filter(r=>r.issued), rising=signedRows.filter(r=>r.trend>0);
  text('past','签发前一小时上涨的 '+rising.length+' 组中，'+n.map((name,i)=>name+' 判跌 '+count(rising,x=>x.sides[i]<0)+' 次').join('，')+'。');
  const cell=(x,total)=>`<span>${ratio(x,total)}<small>${x} / ${total}</small></span>`;
  html('bias','<div class="biasRow"><span>版本</span><span>判跌比例</span><span>上涨识别率</span><span>下跌识别率</span></div>'+
    n.map((name,i)=>`<div class="biasRow"><span>${name}</span>${cell(count(signedRows,r=>r.sides[i]<0),signedRows.length)}${[1,-1].map(side=>cell(count(valid,r=>r.actual===side&&r.sides[i]===side),count(valid,r=>r.actual===side))).join('')}</div>`).join(''));
  const adjacent=valid.filter(r=>r.prior_sides);
  const countsByCall=['改判','再次判'].map(prefix=>{
    const g=adjacent.filter(r=>call(r).startsWith(prefix));
    return g.length?right(g,-1)+' / '+g.length+'（'+ratio(right(g,-1),g.length)+'）':'暂无结果';
  });
  text('changeIntro',target+' · '+h+' 分钟，改判后 '+countsByCall[0]+'，连续同向 '+countsByCall[1]+'。');
  $('calls').style.setProperty('--models',n.length);
  html('calls','<div class="turnRow"><span>与前条比较</span>'+n.map(x=>'<span>'+x+'</span>').join('')+'</div>'+
    ['改判涨','改判跌','再次判涨','再次判跌','无前条'].map(tag=>
      '<div class="turnRow"><span>'+tag+'</span>'+n.map((_,i)=>{
        const group=valid.filter(r=>call(r,i)===tag);
        return '<span>'+(group.length?right(group,i)+' / '+group.length:'—')+'</span>';
      }).join('')+'</div>').join(''));
  const turns=valid.filter(r=>r.actual*r.trend<0),follow=valid.filter(r=>r.actual*r.trend>0);
  const badFlip=follow.length-right(follow,-1);
  text('turnIntro',h+' 分钟 · '+(turns.length?'实际转向 '+turns.length+' 次，'+target+' 提前判对 '+right(turns,-1)+' 次。':'还没有可核验的转向。')+
       (follow.length?'原方向延续 '+follow.length+' 次，'+target+' 误判为转向 '+badFlip+' 次。':''));
  $('turns').style.setProperty('--models',n.length);
  const patterns=[['涨后转跌',1,-1],['跌后转涨',-1,1],['涨后续涨',1,1],['跌后续跌',-1,-1]];
  html('turns','<div class="turnRow"><span>实际走势</span>'+n.map(k=>'<span>'+k+'</span>').join('')+'</div>'+
    patterns.map(([name,a,b])=>{
      const matches=valid.filter(r=>r.trend===a&&r.actual===b);
      return '<div class="turnRow '+(a!==b?'flip':'')+'"><span>'+name+'</span>'+
        n.map((_,i)=>'<span>'+(matches.length?right(matches,i)+' / '+matches.length:'—')+'</span>').join('')+'</div>';
    }).join(''));
  const sides=[1,-1].map(y=>valid.filter(r=>r.actual===y));
  const equal=sides.every(g=>g.length)?n.map((name,i)=>name+' '+ratio(right(sides[0],i)/sides[0].length+right(sides[1],i)/sides[1].length,2)):[];
  text('balance',equal.length?'把实际涨、跌各算一半，平衡准确率为 '+equal.join('，')+'。固定方向为 50%。':'缺少一侧实际结果，暂不计算平衡准确率。');
  html('sources',ref(go(s,'PLAN.md'),'冻结预案')+ref(s.repo+'tree/'+s.branch+'/'+s.folder+'window','签发账本')+
    ref(go(s,'README.md'),'复核方法')+ref(go(studies[0],'EVIDENCE.md'),'存证说明'));
}
function details(r) {
  const s=sample();
  if(!r){text('detail','当前筛选没有可查看的记录。'); return}
  const kv=(title,value)=>`<div class="kv"><span>${title}</span><span>${value}</span></div>`;
  let out=`<h3>${stamp(r.bar).slice(0,11)} · ${horizons[j]} 分钟</h3>`;
  if(!r.issued){html('detail',out+'<p>此时点没有签发原件。未用后来取得的 K 线补判，未计入准确率。</p>');return}
  out+=kv('研究签发',stamp(r.issued))+kv('起点成交',tm(r.start_t)+' · '+r.price)+kv('起点编号',r.start_id)+
    kv('签发距成交',(r.issued-r.start_t)+' 毫秒')+kv('签发方向',names().map((name,i)=>name+' '+direction(r.sides[i])).join('　'))+kv('应到时间',stamp(r.due));
  out+=kv('与前条比较',names().map((name,i)=>name+' '+call(r,i)).join('　'));
  if(known(r)){
    out+=kv('到期前一笔',tm(r.previous_t)+' · '+r.previous_price)+kv('前一笔编号',r.previous_id)+
      kv('到期首笔',tm(r.end_t)+' · '+r.end_price)+kv('首笔编号',r.end_id)+kv('首笔晚于到期',(r.end_t-r.due)+' 毫秒')+
      kv('实际结果',direction(r.actual)+' · '+names().at(-1)+(r.actual===r.sides.at(-1)?' 正确':' 错误'));
  }else out+=kv('实际结果',label[r.state]);
  if(r.parent_issued)out+=kv('主批原签发',tm(r.parent_issued)+' · '+r.parent_price);
  out+=kv('远端回读',r.confirmed?stamp(r.confirmed):'未回读')+
    kv('首次到期前存证',r.early?'已核对':'未满足')+kv('非重叠抽查',r.spaced?'入选':'未入选');
  const base=s.repo+'blob/', p=s.folder+'window/';
  if(r.commit) {
    out+='<p>'+ref(base+r.commit+'/'+p+'issues/okx-'+r.bar+'.json','首版原件');
    if(s.complete&&known(r))out+=ref(base+s.branch+'/'+p+'answers/okx-'+r.bar+'-'+horizons[j]+'.json','相邻成交');
    if(r.parent_issued)out+=ref(base+studies[0].branch+'/'+studies[0].folder+'window/issues/okx-'+r.bar+'.json','主批输入');
    out+='</p>';
  }
  html('detail',out);
}
function list() {
  const rows=shown(), n=names(), size=Math.ceil(rows.length/chunk);
  choice('filter',Object.entries(filterModes).map(([k,v])=>[k,v[0]]),mode,k=>{mode=k;page=0;current=0;list()});
  text('legend','改判和再次判按 '+n.at(-1)+' 与五分钟前的同期限方向比较。筛选仅影响明细。绿色为正确，棕色为错误。点选一行查看签发和成交。');
  const group=rows.slice(page*chunk,(page+1)*chunk);
  const table=$('list');
  table.style.setProperty('--n',n.length);
  table.innerHTML=`<div class="record head"><span>北京时间</span>${n.map(m=>'<span>'+m+'</span>').join('')}<span>实际</span></div>`;
  if(!group.length)table.innerHTML+='<div class="empty">没有匹配的记录</div>';
  if(!group.some(r=>r.slot===current))current=group[0]?.slot;
  for(const r of group) {
    const b=document.createElement('button');
    b.className='record';
    b.setAttribute('aria-pressed',String(r.slot===current));
    const span='<span>'+date(r.bar).slice(8,10)+'日 '+short(r.bar)+'</span>';
    b.innerHTML=span+(!r.issued?'<span class="gap">漏发</span>':
      r.sides.map(x=>`<span class="${known(r)?(x===r.actual?'pos':'neg'):''}">${direction(x)}</span>`).join('')+
      '<span>'+(known(r)?direction(r.actual):r.state==='pending'?'待核':'缺测')+'</span>');
    b.onclick=()=>{
      current=r.slot;
      table.querySelectorAll('button').forEach(btn=>btn.setAttribute('aria-pressed',String(btn===b)));
      details(r);
      if(window.innerWidth<=740)$('detail').scrollIntoView({block:'nearest'});
    };
    table.appendChild(b);
  }
  $('prev').disabled=page===0;
  $('next').disabled=page+1>=size;
  $('download').disabled=!rows.length;
  text('info',(size?page+1:0)+' / '+size+' 页 · '+rows.length+' 组');
  details(group.find(r=>r.slot===current));
}
function reset(){
  mode='all';
  summary();
  const rows=shown();
  // Keep the full chronological grid, including gaps. Open at the last scored trade.
  let i=rows.findLastIndex(known);
  if(i<0)i=rows.findLastIndex(r=>r.issued);
  page=i<0?0:Math.floor(i/chunk);
  current=rows[i]?.slot??0;
  list();
}
$('scope').onchange=reset;
$('next').onclick=()=>{page++;current=0;list()};
$('prev').onclick=()=>{page--;current=0;list()};
$('download').onclick=()=>{
  const arr=[['样本','位置','分钟','状态','收盘时间','实际签发','起点价格',...names(),'实际方向','应到时间','到期首笔价','到期首笔时间','前一笔价','前一笔时间','到期成交号','前一笔编号','首次到期前存证','签发原件SHA256']];
  const dt=x=>x?date(x).slice(0,23).replace('T',' '):'';
  for(const r of shown())arr.push([sample().label,r.slot,horizons[j],label[r.state],dt(r.bar),dt(r.issued),r.price,...names().map((_,i)=>r.issued?direction(r.sides[i]):''),known(r)?direction(r.actual):'',dt(r.due),r.end_price,dt(r.end_t),r.previous_price,dt(r.previous_t),r.end_id,r.previous_id,r.issued?(r.early?'是':'否'):'',r.sha]);
  arr[0].push(...names().map(name=>name+' 与前条'));
  shown().forEach((r,k)=>arr[k+1].push(...names().map((_,i)=>call(r,i))));
  const csv=arr.map(row=>row.map(x=>'"'+String(x??'').replaceAll('"','""')+'"').join(',')).join('\r\n');
  const file=new Blob(['\ufeff'+csv],{type:'text/csv;charset=utf-8'});
  const a=document.createElement('a'); a.href=URL.createObjectURL(file);
  a.download='V23-'+sample().key+'-'+horizons[j]+'m-'+$('scope').value+'-'+mode+'.csv';
  a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000);
};
reset();

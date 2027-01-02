// User-initiated, foreground-only. No request is made during replay.
let book, memoryOnly=false, invalidStore=false, session, nextRefresh, expiry;
const restricted=new Map(), throttled=new Map();
function getBook() {
  if (book) return book;
  let target;
  try {
    target=window.localStorage;
    target.setItem('v23-studio/test','1'); target.removeItem('v23-studio/test');
  } catch {
    const m=new Map();
    target={get length(){return m.size;},getItem:k=>m.get(k)??null,
      setItem:(k,v)=>m.set(k,v),key:i=>[...m.keys()][i]};
    memoryOnly=true;
  }
  const root='v23-studio/';
  const store={get length(){return target.length;},getItem:k=>target.getItem(root+k),
    setItem:(k,v)=>target.setItem(root+k,v),key:i=>{
      const k=target.key(i);
      return k?.startsWith(root)?k.slice(root.length):null;
    }};
  book={db:Ledger.createLedger(store,()=>invalidStore=true),store};
  return book;
}
function issueRow(issue) {
  const {db,store}=getBook();
  const guard=issue.guard;
  let extra;
  try {extra=JSON.parse(store.getItem('levels/'+issue.id));} catch {invalidStore=true;}
  const calls=issue.calls.map((c,j)=>{
    const a=db.answer(issue,c);
    return {h:c.minutes,d1:c.direction,g2:c.shown,due:c.due,reason:guard.reasons[j],
      level:extra?.levels[j],group:extra?.groups[j],c1:extra?.signs[j],
      withdrawn:!!(db.withdrawal(issue)||db.callWithdrawal(issue,c)),
      ...(a?{end:a.trade.t,end_id:a.trade.trade_id,end_price:a.trade.price,truth:a.actual}:{})};
  });
  return {t:issue.bar,venue:issue.venue,issued:issue.firstVisibleAt,quoted:issue.quote.t,
    price:issue.quote.price,trade:issue.quote.trade_id,limit:guard.limitBp,ref:guard.context.close,
    calls,live:true,extra:{d6:guard.d6.scores.map(Math.sign),local:guard.local.scores.map(Math.sign)}};
}
function planView(p) {
  if (!p) return null;
  const {signal:s,status,open_trade:q}=p;
  return {...s.plan,t:s.t,open_at:s.plan.entry_open_ms,deadline:s.plan.deadline_ms,status,opening:q?.price,review:p.exitReview};
}
function records(venue) {
  const {db}=getBook();
  const rows=db.issues(venue).map(issueRow);
  const byTime=new Map(rows.map(r=>[r.t,r]));
  for (const p of db.plans(venue)) {
    const t=p.signal.t;
    if (!byTime.has(t)) byTime.set(t,{t,venue,live:true,noIssue:true});
    byTime.get(t).plan=planView(p);
  }
  return [...byTime.values()].sort((a,b)=>a.t-b.t);
}
function endSession() {
  clearTimeout(nextRefresh); clearTimeout(expiry);
  session?.abort.abort();
  session=null;
}
function current(s) {
  return session===s && S.mode==='live' && !document.hidden && S.tab==='board';
}
function allow(s) {
  if (!current(s)) throw Error('监测已暂停');
  if (restricted.has(s.venue)) throw Error('公开接口拒绝访问，已停止监测');
  if (Date.now()<(throttled.get(s.venue)||0)) throw Error('请求受到限流，已暂停一分钟');
}
function newSession() {
  const s={venue:S.venue,abort:new AbortController(),attempts:new Map(),rows:records(S.venue)};
  s.fetch=async(url,opts)=>{
    allow(s);
    const u=new URL(url),base=s.venue==='okx'?'https://www.okx.com/api/v5/':'https://fapi.binance.com/fapi/';
    if (!u.href.startsWith(base)||!['public/time','market/history-candles','market/candles',
        'market/trades','market/history-trades','v1/time','v1/klines','v1/trades'].includes(u.pathname.slice(new URL(base).pathname.length)))
      throw Error('仅允许公开行情');
    const res=await fetch(u.href,{...opts,method:'GET',credentials:'omit',redirect:'error',
      signal:AbortSignal.any([s.abort.signal,opts.signal])});
    if ([401,403,418,451].includes(res.status)) {
      restricted.set(s.venue,res.status);s.abort.abort();
    }
    if (res.status===429) throttled.set(s.venue,Date.now()+60000);
    allow(s);
    return res;
  };
  s.clock=()=>Market.exchangeTime(s.venue,s.fetch);
  return s;
}
function paused(message) {
  S.live={venue:S.venue,bars:[],rows:records(S.venue),message};
  S.loading=false;
  renderBoard();
}
function activate() {
  endSession();
  if(S.mode!=='live'||document.hidden||S.tab!=='board') return;
  session=newSession();
  S.live={venue:S.venue,bars:[],rows:session.rows};
  S.loading=true;renderBoard();
  cycle(session);
}
async function recheck(s) {
  const {db}=getBook(),now=s.clock();
  if(!now) return;
  for (const p of db.plans(s.venue).filter(x=>['pending_open','awaiting_open_evidence'].includes(x.status))) {
    const open=p.signal.plan.entry_open_ms;
    if (now<open) continue;
    const status=now>open+15000?{status:'opening_window_elapsed'}:await Market.opening(s.venue,p.signal,s.fetch);
    allow(s);
    db.updatePlan(p,[p.status],status);
  }
}
async function settleOne(s) {
  const {db}=getBook(),now=s.clock();
  if(!now||s.checking)return;
  await reviewPaper(s);
  allow(s);
  for(const issue of db.issues(s.venue).reverse())for(const call of issue.calls) {
    const k=issue.id+'/'+call.minutes;
    if(now<call.due||now-call.due>86400000||db.answer(issue,call)||now<(s.attempts.get(k)??0)) continue;
    s.checking=true;
    s.attempts.set(k,now+(now-call.due<30000?5000:300000));
    try {
      const trade=await Market.settlement(s.venue,call.due,s.fetch);
      allow(s);
      if (trade)db.settle(issue,call,trade,s.clock());
    } finally {s.checking=false;}
    return;
  }
}
function issueOnScreen() {
  const context=$('liveStrip');
  if (!context||document.hidden||$('modal').open||S.expanded)return false;
  const box=context.getBoundingClientRect();
  return box.width>0 && box.height>0 && box.top>=0 && box.bottom<=innerHeight &&
    context.contains(document.elementFromPoint(box.left+box.width/2,box.top+box.height/2));
}
const painted=()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
function provisional(s,pred,q) {
  const guard=pred.guard,c=s.calc.c,groups=C1.classify(c,guard);
  return {t:pred.t,venue:s.venue,price:q.price,limit:guard.limitBp,ref:guard.context.close,
    preview:true,live:true,calls:H.map((h,j)=>({h,d1:pred.directions[j],g2:guard.shown[j],
      c1:Math.sign(c.scores[j]),level:c.levels[j],group:groups[j],reason:guard.reasons[j]})),
    extra:{d6:guard.d6.scores.map(Math.sign),local:guard.local.scores.map(Math.sign)}};
}
function usable(s,q,bar) {
  const now=s.clock();
  return current(s) && now && now<bar+STEP && Ledger.fresh(q,s.venue,now,bar);
}
function publish(s,row,q,now) {
  const {db}=getBook();
  s.rows=records(s.venue);
  const recent=db.plans(s.venue).at(-1);
  const plan=recent?.signal.t===row.t?planView(recent):null;
  S.live={venue:s.venue,bars:s.snapshot.bars,price:q.price,now,expires:Math.min(q.t+5000,row.t+STEP),rows:s.rows,
    row:{...row,plan,tag:s.cTag,extra:{...row.extra,scores:s.early?.scores,reason:s.early?.reason}},
    last:recent && recent.signal.t<row.t ? planView(recent):null,
    planWarning:s.planWarning,checking:s.entryLoading};
  S.loading=false;
  clearTimeout(expiry);
  const until=Math.min(q.t+5000,row.t+STEP);
  expiry=setTimeout(()=>{
    if(current(s)&&S.live.expires===until)paused('报价或收盘已过期，等待重新核验');
  },Math.max(1,until-now+1));
  renderBoard();
}
async function entryAssessment(s,guard,q) {
  const {db}=getBook(),{venue}=s,bar=s.calc.prediction.t;
  if (!s.early && !s.entryLoading && (!s.retryEntry||Date.now()>=s.retryEntry)) {
    s.entryLoading=true;
    try{
      const snapshot=await Market.market(venue,s.fetch);
      allow(s);
      if (snapshot.bars.at(-1).t!==bar||snapshot.bars.slice(-289).some((b,i)=>
        ['t','open','high','low','close','volume'].some(k=>b[k]!==s.snapshot.bars[i][k])))
        throw Error('历史与近期收盘不符');
      s.snapshot=snapshot;
      const early=Model.latest(venue,snapshot.bars,snapshot.asOf,s.m.early);
      const candidate=C1.candidate(venue,snapshot.bars,snapshot.asOf,s.m.c1,guard);
      s.cTag=candidate.reason;
      s.early=early;
      s.planWarning=early.side*s.calc.event?.side<0?'T9 拦截反向计划':'';
    } catch {
      allow(s);
      s.retryEntry=Date.now()+30000;
      s.planWarning='完整历史尚未通过校验，暂停入场判断';
    } finally{s.entryLoading=false;}
  }
  const sig=s.early;
  if (!sig?.plan||s.planWarning||!usable(s,q,bar))return;
  let p=db.plans(venue).find(x=>x.signal.t===bar);
  if (p && p.status!=='pending_open')return;
  const path=await Market.planPath(venue,sig,s.fetch,q);
  allow(s);
  if (!usable(s,q,bar)) return;
  if(!p) p=db.plan(sig,s.clock());
  if(path.stopTouched)db.updatePlan(p,['pending_open'],{status:'wait_stop',checked_ms:path.checkedAt});
}
async function cycle(s) {
  if(!current(s))return;
  let wait=1800;
  try {
    allow(s);
    const {venue}=s,{db,store}=getBook();
    s.m??=await weights(venue);
    allow(s);
    // Opening verification is time limited. Do this before loading another 1,152 bars.
    if (!s.clock()) await Market.quote(venue,s.fetch,1);
    await recheck(s);
    if (!s.snapshot||s.snapshot.bars.at(-1).t!==Math.floor(s.clock()/STEP)*STEP) {
      const snap=await Market.directionMarket(venue,s.fetch);
      allow(s);
      s.calc=inference(venue,snap.bars,snap.asOf,s.m);
      s.snapshot=snap; s.early=null; s.planWarning=''; s.retryEntry=0;s.cTag=null;
    }
    const t=s.calc.prediction.t;
    const q=await Market.quote(venue,s.fetch,100);
    allow(s);
    if (!usable(s,q,t)) throw Error('等待当前时段的新成交');
    const now=s.clock(),pred=protect(s.calc,q);
    db.seenVenue(venue,now);
    let issue=db.find(venue,t);
    if(!issue && now<t+90000) {
      publish(s,provisional(s,pred,q),q,now);
      await painted();
      if (usable(s,q,t)&&issueOnScreen()&&s.clock()<t+90000) {
        const seen=s.clock();
        if(seen<t+90000){
          issue=db.issue(pred,q,seen);
          const key='levels/'+issue.id;
          if(!store.getItem(key))store.setItem(key,JSON.stringify({
            groups:C1.classify(s.calc.c,issue.guard),levels:s.calc.c.levels,signs:s.calc.c.scores.map(Math.sign)
          }));
        }
      }
    }
    if(!usable(s,q,t))throw Error('需要更新本根报价');
    if(issue)for(const call of issue.calls) {
      if (!call.shown||db.callWithdrawal(issue,call)) continue;
      const at=s.clock();
      const crossing=[...Market.priorQuotes(q),q].find(trade=>Ledger.fresh(trade,venue,at,issue.firstVisibleAt) &&
        Guard.invalidated(issue,call,trade));
      if(crossing && at<t+STEP)db.withdrawCall(issue,call,at,'逆向价格触线',crossing);
    }
    const row=issue?issueRow(issue):provisional(s,pred,q);
    publish(s,row,q,s.clock());
    await entryAssessment(s,issue?.guard||pred.guard,q);
    allow(s);
    if(usable(s,q,t)) publish(s,row,q,s.clock());
    // Keep adjudication independent of the ticker, so missing proof cannot block it.
    settleOne(s).catch(()=>{if(current(s)&&restricted.has(venue))paused('公开接口拒绝访问，已暂停');});
    if(s.clock() && t+STEP-s.clock()<4000)wait=500;
  } catch (e) {
    if(!current(s))return;
    const denied=restricted.get(s.venue);
    paused(denied?'交易所拒绝访问（HTTP '+denied+'），已停止监测':
      (e.name==='TypeError'?'无法连接公开行情，请检查网络与浏览器访问权限':e.name==='AbortError'?'行情请求超时':esc(e.message||'行情暂缺')));
    wait=Math.max(8000,(throttled.get(s.venue)??0)-Date.now());
  }
  if(current(s)&&!restricted.has(s.venue))nextRefresh=setTimeout(()=>cycle(s),wait);
}

// Keep paper exits independent from the direction receipt and the historical P98 simulation.
async function reviewPaper(s) {
  const {db}=getBook();
  const now=s.clock();
  for(const record of db.plans(s.venue)) {
    if (record.status!=='entry_confirmed' || record.exitReview?.status==='done')continue;
    const paper=Paper.newPaper(record.signal,record.open_trade,Paper.defaults);
    const {open,due}=paper.plan, bars=s.snapshot.bars;
    if(open<bars[0].t || now<open || record.exitReview?.asOf===bars.at(-1).t && now<due) continue;
    let result=Paper.simulate(paper,bars),end=null;
    const key='plan/'+s.venue+'/'+open;
    if (now>=due && result.status==='pending'&& now>=(s.attempts.get(key)||0)) {
      s.attempts.set(key,now+(now<due+15000?3000:300000));
      end=await Market.settlement(s.venue,due,s.fetch);
      allow(s);
      if (end) result=Paper.simulate(paper,bars,end);
    } else if(record.exitReview?.asOf===bars.at(-1).t)continue;
    db.updatePlan(record,['entry_confirmed'],{exitReview:{...result,asOf:bars.at(-1).t,
      end,through:bars.filter(b=>open<b.t&&b.t<=due)}});
  }
}

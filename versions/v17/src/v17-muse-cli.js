// This observer does not arm or modify any notification task.
const RUNTIME_HASH='__V17_HASH__',folder=path.join(__dirname,'.v17-paper'),file=path.join(folder,'observer.json');
function verify(){
 must(sha(fs.readFileSync(__filename,'utf8').replace(RUNTIME_HASH,'__V17_'+'HASH__'))===RUNTIME_HASH,'校验失败，请使用完整原件');
 must(sha(JSON.stringify(MODEL))===KEY&&pullModel.venue==='okx'&&pullModel.direction.w.length===26,'模型不符')
}
function readBook(){
 if(!fs.existsSync(file))return {version:RUNTIME_HASH,cut:0,book:[],vol:[]};
 const state=JSON.parse(fs.readFileSync(file,'utf8'));
 must(state.version===RUNTIME_HASH&&Number.isSafeInteger(state.cut)&&state.cut%F===0,'记录版本或时间不符');
 observerBook.checked(state.book);
 must(sha(JSON.stringify([state.cut,state.book,state.vol]))===state.checksum,'记录校验失败');
 return state
}
function saveState(book,cut){
 const vol=[...slotCache],tmp=file+'.'+crypto.randomUUID();
 fs.writeFileSync(tmp,JSON.stringify({version:RUNTIME_HASH,cut,book,vol,checksum:sha(JSON.stringify([cut,book,vol]))}),{mode:0o600,flag:'wx'});
 fs.renameSync(tmp,file)
}
function calculate(z){
 validateSnap(z);
 const xs=z.xs,hh=trends(z.hs,z.hs.length),all=tape14(xs,hh,xs.length-7,MODEL),seeds=[];
 for(let i=xs.length-1;i>=xs.length-7;i--){
  const raw=all[i];
  if(raw.call)seeds.push({t:raw.t,due:raw.t+6*F,price:xs[i].c,s:raw.call,limit:levels(xs[i],raw,.1,raw.call).limit})
 }
 return V17.scan(xs,z.hs,seeds,pullModel,'okx')
}
function selftest(){
 const at=Date.UTC(2026,9,1),q={at:at+14000,price:100},z={xs:[{t:at-F,c:100}],cut:at,q},t={at,due:at+5*F,s:1,pass:true,risk:false,limit:95};
 const a=observerBook.update([], [t],z,at+15000);
 must(a.length===1&&observerBook.update(a,[t],z,at+15000).length===1);
 must(!observerBook.update([],[t],{...z,q:{at:at+91000,price:100}},at+92000).length);
 const b=observerBook.update(a,[],{cut:t.due,xs:[{t:t.due-F,c:101}],q:{price:101,at:t.due}},t.due+500);
 must(observerBook.summary(b,t.due).selected.correct===1);
 for(const s of [1,-1]){
  const f={vector:Array(26).fill(0),reference:100,s,limit:100-s,move:-.1};
  must(Number.isFinite(V17.decide(f,pullModel).dir));
  must(!V17.decide({...f,reference:f.limit},pullModel).pass)
 }
 return {checks:'模型、过期、去重、双向失效和到期计分通过'}
}
async function operate17(mode,get=snapshot){
 verify();
 if(mode==='--test')return selftest();
 must(['--status','--check','--run'].includes(mode),'参数无效');
 const write=mode==='--run';
 const lock=path.join(folder,'active.lock');
 if(write){fs.mkdirSync(folder,{recursive:true,mode:0o700});fs.writeFileSync(lock,String(process.pid),{flag:'wx',mode:0o600})}
 try{
  const st=readBook();
  if(mode==='--status')return {last:st.cut?bj(st.cut):null,summary:observerBook.summary(st.book,Date.now())};
  for(const [day,vs] of st.vol)slotCache.set(day,vs);
  const z=await get();
  must(z.cut>=st.cut,'时间倒退');
  const rows=calculate(z),live=rows[0];
  const book=observerBook.update(st.book,rows,z,z.at);
  if(write&&z.cut>st.cut)saveState(book,z.cut);
  return {checked:true,saved:write&&z.cut>st.cut,cut:bj(z.cut),venue:VENUE,tradeTime:bj(z.q.at),price:z.q.price,
   direction:live?.active?side(live.s):'观望',state:live?.phase||'等待原信号',pattern:live?.shape||null,
   risk:live?.risk&&!live.lost?'触线风险偏高':null,limit:live?.active?live.limit:null,expires:live?.active?bj(live.due):null,
   summary:observerBook.summary(write?book:st.book,z.cut)}
 }finally{if(write)fs.unlinkSync(lock)}
}
if(require.main===module)operate17(process.argv[2]).then(result=>console.log(JSON.stringify({ok:true,notify:false,...result}))).catch(e=>{
 console.log(JSON.stringify({ok:false,notify:false,status:'暂停',reason:e.code==='EEXIST'?'本轮已在运行，请核对进程':e.message}));process.exitCode=1
});
module.exports={calculate,operate17,verify,observerBook,V17,pullModel};

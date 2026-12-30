// One supplementary path-ranking model. Its ranking is never a fill or a probability quote.
import {features} from "./model.mjs";
import {band} from "./confidence.mjs";

const symbols={okx:"BTC-USDT-SWAP",bn:"BTCUSDT"};
const STEP=300000,DAY=STEP*288, END=1797379200000;
const hashes={okx:"cbdb4b90610cf16f9695d21106358e535e8851ef31b03c845aa1a4c70cfd5dd5",bn:"f64bad8b02f26d46926097c50b31bd3323e3b4cb95e68de46e869058f070a756"};
function check(ok,msg){ if(!ok) throw Error(msg); }

function validate(v,m) {
  check(Object.hasOwn(symbols,v)&&m?.version==="V23-Q1"&&m.venue===v&&m.symbol===symbols[v]&&
    m.calibrated===END&&m.fit_end===END-90*DAY&&
    m.features?.length===51&&new Set(m.features).size===51&&
    m.head?.classes?.join()==="0,1"&&m.head.bias?.length===1&&Number.isFinite(m.head.bias[0])&&
    m.head.trees?.length===1&&m.head.trees[0]?.length===80&&Number.isFinite(m.cut)&&m.cut>0&&m.cut<1,
    "Q1 模型与市场或冻结时间不匹配");
}

export async function loadOpportunity(v,fetcher=fetch) {
  check(Object.hasOwn(symbols,v),"Q1 合约不匹配");
  const res=await fetcher(new URL("./q1-"+v+".json",import.meta.url),
    {cache:"no-cache",signal:AbortSignal.timeout(10000)});
  check(res.ok,"Q1 参考资料暂不可用");
  const bytes=await res.arrayBuffer();
  const digest=await crypto.subtle.digest("SHA-256",bytes);
  const actual=Array.from(new Uint8Array(digest),x=>x.toString(16).padStart(2,"0")).join("");
  check(actual===hashes[v],"Q1 参考资料校验失败");
  const m=JSON.parse(new TextDecoder().decode(bytes));
  validate(v,m);
  check(m.reference?.length===2&&typeof m.entry_support==="boolean","Q1 历史账本缺失");
  function seal(x) {
    if(x&&typeof x==="object") {
      Object.values(x).forEach(seal);
      Object.freeze(x);
    }
  }
  seal(m);
  return m;
}

function score(m,x) {
  let z=m.head.bias[0];
  for(const tree of m.head.trees[0]){
    let idx=0;
    for(let level=0;level<3;level++){
      const [j,cut,left,right]=tree[idx];
      idx=x[j]<=cut?left:right;
    }
    z+=tree[idx][4];
  }
  check(Number.isFinite(z),"Q1 排序异常");
  return 1/(1+Math.exp(-z));
}

export function pairScores(m,bars) {
  const cols=m.features;
  const x=features(bars,cols);
  const y=x.map((z,j)=>/^(body$|ret|eff|loc)/.test(cols[j])?-z:z);
  for(const [a,b] of [["upper","lower"],["up_gap","down_gap"]]){
    const i=cols.indexOf(a),j=cols.indexOf(b);
    y[i]=x[j]; y[j]=x[i];
  }
  return [score(m,x),score(m,y)];
}

export function opportunity(venue,bars,asOf,m,guard) {
  validate(venue,m);
  const t=bars.at(-1)?.t, warm=11+(t-STEP)%DAY/STEP;
  const input=bars.slice(-(289+warm));
  check(Number.isSafeInteger(asOf)&&Number.isSafeInteger(t)&&t%STEP===0&&
    t>END&&t<=asOf&&asOf<t+STEP&&input.length===289+warm&&
    input.every(b=>(b.venue??venue)===venue&&(b.symbol??symbols[venue])===symbols[venue])&&
    guard?.version==="V23-G2"&&guard.d6.venue===venue&&guard.d6.t===t&&
    guard.shown?.length===3&&guard.shown.every(x=>[0,-1,1].includes(x)),
    "Q1 需要同刻 G2 以及完整冷却历史");
  let used=0,last=-100;
  for(let i=288;i<input.length;i++) {
    const scores=pairScores(m,input.slice(i-288,i+1));
    const side=Math.sign(scores[0]-scores[1]);
    const raw=side!==0&&Math.max(...scores)>=m.cut;
    const spaced=raw&&i-last>=12;
    if(raw) last=i;
    if(spaced&&i>=299) used++;
    if(i===input.length-1) {
      const reason=!raw?"below":!spaced?"spacing":used>3?"quota":
        side!==guard.shown[0]?"guard":"admitted";
      const approved=reason==="admitted";
      return {version:m.version,venue,t,reason,used,scores,side:approved?side:0,
        plan:approved?band(input,side):null};
    }
  }
}

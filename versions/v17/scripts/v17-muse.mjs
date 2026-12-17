import {readFileSync,writeFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
const load=name=>readFileSync('src/'+name,'utf8'),hash=b=>createHash('sha256').update(b).digest('hex');
const base=load('muse-v15.txt');
const core=base.slice(base.indexOf("'use strict';"),base.indexOf('function infer('));
const code=[
 `/*
BTC V17.1 / OKX BTC-USDT-SWAP 独立静默研究，Node.js 18+ 和 curl。只访问公开行情，不读取账户或下单。
在单独目录 ~/workspace/btc-v17-paper 中原样保存为 v17.cjs，不改动任何旧任务或记录。
依次执行 node v17.cjs --test 与 node v17.cjs --check。均退出 0 且 ok=true，核对交易所和文件后才可启用独立验证。
仅在用户要求安装本文件后，按每 5 分钟收盘后 25 秒运行 node v17.cjs --run。已有同一任务时不重复建立。
不替换 V15，不转发盘中消息，不回补过期信号，不修改参数。数据异常暂停该轮，下一轮再查。
node v17.cjs --status 可查看本机 90 天的独立统计。只记首次核验价，不把历史回放当作新增样本。
*/`,
 core,"const pullModel="+load('v17-okx.json')+";",load('v17.js'),load('v17-book.js'),load('v17-muse-cli.js')
].join('\n');
if(!core.includes('async function snapshot')||code.split('__V17_HASH__').length!==2)throw Error('Incomplete observer');
export const observer=code.replace('__V17_HASH__',hash(code));
const size=Buffer.byteLength(observer);
export const paperPage=load('transfer.html')
 .replaceAll('V15','V17').replaceAll('/v15/signals','/v17').replace("location.origin+'/v15'","location.origin+'/v17/muse'")
 .replace('这里是 OKX 版 Muse 安装包。只看币安信号，请点左上角。','仅在 OKX 上静默验证。保留原来的盘中推送，V17 不发第二条提醒。')
 .replace('134 KB',Math.ceil(size/1000)+' KB').replace('134,410 字节',size.toLocaleString('en-US')+' 字节')
 .replace(/(<p class="quote" id="note">).*?(<\/p>)/,'$1请按附件单独安装 V17 静默验证版。先核对哈希，执行 --test 和 --check。两项都通过才建立独立任务，每 5 分钟收盘后 25 秒执行 --run。保留现有任务、参数和记录。V17 不发盘中推送，不连账户，不下单。请报告验证结果和是否实际建立任务。$2')
 .replace('首次安装还需由 Muse 下载约 115 MB 的模型权重。','复核模型已包含在附件中，独立保存记录。')
 .replace('__HASH__',hash(observer)).replace('__BYTES__',Buffer.from(observer).toString('base64'));
if(process.argv[2]==='--export')writeFileSync('../muse/v17.cjs',observer)

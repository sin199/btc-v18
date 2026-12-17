import fs from 'node:fs'
const read=name=>fs.readFileSync(new URL(name,import.meta.url),'utf8')
const single=name=>read(name).replace(/^import .*$/gm,'').replace(/^export /gm,'')
const note=`/*
BTC V18 · 第十五轮 · OKX BTC-USDT-SWAP 量价版 · 仅模拟
请将本附件原样存为 ~/workspace/btc-v18/v18.mjs，Node.js 22+ 及 curl。
先执行 node v18.mjs --test 和 node v18.mjs --check。两次 ok=true 后才可在用户明确要求时启用独立任务。
每 5 分钟收盘后 20 秒执行一次 node v18.mjs --run。仅当 notify=true 且当前毫秒数小于 deliverBeforeMs 才转发 message 原文。
false 静默，不补发，不自行分析或改参数。保留其他任务及历史，不读账户、不下单。只把该版本同源提醒计入 node v18.mjs --status。
完整逐笔成交模型另在网页 OKX 前台运行。本文件为独立量价版，未通过收益检验。参数有效至北京时间 2027-01-15 08:00 收盘，过期暂停。
*/
`
const body=single('../web/engine.mjs')+single('../web/market.mjs')+read('muse.mjs').replace(/^import .*from '\.\.\/web\/.*$/gm,'').replace(/^const config=.*$/m,'const config='+read('../web/okx.json'))
fs.writeFileSync(process.argv[2]||'v18.mjs',note+body)

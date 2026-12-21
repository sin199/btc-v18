<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#101213"><meta name="color-scheme" content="dark"><meta name="referrer" content="no-referrer">
<title>XAU/USD · 现货黄金方向看板</title>
<link rel="icon" href="data:,">
<style>/*STYLE*/</style></head>
<body>
<main>
<header><div class="brand">
<svg width="44" height="42" viewBox="0 0 49 44" fill="none" aria-hidden="true">
 <defs><linearGradient id="metal" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#fff0ba"/><stop offset=".58" stop-color="#e5b665"/><stop offset="1" stop-color="#b07634"/></linearGradient></defs>
 <g fill="url(#metal)"><path d="M16 7h17l3 11H13zM5 21h15l3 12H2zM29 21h15l3 12H26z"/></g>
 <path d="M16 7l4-4h11l2 4M5 21l4-3h8l3 3m9 0 3-3h8l4 3" fill="#fff0bd"/>
 <path d="M2 33h21v3H2zm24 0h21v3H26z" fill="#9e6d32"/>
</svg>
<div><h1>XAU<span>/</span>USD</h1><p>现货黄金 · 研究版</p></div></div>
<nav class="seg"><button id="live" aria-pressed="true">实时</button><button id="past">回放</button></nav></header>
<div class="strip"><span id="status" role="status">核对行情中</span><span id="asof">北京时间</span></div>
<section id="warning" hidden></section>
<div id="main">
<div class="grid">
<section class="card market">
<div class="row"><span id="quoteTitle" class="minor">5 分钟收盘价</span><div class="tabs" id="range"><button data-v="1">1时</button><button data-v="4" aria-pressed="true">4时</button><button data-v="12">12时</button></div></div>
<div class="value"><strong id="price">—</strong><span>美元 / 盎司</span><b id="change"></b></div>
<div id="chartBox"><svg id="chart" role="img" aria-label="所选时点之前的黄金收盘价走势"></svg></div>
<div id="highlow" class="row"></div>
<div id="online" class="row"><span id="nextTime"></span><button id="refresh"><svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M20 4v6h-6M4 20v-6h6M4 10a8 8 0 0 1 15-2M20 14a8 8 0 0 1-15 2"/></svg>刷新</button></div>
<div id="timeline" hidden><input id="seek" type="range" min="0" step="1" aria-label="选择五分钟收盘时点"><div class="row"><button id="before">上一信号</button><button id="after">下一信号</button><button id="end">回到末尾</button></div></div>
</section>
<section class="card panel">
<div class="row"><h2>方向信号</h2><span id="phase" class="minor">独立判断</span></div>
<div id="models"></div>
<div id="detail"></div>
</section></div>
<section class="card score">
<div class="row"><h2>方向复核</h2><div class="seg" id="horizon"><button data-v="30">30分</button><button data-v="45" aria-pressed="true">45分</button><button data-v="60">60分</button></div></div>
<div class="row filters"><div class="tabs" id="basis"><button data-v="0" aria-pressed="true">近期回放</button><button data-v="1">本机记录</button><button data-v="2">样本外</button></div>
<select id="side" aria-label="选择多空"><option value="0">全部方向</option><option value="1">仅看多</option><option value="-1">仅看空</option></select></div>
<p class="minor" id="window"></p>
<div id="scores"></div>
<div class="minor" id="info"></div>
</section>
<section class="card ledger" id="ledger">
<div class="row"><h2>逐条记录</h2><button id="export">导出 CSV</button></div>
<div class="cols minor"><span>北京时间</span><span>模型</span><span>方向</span><span>结果</span></div>
<div id="log"></div>
<div class="row" id="pages"><button id="prev">上一页</button><span class="minor" id="page"></span><button id="next">下一页</button></div>
</section>
</div>
<details class="help"><summary>数据来源与黄金适配说明</summary>
<p>这里的 XAU/USD 指场外现货黄金，按美元每金衡盎司报价。数据为新浪外汇参考价，可能延迟或与交易商报价不同。图表采用已完成的 5 分钟线，休市期间暂停更新。独立于 BTC 看板，不连接账户。</p>
<p><b>V15 盘中</b>　用黄金多周期涨跌、区间位置、波动和小时趋势判断方向。方向与幅度模型同向，分数达到训练期阈值后才给出观察。30 分钟内不重复触发，提前跌破或升破失效线会退出。</p>
<p><b>V16 趋势</b>　4 小时均线、ADX、DI、布林带、日线强逆势过滤，结合小时均线及 15 分钟触发。确认后跟踪趋势。这里仅按短周期核对方向，不能代表多日持有表现。</p>
<p><b>V17 复核</b>　在 V15 触发后的下一根完整五分钟线检查回撤和延续，只保留对原方向的支持，未通过不反手。</p>
<p>现货黄金没有统一的全市场主动成交量。黄金版不使用 BTC 资金费、主动量差、成交额、标记价或原模型权重。V15、V17 使用 HistData 的 XAU/USD 分钟买价分期训练，V16 保留趋势规则并移除量差要求。历史源和实时源不同，样本外结果未证明有稳定优势。</p>
<p>延迟 5 分钟后按收盘价作为起点，比较 30、45、60 分钟后的收盘价，平盘计未中。未到期和跨缺口不计分。只看方向，不含点差和手续费。近期回放由已完成行情复算。本机记录仅保留该浏览器打开页面时实际看到的新触发，最多保留 30 天，断线不补写信号。</p>
</details>
<footer>黄金适配版 · 仅供模拟研究</footer>
<noscript>请启用 JavaScript 查看行情与回放。</noscript>
</main><script>
'use strict'
/*ENGINE*/
/*APP*/
</script></body></html>

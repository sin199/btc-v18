<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#0a1019"><meta name="color-scheme" content="dark">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src https://fapi.binance.com https://data-api.binance.vision; img-src data:; base-uri 'none'; form-action 'none'">
<title>BTCUSDT · 双版信号对照</title>
<style>/*STYLE*/</style>
</head>
<body>
<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>
<symbol id="icon-clock" viewBox="0 0 24 24"><path d="M3 5v5h5M3.5 10a9 9 0 1 1 .7 6M12 7v5l3 2"/></symbol>
<symbol id="icon-radio" viewBox="0 0 24 24"><circle cx="12" cy="12" r="2"/><path d="M7 7a7 7 0 0 0 0 10M17 7a7 7 0 0 1 0 10M4 4a11 11 0 0 0 0 16M20 4a11 11 0 0 1 0 16"/></symbol>
<symbol id="icon-download" viewBox="0 0 24 24"><path d="M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4"/></symbol>
<symbol id="icon-left" viewBox="0 0 24 24"><path d="m15 5-7 7 7 7"/></symbol>
<symbol id="icon-right" viewBox="0 0 24 24"><path d="m9 5 7 7-7 7"/></symbol>
<symbol id="icon-retry" viewBox="0 0 24 24"><path d="M20 4v6h-6M4 20v-6h6M4 10a8 8 0 0 1 15-2M20 14a8 8 0 0 1-15 2"/></symbol>
</defs></svg>
<main>
<header>
  <div class="brand"><span class="btc">₿</span><div><h1>BTCUSDT <em>PLUS</em></h1><small>币安永续 · 双版对照</small></div></div>
  <nav class="seg" aria-label="行情来源"><button id="past" aria-pressed="true"><svg><use href="#icon-clock"/></svg>回放</button><button id="live" aria-pressed="false"><svg><use href="#icon-radio"/></svg>实时</button></nav>
</header>
<section class="status">
  <span id="state" role="status"></span><span id="where">北京时间</span>
</section>
<section id="notice" hidden></section>
<section id="workspace">
<div class="upper">
 <section class="card market">
  <div class="row"><span id="asset">5 分钟收盘价</span><div class="pills" id="ranges" aria-label="价格区间"><button data-value="1">1时</button><button data-value="4" aria-pressed="true">4时</button><button data-value="8">8时</button><button data-value="12">12时</button></div></div>
  <div class="quote"><strong id="price">—</strong><small>USDT</small><b id="pct"></b></div>
  <div class="plot"><svg id="line" role="img" aria-label="截至选中时点的收盘价格曲线"></svg></div>
  <div id="timeline">
   <div class="slider"><button id="prev" aria-label="前五分钟"><svg><use href="#icon-left"/></svg></button><input aria-label="回放时点" id="seek" type="range" min="0" step="1"><button id="next" aria-label="后五分钟"><svg><use href="#icon-right"/></svg></button></div>
   <div class="jumps"><button id="back">上一处分歧</button><button id="forward">下一处分歧</button><button id="end">回到末尾</button></div>
  </div>
  <div id="tick" hidden><div class="row"><p id="nextTime"></p><button id="refresh"><svg><use href="#icon-retry"/></svg>重新核验</button></div><small id="storage"></small></div>
 </section>
 <section class="card signals">
  <div class="row"><h2>信号对照</h2><span class="badge" id="different"></span></div>
  <div class="matrix headings"><span>模型</span><span><i>A</i> 原版</span><span><i>B</i> 增强版</span></div>
  <div id="signals"></div>
  <div id="insight"></div>
 </section>
</div>
<section class="card scores">
  <div class="row title"><h2>方向复核</h2><div class="seg" id="horizons" aria-label="持有时间"><button data-value="30">30分</button><button data-value="45">45分</button><button data-value="60" aria-pressed="true">60分</button></div></div>
  <div class="row controls"><span id="period"></span><div class="pills" id="side" aria-label="筛选方向"><button data-value="0" aria-pressed="true">全部</button><button data-value="1">多</button><button data-value="-1">空</button></div></div>
  <div class="matrix headings"><span>模型</span><span><i>A</i> 原版</span><span><i>B</i> 增强版</span></div>
  <div id="scoreRows"></div>
  <div id="extra"><div class="row"><b>原版观望时，增强版单独给方向</b><small>命中 / 已核对</small></div><div id="additions"></div></div>
  <div class="note" id="note"></div>
</section>
<section class="card ledger">
  <div class="row"><h2>逐条记录</h2><button id="download"><svg><use href="#icon-download"/></svg>导出 CSV</button></div>
  <div class="row filters"><div class="pills" id="models" aria-label="筛选模型"><button data-value="-1" aria-pressed="true">全部</button><button data-value="0">V15</button><button data-value="1">V16</button><button data-value="2">V17</button></div>
  <label><input type="checkbox" id="diffOnly">仅看分歧</label></div>
  <div class="loghead"><span>收盘时间</span><span>模型</span><span>原版</span><span>增强版</span></div>
  <div id="log"></div>
  <div class="row pages"><button id="older">上一页</button><span id="page"></span><button id="newer">下一页</button></div>
</section>
</section>
<details class="help">
 <summary>判断和计分规则</summary>
 <p>原版按 V15 盘中、V16 趋势、V17.1 复核的归档代码计算。每 5 分钟看一次已收盘数据，V16 每 15 分钟更新。只比较币安 BTCUSDT 永续。</p>
 <p><b>V15 增强</b>　在没有有效信号时，检查分数、幅度、主动量差与一小时成交均价是否同向。震荡时还要扫出区间后收回。已出现反转警告时暂停。</p>
 <p><b>V16 增强</b>　小时价格与现货、永续主动量差同向时为萌芽。15 分钟突破或回测均线后收回为形成。确认只跟随原版趋势。</p>
 <p><b>V17 增强</b>　原版复核通过但触线风险偏高时暂停。没有待复核的触发时，观察价格扫出区间后收回、主动量同向的假突破，独立标注。</p>
 <p><b>计分</b>　每个版本独立记录连续同向的首次出现。新增统计只看增强版新给方向、同一时点原版观望的记录。先延迟 5 分钟，以该时点收盘价为基准，再看 30、45、60 分钟收盘涨跌。平价计未中，观望、缺价和未到期不计入分母。不同版本样本不完全相同，时间窗口可以重叠。逐条记录中的横线代表该版本没有新方向段。</p>
 <p><b>实时模式</b>　只读币安公开行情。保持页面打开可自动复核。仅保留本浏览器最近 30 天实际看到的时点，断档后首见另算。补齐价格只用于结算，不补写当时没有看到的判断。回放和实时记录分开保存。</p>
</details>
<footer>独立研究版 · 仅作方向观察 · 未接入交易账户</footer>
<noscript>请在支持 JavaScript 的浏览器中打开本文件。</noscript>
</main>
<script>
'use strict'
/*LOGIC*/
</script>
</body></html>

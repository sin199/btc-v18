# V23 C1 研究看板

这是 [PR #18](https://github.com/sin199/btc-v18/pull/18) 中的平行研究。原有 G2、D1 及条件入场仍独立评分。C1 只挑出同向且排序靠前的时点。没有改原网站或自动下单功能。

## 使用

1. [下载离线回放](results/study.html)后在浏览器打开，无须账户。可选 5 个历史窗口、3 个期限与 3 档成本。点击月度数据或切换月份可看命中分母。逐笔回放保留 268 个主窗候选，另外四个窗口可分别选择，样本重叠。回放时间轴只显示当前位置及此前的蜡烛和当时能确认的结果。
2. 通过下方构建命令得到本机包。解压后运行 `python -B start.py` 并打开终端显示的回环地址。详见[使用说明](HOWTO.txt)。只读静态文件服务不会代理外部请求。市场行情由浏览器直接向所选交易所读取。无权访问、浏览器跨域限制、行情延迟或设备时钟异常均可能造成缺测。
3. 看方向分组和同类历史命中数，注意扣费警示。**精选不会自动给出入场。** 只有在 30 分钟强度排前 2%、C1 两期限同向、满足冷却和配额且 G2 同向后，才登记一根等待柱的模拟计划。下一次开盘时仅用当时的首笔核验。触线或首笔与开盘价不符时，保留已取消的记录。研究未证明有费后优势。

## 现场与历史的差异

- [历史主窗](HISTORY.md)方向以收盘价计。历史计划沿用[冻结办法](PLAN.md)。现场额外核对等候柱相对起点的整柱最差价格，触及方向界限也会取消。方向判定和条件计划分开。触线取消条件并不删除方向分母。[Q1 补充模型](Q1-RESULTS.md)只展示历史对照。
- G2 首次完整显示时，若已核验 C1 权重与同刻行情，才把标记和原件一起写入。未加载、两组行情不一致、存储错误、前台错过 90 秒窗口均不回填。等候模拟需 1,152 根完整快照、同根原件和新成交。重载、切换市场、页面隐藏后不得沿用旧的路径核验。等待柱中未满五秒的最新成交与高低价重新核对后才显示候选价带。
- 本机沿用导出 schema 2，增加可选的 `guard.c1` 与 `markets[].confidence`。原始 G2 方向与到期时间不变。C1 用独立的 `v23-c1-shadow-v1/` 本机记录。页面抽样只追踪观测到的失效、目标和到期成交。中途顺序可能缺测，本机记录不是独立的第三方时间证明。[240 格独立观察](CLOCK.md)采用独立的签发时钟、完整路径资料与 GitHub 分批回执，不与前台混算。

## 构建与测试

从本目录运行。要求 Python 3.12、Node.js 24。离线回放和便携包的构建仅用标准库。研究复算还需研究仓库的 Python 依赖。压缩包和静态目录须选新路径。

```sh
sha256sum -c OBSERVE.sha256
python -B build_study.py /tmp/C1-study.html
cmp /tmp/C1-study.html results/study.html
node test_study.mjs
python -B test_portable.py -v
python -B portable.py /tmp/V23-C1.zip
cd ../supervised
python -B build_live.py /tmp/v23-dist
node test_c1_live.mjs
node test_guard_ledger.mjs
node test_market.mjs
node --experimental-vm-modules test_live.mjs
python -B test_direction.py
python -B test_d6.py
python -B test_local_live.py
python -B test_observe.py
```

代码核对包括真实归档案例、两市场权重摘要、失效价、价格过期、首显超时、存储异常、行情缺失、开盘证据、分母和图表坐标。静态包以逐字节清单核对，拒绝未列出的文件和非本机主机头。测试使用内存请求和元素模拟，未替代浏览器实机检查。云端预览中继启动超时，实际布局和用户网络的行情可用性仍需核验。

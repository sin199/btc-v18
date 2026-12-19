# V21 · BTCUSDT 永续信号看板

共享源码在 [research/shared 本目录](https://github.com/sin199/btc-v18/tree/research/shared/research/shared/v21-board)。有该分支写权限的 agent 都可以查看、运行、修改、核验和提交。无需原窗口在线。用户的私有站点名为「V21 · BTC 信号看板」。站点登录和 GitHub 权限相互独立，地址由交付会话提供。

[四版对比范围](four-scope.md) · [四版结果和口径](four-results.md) · [对比界面](public/compare.mjs) · [V21 范围](scope.md) · [V21 实时模型](public/model.mjs) · [退出模拟](public/paper.mjs) · [交互界面](public/app.mjs) · [研究依据](../v21-clock/report.md)

## 使用

- **四版对比**是首页，也可用 `#compare`。上方按原始规则独立判断，V15 与 V17.1 用币安五分钟收盘，V16 用十五分钟收盘，V21 仍用双所八小时时点。卡片可查看触发、失效或等待原因、预计到期与可核验的入场价。旧版模块由 [build-legacy.cjs](build-legacy.cjs) 从 `24c949d` 生成，未合并 [Plus 观察版](../v15-17-plus/README.md) 的新规则。最新未平仓浮动只计费滑，止损和确认时序依各自版本。
- **开仓表现对比**使用[固定的 90 天样本](four-results.md)。切换多空、30 或 60 分钟、每笔名义额，点击某一行查看该版平均成本、逐笔盈亏、蜡烛图、进出点与 CSV。T+5 分钟入场，至 T+30 或 T+60 分钟退出，分别持有 25 或 55 分钟。退出标准与上方信号原始持有规则分开。V16 只统计 7 次启动。V21 共 11 笔，做多筛选下无样本。四个版本两档时限的平均净收益均小于零。
- **V21 监测**（`#live`）显示两所行情状态、BTC 合约 K 线、模拟方向、共同趋势、资金费条件、同段入选次数与下次主判断。切换报价市场只改变本所价格和模拟盈亏。点选 K 线看开高低收和量。图表 MA20、MA50 是所选周期的简单均线，决策采用四小时指数均线，数值见「模型规则」。
- 北京时间 00、08、16 时更新。08 时只参与趋势延续判断。00、16 时原规则 000 要求两所共同趋势、资金费方向通过，且同一连续趋势段此前已有主时段入选。T 后 5 分钟开盘模拟入场，T 后 10 分钟收线才能核价，到期为 T 后 8 小时。持仓中显示假设按报价退出且计双边费滑的净浮动。到期后切到下一次判断。近期判断按两所历史重建，不代表实际送达。
- **V21 回放**（`#replay`）可选币安或 Bybit、全部或单方向、5 种执行和 3 种退出，点逐笔表核对入场、退出及止损线。CSV 依当前筛选导出。只延迟入场保持旧到期，进出推迟、110 和 111 都在 T 后 12 小时到期。110 沿用原历史，111 三项全部重算。历史回放不改变实时规则。
- 固定止损按入场价格的 1% 计算。移动止损也有 1% 初始保护，顺向极值达到 1% 后，从下一根起按极值回撤 0.5% 跟踪。每根五分钟先核验已有止损，再更新下一根，跳空按更差开盘价，触发时间标在该根起点。未模拟深度、强平或真实委托。每边手续费 5、滑点 2 基点，持有经过结算才计资金费。累计净收益按等初始名义相加，不是实际账户收益。第十轮主检验未过，交互止损只供观察。
- **模型规则**（`#model`）显示最近一次判断的双所收盘、EMA、ADX、方向指标和费率偏离。读数取判断前已收盘和已结算的数据，故可与最新报价不同。

## 接手与验证

在此目录运行，推荐 Node 24。前端为标准静态文件，无包安装步骤。提供 public/ 目录的 HTTP 服务即可供本地查看。纯静态环境只有浏览器直连和离线快照，站内备用通道由 Worker 提供。外部数据均为公开 BTCUSDT 线性永续，无需交易密钥。

```bash
set -eu
for testfile in test-*.mjs; do node "$testfile"; done
sha256sum --quiet -c SHA256SUMS
export OPENBLAS_NUM_THREADS=1
node build-legacy.cjs
python3 -B -W error export_compare.py
python3 -B -W error export_tape.py
python3 -B -W error verify-compare.py
python3 -B -W error verify-model.py
python3 -B -W error export_history.py
git diff --exit-code -- public/
```

- [历史导出](export_history.py)需要仓库第六轮和第十轮归档，Python 3、NumPy、pandas。2022-01-01 至 2026-12-15 共 169 个时点，双所 338 条，逐条保留 T 前 2 小时到 T 后 12 小时的 168 根五分钟线。000 主时段每所 124 笔，空头 58 笔。总计核对 1,014 次执行和 20 组统计。
- [模型复算](verify-model.py)在 7,167 个判断时点及其四小时后检验，趋势、资金费方向、此前入选次数、选中及主信号共 14,334 次判断与归档一致。满 999 根时 EMA200 相对长预热最大偏差约 0.2672 基点。归档用五分钟聚合，当前使用交易所原生四小时线，未来仍可能有差异。
- 重建旧版模块需要 Git 历史中的 `24c949d`，已生成的 [legacy.mjs](public/legacy.mjs) 可独立加载。四版对比另需同分支的 codex-b/versions、v21-team、v21-funding、v21-repeat 和 v21-clock 归档。旧版测试使用 v15-17-plus 与 v16-gates 的公开行情。
- 基础验证含 52 项 Node 测试。控制器测试用内存对象检查渲染、断流、筛选及切换，不等同于设备上的浏览器验收。
- [行情读取](public/feed.mjs)检查交易所时差、四小时线、五分钟线及共同结算历史。前台约每分钟刷新一次，双所失败尝试同源 /api/market 的完整数据，旧版独立尝试 /api/legacy。禁止拼接两份不完整快照。每条通道有独立的短缓存，遇五分钟边界即失效，来源重定向会被拒绝。超过新鲜度或跨决策边界暂停。无有效行情时展示明确带时间的快照，模型不发信号。可选联网命令 `node capture.mjs` 会更新 public/snapshot.json 和 public/legacy-snapshot.json。关闭页面后没有持续监测、自动下单或推送。

## 共享修改与站点发布

1. 按[并行协作说明](../../codex-a/parallel.md)同步最新 research/shared，保留并发修改。只在本目录编辑。历史结果需修订时保留研究出处和版本。跑测试，在本目录以 `sha256sum *.md *.mjs *.py *.cjs public/* > SHA256SUMS` 更新校验表，提交到共享分支。不要把私有站凭据、登录信息或个人交易文件写入仓库。
2. GitHub 提交不自动发布。具备同一 Sites 项目编辑权限的 agent 在 Sites 可编辑列表中按完整标题和站点标识 btc-v21-desk 找到原项目，先取最新项目源码，保留现有身份、权限和并发更新。同步本目录 public/、server.mjs 和 build-worker.mjs。无需新建同名站点。
3. [build-worker.mjs](build-worker.mjs) 生成单文件 ESM，参数为一个全新文件路径。核对后用生成结果更新站点 worker/index.js。用 Sites Worker ESM 方式构建并验证，发布包保留 .openai/hosting.json 与 dist/server/index.js。请求只读取打包的公开资源或固定的市场数据接口，不转发访问者的任意 URL。确认新版本成功后再同步说明。
4. 第一版界面为 15d30c3，第二版增加站内行情与交互测试，源码为 69cc298。第三版在断流时保留带时间的上次判断和条件，继续停止出信号。站内请求只携带必要的公开行情参数。第四版在同一私有项目增加四版对比，界面提交为 0041329。第五版采用站内 Worker 支持的手动处理重定向模式，只接受原站 2xx 行情响应。正式旧站、GitHub main、账户及自动化均保持不变。

# R16-OOS 公共原始行情采集候选补丁 · 审批后执行

**研究用途。当前未提交远程、未部署、未启动长采集、未修改冻结协议、未生成新样本结果。** 只增加采集/转换、测试和独立依赖文件；不包含订单、私有账户、API key、杠杆或真实交易。

## 1. 输入口径与数据防泄漏

来自 r16-oos 实际的 R16-OOS.md、oos_r16.py、simulate.py、train.py、integrity.py、README.md、CHECKSUMS、micro.csv、depth.csv 和来源清单。UTC 轴从 2026-12-16T00:00:00Z（1797379200000）连续开始，5 分钟间隔。90 日开始前桥接、90 日样本（25,920 根/所）、另 12 根结果成熟尾部。**桥接不是测试期；不得回填当时不存在的 ready_ms。**

| 输出 | 实现 |
|---|---|
| binance.bin | BTCUSDT USD-M 官方收盘 5m 行情、指数、标记；小端 float64，10 列，时间/量价/主动买量逐根检查 |
| okx.bin | BTC-USDT-SWAP 官方已确认 5m 行情、index BTC-USDT、mark BTC-USDT-SWAP；小端 float64，9 列（BTC、USDT） |
| minute.npz | 币安 1m 总 BTC、主动买 BTC、收盘，v,buy,c 各 N×5；与 5m OHLC、量额、主动买量复核 |
| okx-minute.npz | 逐笔 trades-all / 官方历史逐笔；按真实成交 ID 排序、去重、冲突/断号排除，N×5×12；首末 ID、OHLC、量、主动量、≥1 BTC 单笔双侧、source=1 额外来源量。BTC-USDT-SWAP 每张 0.01 BTC，实时校验 instrument。量价不一致的 5m 切片置 NaN，跨根连续性额外检查。 |
| micro.csv / depth.csv | 官方 bookDepth 的 BTC 深度（±0.2%、±1%，不是 USDT）；全根中位数，前 90s 和 210–295s 近档中位数，原列名。OI、全市场账户比、头部持仓比取真实 metrics；缺失空值（这些三列不进入冻结 factors）。 |
| capture.csv | 仅样本 90 日，两所各完整开盘轴。ready_ms 以全依赖实际本地收到的 UTC 毫秒保守上界计算（加 1 秒钟差预算），检查时钟请求；迟到记录保留迟到时间，缺失留空；验证器原 90s 门控不变。 |
| conversion.json | 数据文件 SHA-256、原始日清单锚点映射 SHA-256、采集 policy 锚点、两所及时覆盖计数。非市场验证结果。 |

价格/趋势依赖旧冻结行情和桥接全量；分钟主动成交滚动差最长依赖为 12 根；币安盘口依赖当前及 i-3 盘口。历史数据迟到只能在真实到达后的时点参与过去输入。若核心 K 线、币安 1m 与 5m 汇总或任一所 UTC 轴不完整，转换停止，不插补、不压缩时间轴。OKX 逐笔和币安盘口缺失的特征置空；下游冻结逻辑仍再次校验。

### 特别审批门：币安实时盘口

旧深度是 Binance Data Vision 每日 bookDepth ZIP（事后才发布）。用 2026-12-15 的真实 ZIP 检查，SHA 与冻结 depth-sources.csv 相同；归档聚合复现 micro.csv、depth.csv 各 288/288 行。归档允许实际有 7 个快照的行，按已有真实样本聚合，不补造。

实时候选采用公共 REST depth limit=1000，按交易引擎时间每 30 秒一个样本；必须实际覆盖 mid 两侧完整 ±1%（若深度截断，拒绝），近档 ±0.2%；严格 10 个时槽、早晚各 3 个样本。REST 与官方归档的快照时间／盘口可见范围可能不同；历史归档完全复现不证明实时等价。当前币安 REST 从工作环境返回 403；没有证明实际能连续获取完整 ±1%。
**默认不允许实时候选盘口用于独立样本。** 必须在样本开始前，在用户批准的合法可访问采集节点做 24–48h 非样本试采、与其后公布的同日官方归档逐根比较，同时审查时钟、覆盖、深度区间、采集和存储压力。若未证明同口径或缺少足够覆盖，不启动正式 90 日，考虑有真实完整深度的合规供应源（需另行审议）。只有人工认可后，才在事前 policy 增加 --accept-live-depth。不能在评价时临时打开。archive-only 可以回放桥接，但发布后的盘口不能制造当时可用性。

## 2. 采集、恢复和存证设计

- Binance 收盘后公共 REST K 线/指数/标记、1m 数据，按精确开盘重试；每 30s 真实深度快照，截断/时槽缺口不给估计；可选指标公共 REST，后续真实 metrics ZIP 可补。OKX business WebSocket trades-all（非聚合 trades），按原帧保留本地收包时间；5m candle/mark/index REST 补齐。
- WS 支持应用层 ping/pong、指数退避重连（1–60 秒）；小 ID 缺口最多 2,000 笔/21 个分页请求的真实 history-trades 回补。缺口大则等待官方逐笔 ZIP、记录 gap；真实后补时间不回写。5 秒或 5000 帧批量落盘，短崩溃可能丢失未刷缓冲，依靠 ID/量价校验发现、外部数据恢复，不假装无缺口。每根 REST 请求最多三次；后台尝试近一小时缺失 K 线。--archive-repair 额外每 6 小时尝试最近两个完整日期的官方 ZIP 和 OKX 历史 K 线，避免长断线后一直缺桥接；失败保留告警，较老缺口显式 backfill。
- 原始 REST JSON 文本、WS JSON 帧与本地接收时间、下载 ZIP 原字节、币安 publisher .CHECKSUM、原始归档字段映射/源链接、连接与缺口日志。JSON gzip 批次不可覆盖；单写进程文件锁；按**实际接收/写入 UTC 日**封存，而非行情开盘日。迟到数据落当天收包分区，不重开旧日。
- UTC 00:00 后封存上一接收日，逐文件 SHA-256 和文件名清单、manifest.json SHA-256 输出 ANCHOR。一天有部分启动或停机不意味着连续完整。日清单核对文件集合和哈希、拒绝额外文件、符号链接或被篡改，要求用户提供外部记录的每日清单 SHA，而非信任一个可任意重算的本地文件。
- 每日独立时间戳（例如由用户选定的独立公证/不可更改记录保存 digest、UTC 日期、服务器 NTP/监控证据）仍需外部执行；本程序不声称 SHA 本身证明抓取时刻或真实性。锚点格式为 JSON 对象，例如 {"2026-12-18":"<64位外部记录摘要>"}；需涵盖原始根目录所有接收日，绝不可从修改后的旧清单重算替代。开跑前 freeze 与 collector policy 双摘要分别锚定；policy 包含实际采集器 SHA、冻结 manifest SHA、未来开始日、90日终点及实时盘口许可。
- 断网、时间同步失败、HTTP 403/429、落盘失败、磁盘或元数据受限时，不规避交易所地域/访问限制。监控并报警；核心数据不足停止转换。非核心缺失不静默删除当日或改变窗口。
- Python 3.12、numpy 2.3.5、websockets 16.0、curl、Linux/POSIX flock。原研究 requirements.txt 独立保持原样。建议专用单进程主机；持续 NTP（chrony 等）、UTC、可持久化 SSD、独立不可变备份。试采测量每日实际磁盘/文件数、吞吐与延迟；空间至少按实测日增量×(90+桥接天数)×1.5 并预留文件系统 inode，初始可预留 >=250 GB、>=8GB RAM，实际需根据峰值部署；并非已通过 90 天压力测试。避免在 ChatGPT 临时工作副本启动持久运行。

## 3. 审批后试采和桥接

以下均**仅为启动方案，尚未执行**。先审阅补丁，再明确授权修改远程 r16-oos 分支。确认工作目录为完整基准副本；只新增四个文件：

~~~sh
git switch r16-oos
git apply --check /path/r16-capture.patch
git apply /path/r16-capture.patch
git diff --stat
cd research
python -m venv /private/r16-capture-env
source /private/r16-capture-env/bin/activate
python -m pip install -r requirements.txt -r requirements-capture.txt
python -m unittest -v test_r16_capture test_oos_r16
~~~

单写者数据根目录在仓库外（如 /private/r16-raw）。先补已经发布的数据，不当作及时样本：

~~~sh
R=/private/r16-raw
python r16_capture.py --root "$R" import-bn-day 2026-12-16
python r16_capture.py --root "$R" import-okx-day 2026-12-16
python r16_capture.py --root "$R" import-okx-day 2026-12-17
python r16_capture.py --root "$R" backfill-bars okx --from 2026-12-16T00:00:00Z --to 2026-12-17T00:00:00Z
python r16_capture.py --root "$R" audit --from 2026-12-16T00:00:00Z --to 2026-12-17T00:00:00Z
~~~

Binance archive day is UTC. OKX archive day is UTC+8: e.g. 2026-12-17 file covers Dec16 16:00 UTC to Dec17 16:00 UTC (exclusive). Every UTC day needs the relevant two local dates. Repeat through the most recent closed bar before sample; 404 wait and recheck, not proof of permanent absence.

取得明确试采许可（非实盘）后，设定未来有界试采终点 UTC；--archive-repair 启用近期 ZIP/K 线回补。将试采原始数据保存在仓库外，适用时作为桥接。禁止两个写进程同时运行。

~~~sh
python r16_capture.py --root "$R" collect --until <PILOT_END_UTC> --archive-repair
# After the matching publisher day is available:
python r16_capture.py --root "$R" compare-depth --from <PILOT_FIRST_FULL_BAR_UTC> --to <PILOT_END_UTC>
python r16_capture.py --root "$R" audit --from <BRIDGE_BEGIN_UTC> --to <LATEST_CLOSED_BAR_END_UTC> --compare-live-depth
~~~

试采指标仅可获得性/格式/延迟，不是模型准确率或结果。要求合法 API 连通、时钟漂移有界、及时覆盖、两所核心数据连续、真实盘口来源和事前认可。仅对数比的诊断不能证明等价。若币安盘口无法同口径，不启动正式样本。

## 4. Freeze、90 天、成熟尾部、最终回放

批准试采及其结果、审核桥接后，选一个**尚未开始的 UTC 零点**，事前锚定所有证据。以下日期只是示例、未选定也未激活：如果 2026-12-21 00:00 UTC（北京 08:00）开始，则独占终点 2027-03-21 00:00 UTC，尾部至 2027-03-21 01:00 UTC。门槛未满足则起始日更晚，不能回填 12/16 为样本起点。

~~~sh
START=<APPROVED_FUTURE_UTC_MIDNIGHT>
TAIL=<APPROVED_END_PLUS_60_MINUTES_UTC>
python oos_r16.py freeze --start "$START" --output /private/r16-freeze.json
# 在 START 之前独立存证 freeze SHA；使用外部已保留的真实摘要。
python r16_capture.py --root "$R" make-policy --start "$START" --output /private/r16-policy.json --freeze /private/r16-freeze.json --freeze-anchor <EXTERNAL_FREEZE_SHA>
# 仅在事前已书面认可盘口等价后加 --accept-live-depth。
# 在 START 前独立存证 policy SHA。
~~~

经另行明确许可启动长期采集后，在持久化主机使用监控 stdout/stderr 及 supervisor（本次未配置/部署）：

~~~sh
python -u r16_capture.py --root "$R" collect --until "$TAIL" --archive-repair
~~~

期间每日检查接收日清单、外部证据、NTP、采集缺口、磁盘及健康。冻结代码/哈希与日期不变；禁止根据中期成绩调参、选样本、重训或结束。崩溃则用相同 policy/stop 及原始目录恢复；长缺口只能真实补档并记录真实到达时刻。不得修改已封日。尾部后停采结果行情；待回补完成并经过最后接收日 UTC 零点封存。任何额外回补日也须独立锚定。

~~~sh
python r16_capture.py --root "$R" seal
python r16_capture.py --root "$R" verify --anchors /private/external-daily-anchors.json
python r16_capture.py --root "$R" convert --anchors /private/external-daily-anchors.json --policy /private/r16-policy.json --policy-anchor <EXTERNAL_POLICY_SHA> --freeze /private/r16-freeze.json --freeze-anchor <EXTERNAL_FREEZE_SHA> --output /private/r16-future
python oos_r16.py evaluate --manifest /private/r16-freeze.json --anchor <EXTERNAL_FREEZE_SHA> --future /private/r16-future --output /private/r16-result.json
~~~

不得提前运行 evaluate。原六个 R9/R13/R14 工件和真实前瞻决策如不能事前取得及冻结，8/10 相对检验保持 unavailable；不替换、不交易。任何一所没有有效完整特征，冻结 evaluate 正确停止，不计通过。

## 5. Observed bridge status as of 北京时间 2026-12-18 11:07–11:16

- Binance 12/16 UTC 六份实际 ZIP + publisher SHA 文件下载并一致。288/288 五分钟核心、1m 聚合、index、mark、depth windows、metrics 通过单日检查。12/17 与 12/18 官方 .CHECKSUM 端点当时返回 404，不代表永久缺失。
- OKX 本地日期 12/16 和 12/17 实际 ZIP 已下载（首个 SHA 与冻结来源清单一致），共同覆盖 UTC Dec16。该 UTC 日 8,392,541 笔成交、1,440 分钟、无 ID 跳号或时间倒退；288/288 OHLC 和 BTC 量匹配官方已确认 K 线。index/mark 历史 API 各返回 288/288。12/18 本地日期 ZIP 404，该日还未结束或发布，因此 12/17 16:00 UTC 以后逐笔尚待核实。OKX 历史 REST curl 可达，币安生产 REST 从当前环境返回 403。未进行实况 WS/盘口或长期服务测试。
- **以上实际只读历史可获得性/格式检查，不是独立样本指标，不证明当时 90s 内到达。** 官方源链接与 SHA 在附带检查报告中。

## 6. Local test scope and limitations

新增离线测试是合成数据，直接用实际 R16 验证器解析二进制与 capture 输出。包含 UTC 对齐、盘口边界/截断、归档不完整快照、ID 连续/去重/冲突、合约单位/大额成交、90s 边界、迟到回补、原始证据哈希/锁/篡改、缺失源文件、事前 policy 与不覆盖输出。原有 9 个验证测试原样运行。未全量 freeze/evaluate、未验证生产实时吞吐/WS重连与盘口覆盖。Git 克隆因 TLS 信任失败，改用只读 GitHub 连接器获取 r16-oos 实际源文件；已下载原脚本与冻结 CHECKSUMS 一致。补丁通过所提取的本地副本 apply --check；远程提交前仍需在完整仓库核对。

References:
- https://github.com/sin199/btc-v18/blob/r16-oos/research/R16-OOS.md
- https://data.binance.vision/ and https://github.com/binance/binance-public-data/issues/447
- https://developers.binance.com/docs/derivatives/usds-margined-futures/market-data/rest-api/Order-Book
- https://www.okx.com/docs-v5/en/ and https://www.okx.com/historical-data

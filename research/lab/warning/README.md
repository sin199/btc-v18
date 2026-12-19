# EW-01 · 独立无方向预警评价插件（离线审查候选）

## 范围与证据

基于 BTC Lab `b7764ffa2227a7f0be036d6259b8e1a459a870f4`，只新增
`research/lab/warning/`。该插件既不调用模型、实时接口、通知、账户或交易，也不修改
`evaluate.py`、`runner.py`、`registry.py` 的冻结 policy、原榜、AGENTS.md、RR/OOS
或其他实验。**不是 OC-01 的重评分，不是 PD-07 的新主检验，不接收观察期/封存数据。**
所有 Agent 原有自主研发权限保持不变。

- [MAP-01（PR #7）](https://github.com/sin199/btc-v18/pull/7)：
  V19 Clean 固定时点原同向命中币安 58/256、OKX 55/259；任意改方向的最大匹配上界
  67、63。时机本身是瓶颈。
- [PD-07 及追加分钟复核](https://github.com/sin199/btc-v18/blob/76151d139388cfd7f3c0d47d79519de3404eb8ab/research/shared/pd07-touch/README.md)：
  固定 1,021 条提醒，收盘口径 276、影线末端 118、整根保守 58、分钟复核 100 条明确提前。
  29 条仍未决，不能按猜测顺序加分；100 条中 PD-07 与一小时顺势各对 56。
- [OC-01 冻结方案](https://github.com/sin199/btc-v18/blob/5a7252684ba687d4388e45853c11c04f9238966b/research/oc01/plan.md)：
  相同提醒上限、冷却；先配时机，再揭方向。其 1% 事件口径和保留原结果均不改变。
- [Lab v1 评价器](https://github.com/sin199/btc-v18/blob/b7764ffa2227a7f0be036d6259b8e1a459a870f4/research/lab/evaluate.py)：
  同向匹配依赖 `side`，本插件不再用模型的方向决定触发和配对。

## 一、新评价口径（版本 warning-v1）

**两个分母不能相加、替代或横向混排。**

1. **全市场事件榜（主时机指标）**：沿用 Lab/OC-01 的五分钟收盘 1 小时同向 1% 事件，
   前 12 个收盘不得有同向 1% shock。事件终点从区间第 13 根至末根，需本根及前
   24 根完整，预热可取区间开始前 12 根；缺口端点单列。由事件终点 e 前 12 根
   的收盘为锚。候选警报 t 属于 e−12 至 e−2，按事件标签方向到终点相对 t 收盘余幅
   ≥75 bp、相对 t+2 根开盘余幅 ≥50 bp，保留原 Lab/OC-01 余幅和时窗约束。
   **新增限制**：以事件锚第一次任意侧 ±25 bp 影线触价和第一次 ±50 bp 收盘扩张，
   要求两侧均与事件方向一致，且触价下界减接收时间 ≥600 秒。
   这比 OC-01 原同向收盘启动口径更保守；不能声称复现 OC-01 的命中数。
   全 1% 事件仍计分母，即使没有可确认的合格时点。
2. **提醒窗口诊断（PD-07 对应口径）**：每一个占用预算的提醒 t 都以自身收盘为锚，
   看接下来 12 根的第一次 ±25 bp 触价、第一次收盘 ±50 bp 扩张；不要求存在
   全市场 1% 事件，不作这个窗口的事件召回率。记录早、过快、反向扩张、未扩张、
   未触及、跨界、双触、缺数据及不可接收/过期。报告每类计数和明确提前率（明确提前 /
   占用额度数）；五分钟和细化结果分列。两个窗口的锚通常不同，不能互换。

### 时间与不确定性

所有时间为 UTC **毫秒**；`t` 为五分钟开盘索引，判断收盘 T=t+300000。
第一次触价的时间区间是相应完整五分钟线的 [开盘, 收盘]，而非扩张完成时刻。
若提供同场所、同根五个连续的一分钟记录，且重聚合 OHLC 与五分钟完整一致，收窄到
首触分钟区间。没有分钟数据、分钟组缺失或 OHLC 不符则保留原区间和原因；重复键、
非法 OHLC、显式未收盘或提供了非正分钟量的记录拒绝。PD-07 的分钟资料只有 OHLC，
因此不要求分钟量字段；不推定同分钟内顺序或真实成交。五分钟完整行情需正量；
Lab 快照本身拒绝无量非法行，缺失应由上游保留为缺格，禁止填价。

- 下界−接收 ≥600000：明确提前；上界−接收 <600000：过快；其他：跨界。
  只适用于方向已知且同向扩张的路径。双触仍未知，不以猜测加分。
- 模拟接收 `receipt_mode=simulated`：T+`delay_ms`（主展示 15000，另可独立
  运行 0、89000、90000）；`receipt_mode=recorded` 则读取每格历史
  `received_ms`，配置 delay_ms=0。收到时间不得早于收盘、数据可用时间、判断
  知识截止 `asof_ms` 或已提供的 `recorded_ms`。否则不可接收。
  T+90000（含）默认过期；不会假装旧 Lab T+60 秒回放可以 T+15 秒送达。
  自报历史时间及模拟不构成真实送达/预测封存凭证。
- 不完整的五分钟路径为缺数据，不猜极值。完整路径中首次两侧双触仍可用一分钟
  细化；同一分钟双触继续未决。首次扩张时间另存。上下界为离散行情的保守边界，
  不代表真实微秒时序，也不假定中间可持仓。

### 无方向匹配、预算、方向诊断

- 先按事件终点、再按提醒时间，取最早未使用的明确合规提醒，一对一，与 OC-01
  的顺序一致。输入方向绝不进入匹配函数，`alert=true,directions={}` 也能匹配；
  `alert=false` 即使方向非零也不发。确定匹配数是该确定性贪心规则的实际分数。
  另给明确边最大二分图匹配 `confirmed_maximum`（MAP-01 上界思路）及
  加入有可能合规的跨界/双触边的 `possible_ceiling`。二者为条件上界，不是
  命中、更不是未知数据全市场的统计置信上限。
- 提醒预算按每场所 UTC 开盘日四小时块最多 1 条、发信后紧接 6 根静默，跨块/
  跨日仍冷却。可在独立 spec 中事前指定不同块大小/上限/冷却，板块必须整除 UTC 日。
  不强制发信、不过后补齐或按照标签筛掉提醒；过期或不可接收的已接受**请求**
  也消耗额度，避免删掉失败改善分母。原始请求、预算接受、冷却/预算抑制、
  及时可接收条数、每块和每日实际用量分别记账。默认为相同上限而非强制相同数量。
  `alerts` 指占预算的模拟请求，不是实际消息数量。
- `hits`、`missed=events-hits`、`unmatched=alerts-hits`、precision、recall、
  F1、上下行事件/匹配数、提前区间中位数和逐条台账。未匹配分类区分占用冲突、
  可能合规路径、不可接收、过期、市场事件端点未知、无合规事件；
  `unmatched_rate` 不等价于全部已确认误报。缺数据不补为负例；全事件分母的已知漏报
  仍保留，并报未知终点数、实际可确认机会及可行但未配对的事件（静默、限额或竞争等）。
- 方向单独评价三个条件集合：固定时间匹配后的事件方向、明确提前的自身窗口方向、
  全部可定价预算内提醒的 T+5 分钟开盘至 T+60 分钟收盘方向。多个独立方向头如
  L/M 共用同一提醒清单，不重配。清楚报告分母、猜对、猜错、观望、未知、多空次数、
  分侧；观望和到期平价不算正确。没有预测方向的时钟不被强制猜测。无资金费、PnL、
  交易建议或前瞻推断。所有比例无分母保留 null。

## 二、离线使用

只使用已完结历史归档/合成 fixture，不打开 observed 或 prospective 快照或封存回执。
先按原 Lab `data.py` 建立并校验不可变快照。用已冻结的历史候选判断文件与新 spec
交给插件；该插件不生产/执行候选模型，也不证明原候选过程没有使用未来信息。
历史回放应完整输出每场所每一格，包括静默。区间 UTC 五分钟开盘左闭右开，
最后 12 根只用于到期结算。允许缺测但标记覆盖不足，不删静默分母。

示意 spec（替换 dataset_id、时段及名称；示例不是已登记实验）：

```json
{
  "experiment_id": "ew-clock-a",
  "participant": "agent-a",
  "model_id": "volume-clock",
  "mode": "historical",
  "dataset_id": "REPLACE_WITH_LAB_MANIFEST_DATASET_ID",
  "start": 1795132800000,
  "end": 1795219200000,
  "venues": ["bn", "okx"],
  "heads": ["L", "M"],
  "policy": {
    "block_ms": 14400000,
    "per_block": 1,
    "cooldown_bars": 6,
    "receipt_mode": "simulated",
    "delay_ms": 15000,
    "min_lead_ms": 600000,
    "expiry_ms": 90000
  }
}
```

未限额输入 decision JSONL 每行：

```json
{"venue":"bn","t":1795132800000,"status":"ready","asof_ms":1795133100000,"alert":true,"directions":{"L":1,"M":0}}
```

原始时钟不提前执行预算筛选，插件统一限额。缺测格 status=missing、alert=false、
方向全 0；`heads: []` 对应 `directions: {}`。可选 `recorded_ms`（不得小于 asof）
以及 recorded 模式的 `received_ms`。必须同一 venue+t 唯一，方向值只能 -1/0/1
（整数，非布尔），`alert` 必须布尔；原生提醒不得出现在末 12 根。分钟 JSONL 每行
包含 `venue,bar_ms,t,o,h,l,c`（可选正数 v、confirmed=true），bar_ms 是五分钟开盘，
t 是一分钟开盘。

```sh
cd research/lab
python -B warning/cli.py evaluate spec.json dataset/ calls.jsonl warning-result.json
python -B warning/cli.py evaluate spec.json dataset/ calls.jsonl warning-refined.json --minutes minutes.jsonl
python -B warning/cli.py board warning-board.json warning-result.json warning-refined.json
```

结果文件用排他创建，不覆盖，包含 spec/calls/minutes 的 SHA-256、数据集 ID、实现代码
SHA-256、结果 ID，以及场所分拆、全格状态、事件和警报台账。不同延迟/分钟输入的
结果属于不同组。若要导入既有 Lab 历史 registration/decisions，可用
`--legacy-registration <registration_dir>`，spec 同原 registration 范围、身份、数据、
场所、冷却，heads=["legacy"]。旧 side 非零映射成 alert，同时明确标记
`legacy-side-coupled`；这只是旧耦合时钟的评价，不能从 side=0 恢复真实无方向警报。
旧 runner 已做过冷却，不能恢复被抑制的原始请求。插件追加公共预算；
旧决策的结算尾段提醒计 `ignored_legacy_tail_alerts`，不回写原始结果。
旧 T+60s asof 应选择实际可接收的延迟进行历史比较，不宜假设 T+15s。

## 三、独立排行榜兼容

独立 `btc-lab/warning-v1` 与 `btc-lab/warning-board-v1` schema，不把输出投放
旧 Lab v1 `leaderboard.py` / `board_html.py`。表格采用同样的 experiment、
participant、model、result_id、venues、status、rank 导航字段，指标换成
`timing_f1_macro`、`window_early_rate_macro` 和并列方向诊断；每场所宏平均
不把相关交易所当独立样本。旧榜原封不动。

同组必须具有相同数据集、起止、场所集合、分钟来源哈希、实现版本、接受延迟策略与
预算。真实接收模式允许历史回执各不相同，反映端到端链路差异，不等同固定延迟试验。
默认同上限分组，并额外生成 `equal_burden_group`（相同组内各场所实际占用额度总数
相等）作为严格同数量对照；不是逐日逐块实际数量相等，可查 blocks/days。绝不事后截取
另一个时钟的样本强行相等。历史或 fixture 都只描述性排序、rank=null；缺格、未知事件
端点、无可接收判断或笼统数据缺失标 `INSUFFICIENT_DATA`；不发布前瞻名次、阈值
通过结论或置信区间。此版没有引入 OC-01 冻结的统计检验或 OOS 合格门槛，避免事后修改。

## 四、测试与复现

```sh
cd research/lab
python -B -m unittest warning.test_warning test_lab test_extensions -v
# 二次实际行情复核。PD_DIR 是 PD-07 固定版本以下文件的只读本地副本：
# results/ledger.csv -> ledger.csv, refined/review.csv -> review.csv,
# refined/details.csv -> details.csv, inputs/minutes.csv -> minutes.csv
python -B warning/audit_pd07.py /path/to/PD_DIR ..
```

审计核对固定源 SHA-256；不联网、不生成交易记录。全 1,021 行台账计数核对，
其中原始 2026 年 515 行（62 个分钟补查）重新用已核验的两所五分钟原档逐条重扫；
2025 年 506 条仅台账核验（更早完整五分钟档未取得，不宣称逐行情重算）。
同时用 MAP-01 固定的 90 开盘日验证全市事件键与旧 evaluate.events 完全一致。
单元测试覆盖边界时间、同分钟双触、分钟重聚合、缺口、零量、方向不影响时机、
观望、全市场静默漏报、预算跨日、收信延迟、结果不可覆盖、旧 policy/registration
兼容、独立板块及 512 个小二分图穷举最大匹配对照。

# BTC Lab — 开放式信号研发平台 v0.1（审查候选）
> 当前为可运行的本地/共享工作目录研究平台，不是已上线的多租户服务。不发通知、不下单、不接入账户。任何参与者可自由修改、重构或替换信号系统，实验的冻结不限制其他实验。

## 来源与目录
- 仓库基准 `sin199/btc-v18` PR #1 HEAD `3e197c0f81b9ff7f3f10fe9e593a44ffa26b8e3f`，原模型 `df7f62b`，四版研究 `aab9cf1`，历史实现 `24c949d`。仅添加 `research/lab/`，不修改原文件、部署、模型权重。
- `data.py`、`collect.py`、`backfill_public.py`、`enrich.py`：共享数据规范、公开采集、接续、版本化附加特征。
- `registry.py`、`runner.py`：实验登记、冻结源文件及运行口径、JSONL模型协议、历史回放、实时模拟记录、独立到期封存。
- `evaluate.py`、`verify.py`：统一事件、方向、准确率、延迟及费用、资金费、覆盖率、多空、逐条数据和独立原版计分器核验。
- `baseline.py`、`models/`：原历史 R15(V18)/Neutral/Price 决策重放适配、冻结前瞻量价模型及任意自研模型的示例。
- `leaderboard.py`、`board_html.py`：同组可比结果、配对区间、静态排行榜；`catalog` 包括失败实验和完整登记。
- `historical_demo.py`、`test_lab.py`、`TEST_RESULTS.md`：真实历史归档回归、合成测试及已运行结果。

## 快速复算（从仓库根目录）
依赖采用原仓 `research/requirements.txt`，Python 3.12、Node 24+。工作目录建议放在仓库外，不把大量行情或个人信息提交到 Git。
```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r research/requirements.txt
python research/lab/test_lab.py
python research/lab/lab.py archive research /tmp/lab-archive
python research/lab/historical_demo.py /tmp/lab-archive /tmp/lab-historical
python research/lab/verify.py /tmp/lab-archive /tmp/lab-historical/experiments/archive-R15/result.json
python research/lab/verify.py /tmp/lab-archive /tmp/lab-historical/experiments/archive-Neutral/result.json
python research/lab/board_html.py /tmp/lab-historical/leaderboard.html /tmp/lab-historical/experiments/*/result.json
```
历史数据及原决策已经反复研究，输出标为 HISTORICAL_ONLY。示例 Momentum 不经选择，保留失败结果，不代表下一代候选。原历史 Neutral 与部署期新冻结 Neutral 是不同折的模型，不混称。原报告 V18 完整版和量价版必须区分；前瞻适配器目前只支持原部署 Price，以及由相同银行等权得到的 Neutral-price 对照（同历史完整有效校准样本门槛）。币安完整深度及 OKX 连续逐笔完整输入需另接经过核验的数据适配器，不能用近似盘口替代原模型。OOS-01 可作为独立风险校准研究，未并入本模块或自动登记。

## 多人协作目录（本地共享工作区）
```text
lab-work/
  datasets/<immutable-version>/manifest.json, bars.jsonl, funding.jsonl
  experiments/<unique-id>/
    registration.json
    model/                # 复制冻结的全部模型文件和训练产物
    sealed/<venue>-<t>.json
    failures/*.json
    decisions.jsonl
    result.json
  catalog.json
  board.json
  leaderboard.html
```
参与者使用自己的实验编号和模型目录，可自由编辑源代码、训练算法、数据源、风控甚至评价插件。共同基准评分只比较统一输出；另定义评价目标时应新建 benchmark 版本/评价组，不能修改旧结果。目录由共享文件系统或 CI 归档交换；本版本无账户认证、并发服务、远程调度、自动合并或正式数据库。每个文件排他创建不覆盖；团队须保存原始包、登记与预测回执的外部可信时间戳和访问权限，不能把本地 SHA-256 当作签名或不可篡改证明。

## 数据和时间约定
每根五分钟 UTC **开盘**毫秒为 t，收盘 t+300000；接收时间 `available_ms` 保留实际值，预测仅看到截至 t 且 available 不晚于 asof 的特征，不填补缺失。字段 `venue,t,o,h,l,c,v,q,index,mark,buy,available_ms,kind,source_sha`；v=BTC，q=USDT；买量缺失为 null；kind=archive/observed/fixture。历史归档 availability 是回放假定，绝不能冒充实况。附加 features 是按名称存储 `{value,available_ms,source_sha}`；原始文件、采集时间、单位、计算方式需审查。相同时间戳的冲突数据拒绝，缺口计数保留。
```sh
# 以下命令需在真实可访问公开行情的机器运行，本次未运行公网采集。
python research/lab/lab.py capture /data/raw --venue bn
python research/lab/lab.py capture /data/raw --venue okx
python research/lab/lab.py normalize /data/raw /data/observed-v001
python research/lab/lab.py merge /data/merged-v001 /tmp/lab-archive /data/observed-v001
python research/lab/lab.py inspect /data/merged-v001
# 过去已发生的价格只能补作预热/事后价格标签；真实可见时间仍为抓取时间
# python research/lab/backfill_public.py /data/raw --venue bn --start 2026-12-16T00:00:00Z --end <已收盘的UTC时间>
# 附加特征 JSONL：每行 venue,t,name,value,available_ms,source_sha
# python research/lab/enrich.py /data/merged-v001 /data/features.jsonl /data/enriched-v001
```
采集是单次 REST 快照。数据留档和重复运行由团队控制，需验证接口、限频、时钟、吞吐、原始微观数据采集；没有部署自动任务。资金费目前采用原档08小时结算网格，若交易所改变周期需要新版本；缺标记价的跨结算条为 null，不能伪造0。

## 可插拔模型协议
把训练权重、输入规范、环境锁（例如 requirements.txt / package-lock）与入口全部放到独立包中。Python/Node 入口通过 stdin 接收每行 JSON，请在 stdout 每行输出一个 JSON 对象并 flush，无其他 stdout 文本；日志去 stderr。C++/R/其他架构可由 Python/Node 包装。模型可以使用自定义神经网、统计模型、规则、机器学习、多个市场特征等。每个请求包含两个交易所各自的过去 history（无尚未收盘价格），venue、t、close_ms、asof_ms、last_signal_t。
```json
{"side":1,"status":"ready","score":0.74}
```
side=-1空、0观望、1多，status=ready 或 missing；missing 必须 side=0。可选 score、event_probability、direction_probability、risk_probability 原样保留（未统一目标，不在 v0.1 计算概率校准；V17.1 需明确失效线、剩余期限及候选定义的独立评价器）。host cooldown 可设 0，让模型自行管理。满 lookback 是否足够、空窗和交易所间偏差由模型明确拒绝/处理。模型必须为确定性的逐步纯推理：所有状态来自请求、冻结文件或可重建过去，不能依赖进程跨请求的隐式状态；否则逐根重新启动与批量回放会不同。团队可以另写支持状态检查点的新版本。
安全边界：子进程不传继承的账户环境变量，不传未来标签，但**不是 OS 安全沙箱**，可执行用户代码可能自行读取文件/联网，故仅运行已审查可信模型。若需要对抗性盲测，应使用隔离无网络容器、只读包、独立数据管理员及签名时间戳。

## 实验登记与样本外
`example_spec.json` 是未登记模板，预定 2026-12-19 起至 2027-01-15 00:00 UTC，训练来源空缺故无法登记。审核后填写真实 training_last_label_ms、training_sources、唯一实验 ID，选择冻结模型包。若错过登记时间，另选未来窗口，绝不倒签。原部署参数到期（1月14日 UTC 开盘日结束）由原 engine 约束，不能延长；新模型可按自身审核后的有效期登记。
```sh
# 示例：制作部署基线包，不改原 JSON
python research/lab/lab.py deployment-model /data/models/v18-price
python research/lab/lab.py deployment-model /data/models/neutral-price --neutral
# 对量价适配器使用 node model.mjs，lookback 至少覆盖冻结 EMA 起点和289根历史；
# 建议10000根，cooldown=6，valid_until=1799971200000。
# Agent 自主完成独立研究质量审查后、开始日前执行（无需所有者批准）：
# python research/lab/lab.py register /data/lab approved-spec.json /data/models/custom --ack-reviewed-model
# 每根收盘后60秒内，用当时实际可见数据快照记录：
# python research/lab/lab.py record /data/lab/experiments/<id> /data/merged-v001
# cohort end 以后：
# python research/lab/lab.py seal /data/lab/experiments/<id> /data/decisions.jsonl
# python research/lab/lab.py evaluate /data/lab/experiments/<id> /data/final-v001 /data/decisions.jsonl /data/result.json
# python research/lab/verify.py /data/final-v001 /data/result.json
```
正式评价检查登记截止、训练标签声明、包及规则散列、实际封存时间、快照可用性及最终数据能否复现当时 context_sha。所有预测文件和数据版本都要保留以便审核。未声明训练来源、已到期、回填信号、fixture、改动模型文件、同时间重复记录均拒绝。历史回放不得冒充 prospective，原归档预测适配器不可登记为前瞻模型。

## 统一评分
沿用 V18 严格提前异动：60m ≥1%，前12根同向未达标，提醒提前10–60m、早于首同向0.25%、确认时余幅≥0.75%、等待5m后≥0.50%，最早符合的一对一匹配。评价时段前12根不计事件，末12根不计提醒（保留所有已成熟事件），与四版报告一致。方向正确率按提醒收盘至+60m，平价错。主成本为等待5m后下一开盘入场、固定第60m退出，单边费5bp/滑点2bp，资金费另计；0/5/10min×2/5/10bp×0/2/5bp 全27情景、多空、MAE/MFE、逐日及逐条记录。漏报分母保留价格标签可认定的全部事件；模型输入缺失不从分母删除。缺少未来价格的提醒单列截尾，质量不通过。不能累加重叠提醒为账户收益。
比较同数据、同UTC日、同交易所的结果；7日循环块配对10000次，固定种子181702，两所4项Bonferroni双侧98.75%，≥9900有效；区间仅供研究，多个挑战者另做预注册多重校正。排名以各所 F1 宏平均，净变化、覆盖、多空、原始结果均展示，不代表收益优势，不自动选胜者。只有 prospective 且每所≥25完整日、行情≥99.9%、覆盖≥98%、合格事件≥100、提醒≥150、无截尾方进入正式研究排名；未达样本为 INSUFFICIENT，历史为 HISTORICAL_ONLY（无正式名次）。还需独立核验及预注册显著性门槛，不能仅靠排名宣布模型获胜。两所高度相关，不能当独立双倍样本。
```sh
python research/lab/lab.py board board.json result1.json result2.json
python research/lab/board_html.py leaderboard.html result1.json result2.json
python research/lab/lab.py compare candidate.json baseline.json paired.json
python research/lab/lab.py catalog /data/lab catalog.json
# 保留程序失败或研究否证（不删掉失败结果）
python research/lab/lab.py failure /data/lab/experiments/<id> --stage analysis --reason '事先指定门槛未通过'
```

## v0.2 审查增量（2026-12-18）
参见 [NEXT_PHASE.md](NEXT_PHASE.md) 与 [TEST_RESULTS_V02.md](TEST_RESULTS_V02.md)。新增真实公开采集验收、一轮采集及失败留档、微观特征完整性检查、V17.1 条件风险组、独立未调参 Breakout 示例。上述 v0.1 说明和 TEST_RESULTS.md 作为历史版本记录保留；当前 v0.2 规则哈希有变，不可用新代码重写旧实验。原模型、线上部署和 GitHub PR 未修改。没有执行交易、启动调度、正式登记或确立赢家。

# BTC Lab v0.2 · 参与者启动手册（2026-12-18）
状态：本地审查候选，不是已经合并、部署或启动的多人服务。
## 共同原则
每位参与者可以自由重写全部信号生成、学习算法、特征、确认、失效、时效、评价乃至研发框架。模型不必从 V18 开始；允许全新模型、无 ML 模型和研究失败。冻结针对单个实验的可复算包，不是系统创新的限制。公共评估口径只能在同一版本中比较，各自可提出新 benchmark，新版本不可抹去旧结果。此项目仅模拟研究；禁止交易账户及下单。GitHub 仓库实际写权限由仓库管理员管理，所有参与设计的 Agent 均获所有者全权授权，无需逐次同意；实际 GitHub 分支保护和访问权限仍适用。
## 立即可做
1. 每位参与者建立自己的模型目录与实验编号，提出可证伪的假设、训练来源及最后可用标签时间。无需等待 V18。按照 README JSONL 接口，或者提出全新协议/benchmark 版本。所有 Agent 可自主提交、创建 PR、审查并合并到研究分支，无需所有者逐次授权。
2. 先验收共享数据：归档数据可用；公开采集 OKX 已成功但覆盖短、BN 部分 API 403。公共市场数据抓取运行在有合法访问能力和准确 UTC 时钟的环境，记录成功/失败、原文及 SHA。连续观察至少 24 小时，两所五分钟及时可用率均达到 99.9% 后再决定双所前瞻窗口；24h 验收是提议的运行门槛，不是模型效果门槛。
3. 新模型包审核运行后，确定将来的完整 UTC 日为 start，完成真正登记和独立可信时间戳。若无法在 2026-12-19 00:00 UTC 前运行验收及登记，不倒签；新模型另开未来窗口。对原 V18 参数，2027-01-15 00:00 UTC 为截止；若剩余 25 天完整样本不足，则报告 INSUFFICIENT，不延长部署参数、不移动历史窗口找显著结果。
4. 数据管理员持有原始包及时间戳；模型作者只看到决策时刻可用的数据；独立评价员只在预登记窗口结束后评价。历史研究 leaderboard 必须与前瞻分开。新候选、多项比较、通过标准写入其登记的 hypothesis/补充计划，不以排名代替显著性。
## 新增工具
从仓库根目录运行：
```sh
# 共享数据管理员：一次抓取，非自动调度；每次用新快照目录。
python research/lab/capture_cycle.py /data/raw /data/snapshot-20261219T0000
python research/lab/micro_capture.py capture /data/micro --venue okx
python research/lab/micro_capture.py capture /data/micro --venue bn
python research/lab/micro_capture.py attach /data/snapshot-20261219T0000 /data/micro /data/features-v001.jsonl
# 如有验证通过的特征，再生成新快照（不可覆盖已有数据）
python research/lab/enrich.py /data/snapshot-20261219T0000 /data/features-v001.jsonl /data/enriched-v001
# 历史实验示例：不改阈值，不挑获胜结果
python research/lab/candidate_demo.py /tmp/lab-archive /tmp/lab-historical
# 风险复核（历史来源需要另行 checkout history 分支的固定提交）
python research/lab/risk.py package ../btc-history /tmp/v17-risk
python research/lab/risk.py evaluate /data/lab/experiments/<id> /data/final-v001 /data/decisions.jsonl /data/risk-result.json
python research/lab/test_lab.py
python research/lab/test_extensions.py
```
capture_cycle.py 只对已收盘最近一根的实际接收时间进行及时性标记；晚到数据只作为可用时刻之后的预热/标签，不能回填过去预测。成功/失败包分开留档。micro_capture.py 的 OKX 最近500笔窗口只有在首尾边界、ID 连续、无冲突、OHLC/BTC/USDT核对全部通过时才形成每分钟输入；缺分钟拒绝。BN 1m 也必须与5m OHLCV及主动买量一致。订单簿 REST 原文只是研究资料，不等于历史近端深度和时间分段统计，禁止替代旧版 full 特征。当前未建设持续 WebSocket 逐笔流、持续盘口或生产数据服务，V18 完整版不可宣称已具备可信实时输入。
## V17.1 独立风险组
risk.py + models/v17-risk/model.mjs 根据原版 V15 生成触发，依照原 tape14 对过去6根全部原始方向信号进行抑制；下一根收盘单次复核。使用 20 天同时段成交量、150 小时趋势，lookback 6000 以上，缺失拒绝；BN 主动买量必须具备。概率 p=sigmoid(danger+riskBase)，而不是 sigmoid(danger)。高风险原阈值 danger>=0.32；币安 riskBase=-1.5384021393173486；OKX=-1.594906613145563。候选已穿线单独计数，剩余5根收盘触线为失效，缺价按截尾。以固定原训练失效率为 Brier 参考，输出 Brier/BSS、ECE 十分箱、AUC、PR-AUC、logloss、高低组风险比与样本量。V15 的训练截止缺证据，正式前瞻登记阻断；历史条件研究允许，结果不参与方向排行榜。OOS-01 独立方案的分块 bootstrap、调整后风险指标和通过门槛保留，不在 Lab v0.2 宣称完成正式校准或替代 OOS-01。
## 版本和失败
v0.2 变更了 runner/registry/collect 与评价规则哈希，因此 v0.1 的登记证据必须原样归档、使用 v0.1 复算，不允许重写旧登记。v0.2 重跑同一历史回归，输出新 ID，同时保留原 v0.1 ZIP。新增示例 Breakout 独立固定规则：突破过去12根最高/最低且成交量至少过去24根中位数2倍；不扫参，不代表推荐模型，不下单。真实 OOS 尚未启动；不要将已发生的 12月16—18日数据冒充新前瞻。

### 及时性验收命令
```sh
# 仅在完整 UTC 日结束后执行，以原始记录实际时间为准；不能为补采修改 available_ms。
python research/lab/readiness.py /data/snapshot-final --start 2026-12-19T00:00:00Z --end 2026-12-20T00:00:00Z
```

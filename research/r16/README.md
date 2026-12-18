# BTC V18 R16｜独立时间外研究（仅模拟）

**研究代码和预注册候选，尚无未来样本结论。** R15 代码、正式看板、Muse、旧数据及参考结果不修改。

完整设计见 [protocol.md](protocol.md)。主实现采用同一价格共同有效样本、滚动训练/校准、固定 Vol 机会、V0/V1、D1/Dref、E、十项配对日块检验。Neutral-common、Price-common 用冻结 R15 C++ 路径评分，不冒充原微观完整版。每次预测需要当时的公开完整价量、指数、标记数据，且在收盘后60秒内真正写入，错过不可补记。所有数据只读；不会下单、通知、修改正式模型或接入账户。

## 一次启动（需要持续运行的 Python 3.12 / g++ 机器）

```sh
git clone -b research/r16-oos https://github.com/sin199/btc-v18.git
cd btc-v18
python3 -m venv .venv
. .venv/bin/activate
pip install -r research/r16/requirements.lock
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m unittest -v research.r16.test_r16
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m research.r16 start
```

start 自动完成归档散列核验导入、缺口补齐、双所数据检查、干净提交协议冻结、连续只读观察。首次冻结时，S 为冻结及已知数据范围之后的下一个UTC零点，180日后才可评价。UTC开盘日归属。此前继续采集作为预热；最后一小时继续采集以完成标签，不再产生新的测试预测。命令必须在能够持续运行的机器执行，当前聊天执行环境不能保证存活180天。重启重复执行 start 即可恢复原 freeze.json；缺失原状态时不要伪造前瞻回填或重建旧预测。**把 research/r16/state/ 整个目录连同研究日志持续备份，不能只保留代码。** 无需交易密钥。

单独步骤：
```sh
python -m research.r16 audit-r15
python -m research.r16 seed
python -m research.r16 ready
python -m research.r16 ingest --start 2026-12-16T00:00:00Z --end 2026-12-18T00:00:00Z
python -m research.r16 freeze
python -m research.r16 observe --loop
python -m research.r16 quality
# 180日结束之后，首次最终评价锁定可用行情评价时间，输出两所结果和文件hash：
python -m research.r16 evaluate --final
python -m research.r16 reproduce
```
所有前瞻数据落在本地 SQLite（raw、bars、conflicts、models、forecasts、failures）和 freeze.json，数据库默认 WAL。可通过根参数 `--state /absolute/state` 指定持久位置；该参数在子命令之前。不要提交运行状态、未公开记录、任何账户资料。预测每所链式 SHA-256，重复时点拒绝写入。模型和训练数据散列、每折时间边界、基准选择、时间戳及数据证据均记录。质量命令不打开主指标；最终评价前不汇报效果。

## 明确边界

- 原 R15 历史复算和初始参考均保留。未来 R9/R13/R14 原规则不完整，不虚构对照；新完整微观 R15 需要可验证逐笔/盘口源，当前先标 NOT_EVALUABLE，量价共同版本独立记名。
- 主成本与 R15 一致，双边10bp，非可成交价；压力矩阵及固定名义本金无重叠模拟另报。资金费用还未接上可靠跨所公开资金费归档，明确为未包含，不得据此称实盘盈利。完整微观消融、资金费、部分分层报告尚待获得所需可验证输入及扩展审计。
- 当前版本没有配置外部常驻进程或定时服务；需由使用者在其持久主机运行 start。GitHub 只保存代码，不保证每5分钟按时观察。若断网、停机导致机会缺失，标不完整，不能回填为实时预测。
- 完整十项通过才是主研究通过，缺数据或样本不足均不通过；旧替换规则另行评估且不自动启用。即使研究通过，也不是盈利承诺。

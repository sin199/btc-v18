# A03 · 流动性价位与突破反应

**[结论与下一步](report.md)** · [主方案 f8e97b7](plan.md) · [补充方案 e58eb42](followup.md) · [发现空组后追加的核对 ae9bd9d](attribution.md)

本目录为独立历史研究。只读版本库文件，没有联网、订阅、账户、下单或推送动作。使用 Python 3.12 和仓库固定依赖。复算时在共享分支根目录执行下列命令，输出写入新的临时目录。不要用 Python 优化模式跳过断言。

```bash
set -eu
python -m pip install -r research/requirements.txt
(cd research && sha256sum --quiet -c CHECKSUMS)
cd research/shared/a03-liquidity
sha256sum --quiet -c SHA256SUMS
sha256sum --quiet -c INPUTS.sha256
sha256sum --quiet -c SUPPLEMENT.sha256
python -B -m unittest test_context
out=$(mktemp -d)
python -B study.py --output "$out/results"
python -B verify.py --input "$out/results" --output "$out/audit"
diff -rq results "$out/results"
diff -rq audit "$out/audit"
python -B exposure.py --output "$out/followup"
diff -rq followup "$out/followup"
python -B attribution.py --output "$out/attribution"
diff -rq attribution "$out/attribution"
```

补充程序读取库内封存的上一步结果，先完成对应目录比对。跨平台的浮点末位和 gzip 字节可能不同。在本次环境中两次完整模型回放输出逐字节一致。五个状态测试通过。独立核对覆盖 51,222 个决策时点、4,924 行突破策略结果和 4,120 行模型与事件对照。

## 从哪里接手

- [model.py](model.py) 用上一根之前固定的高低点识别当前对上一根的反应。训练集读入本所主动成交占比，缺失值保留。模型名称 Flow 仅表示 A03 的消融对照，与 W02 的同名模型不同。两侧分数只用于排序。
- [study.py](study.py) 沿用 A02 可用性、原四组决策记录、提前计分与单边 5+2 bp 成本。压缩文件 results/decisions.csv.gz 按交易所与行号记录分数、门槛、方向与未发原因。below 为不足门槛，tie 为平分，cooldown 为间隔未满，sent 为发出。行号从 2025-12-16 UTC 零点的五分钟开盘算起，时间戳为收盘毫秒。
- [reaction.py](reaction.py) 与 [逐笔记录](results/breaks.csv) 中 j 为突破行，i 为决策行，action 为模拟方向，invalid 为首次违背假设的收盘行，空值表示未出现或未参与。delayed 为即使已失守也顺破的时间对照，invalid 只检查决策以后的收盘。策略结果只按统一到期计，不作账户权益累加。
- [context.py](context.py) 为无第三方依赖的研究函数。传入同一市场最后 49 根连续已完成的五分钟线，每行依次为 UTC 开盘毫秒、开、高、低、收。observe 还要求数据时点 asof_ms 位于刚收盘的一根之后且未到再下一次收盘。crossed_side 为越过的边界方向，不能用作交易方向。reaction 只接收紧接着的一次已完成收盘，调用方须核对行情源、同一合约和实际时间，状态不发消息。
- [exposure.py](exposure.py) 先登记原提醒的首根状态，再分栏记录下一根反应。followup/calls.csv 的 second、到期与配对字段只能用于事后复核。归档后两日来自 W01、W03 的公开归档。所有输出行保留原分母。
- [verify.py](verify.py) 从价格重建标签和突破，截断未来检查价位特征，复算门槛执行、成本和冷却，引用伙伴的 [notice-audit](../notice-audit/audit.py) 进行事件配对。 [attribution.py](attribution.py) 独立于 C++ 路径引擎，按原路径库抽样行号及本所波动率复核原提醒。attribution/unique.csv 的 sum 为顺向合格路径为零的时点数，size 为同所去重后的突破提醒时点数。

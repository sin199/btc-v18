# BTC OOS-01 | 待审查研究模块
**未启用、未提交 PR；所有测试使用历史时间平移夹具，不是新数据。**

## 查证结论
- `tools/export.py` 的 j=365 固定银行及校准区间，`research/simulate.py` 的 Neutral 等权逻辑；`freeze.py` 对银行逐元素一致性及两个已存 V18 门槛进行校验。只生成本模块 freeze.json，不重新训练。
- 币安 Neutral 门槛 0.20383789062499957，OKX 0.21356445312499872。完整模型 0.217699167931049 / 0.22264827449965297。原路径只看过去已走价格；不是无方向随机模型。
- V15 两历史目录 `muse-v15.txt` 字节一致，内嵌 MODEL 有权重、门槛但无训练截止元数据；历史分支提交仅为归档，不能推定训练截止。Kronos 不重跑。
- V17.1 `study/train.py` 用 LogisticRegression(C=.003) 将标准化系数折回原特征空间；failure.b+w·x 即 logit，danger=logit-riskBase，riskBase 是原训练样本失效率的 logit；故绝对概率为 sigmoid(danger+riskBase)。训练最后标签：币安 2026-09-16 23:25 UTC、1980 条、17.6768%；OKX 22:35 UTC、1808 条、16.8695%。不将 0.32 当概率。
- 行情连续性与可信时间见证尚未验收，不运行 register.py。所有 Agent 可自行审核就绪条件并完成登记，无需所有者逐次批准。需真实登记时间早于起始日；若错过不得补登记。登记本地回执非第三方可信时间戳。
## 测试和运行
工作树目录相邻：btc-v18 (PR HEAD df7f62b) 和 btc-history (24c949d)，Python 3.12、Node24、g++ C++17，固定 research/requirements.txt。
```sh
cd research/oos-01
python test_oos.py
# 校验派生门槛，必须在登记前单独运行：
python freeze.py
# Agent 自主完成研究质量核验后、开始日前才允许：
# python register.py --approve-reviewed-plan
```
公开数据只读，以下为待审查运行模板，不是已执行命令。运行器须在每根收盘后尽快调用；从12-16开始接续，已过去的隔离期可用 backfill.py 补齐价格并保留真实接收时间（不计分、不补发）；否则完整EMA接续缺失会停用。当前采集器单次快照，未安排自动任务。应为 OKX 高频启动单独成交采集，以完整ID及量价校验作准，不要依赖每五分钟500条。币安深度需要原归档口径的近档/1%档和分段中位快照（不能靠当前 top-of-book 伪造）；该输入需独立审计后以 depth.json 提供。未实现币安原深度数据源自动完整采集；原完整组因此可能不可用。外部 depth 的原始文件、聚合方法与接收时间需另行人工审计。可先检查 price 次级组。
```sh
python backfill.py /data/raw --venue bn  # 仅隔离期价格预热
python collect.py /data/raw --venue bn
python validate.py /data/raw /data/bn-bars-v001.csv --venue bn
python minute.py /data/raw /data/bn-bars-v001.csv /data/bn-minute-v001.json --venue bn --depth /data/depth.json
python extras.py /data/bn-bars-v001.csv /data/bn-minute-v001.json /data/bn-extra-v001.json --venue bn
python record.py /data/bn-bars-v001.csv /data/sealed --venue bn --mode full --extras /data/bn-extra-v001.json
# OKX 对应调用去掉 --depth。price 模式去掉 --extras。
# 版本化 normalized 文件，禁止覆盖；保存每次输入和原始packet。
# 到期后封存:
python seal.py /data/sealed /data/bn-decisions.jsonl --venue bn --mode full
python funding.py /data/raw /data/bn-bars-final.csv /data/bn-funding.csv --venue bn
python evaluate.py /data/bn-bars-final.csv /data/bn-decisions.jsonl /data/bn-result.json --venue bn --funding /data/bn-funding.csv
python verify.py /data/bn-bars-final.csv /data/bn-result.json
# OKX 同样执行；不允许用单交易所替代双所:
python verdict.py /data/bn-result.json /data/okx-result.json
```
输出 JSON 包含逐条记录、各模型汇总、事件与匹配、27种成本、分块CI、风险校准；可转 CSV，不改原研究结果。记录器仅封存最后一个当时可见时点，不能补写旧预测；本地文件排他创建并保存输入哈希，须额外用外部不可篡改日志作为可信见证。

## 目前边界
- 未运行公网数据抓取（执行环境网络限制）；未检验实时 API 当前接口和吞吐。REST 仅是采集骨架，不是部署级数据源，也不是完整盘口采集器。
- 预测器用部署 JS engine；严格同样的权重、银行、冷却；完整特征通过 extras.py 校验。原 Python 与 JS 的极小数值差异须由完整真实新数据验证。若出现时间缺口，精确EMA不能无条件重置，暂停输出，待原始输入补齐后重放接续，旧预测不补发。
- 原计划中的趋势延续、多空分表、资金费完整性门槛及风险回归置信区间仍需完善；目前只输出主指标及风险回归系数。27日样本的区间很不稳定；结果无论如何不能用于交易。
- 未实施自动任务、任何交易操作、提交、推送、合并、上线或通知。

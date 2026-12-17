# W01 复算和交接

[研究报告](report.md) · [预先冻结的规则](plan.md) · [新增日数据说明](sources.md) · [主结果](results/summary.csv) · [归因](audit/reasons.csv)

**本轮未通过。** 同一归档期对齐 A02 的连续测试段，另外保留第一个归档外 UTC 日。下一步优先检查相同波动及近期涨跌条件下，启动前流动性变化有无增量。没有修改现有模型、看板或推送任务。旧版本的复算证据见[四版复核](../../codex-b/versions/README.md)。

## 离线重放

从 `research/shared` 仓库根目录运行。在已安装 Python 3.12、[固定依赖](../../requirements.txt)、GNU coreutils 和支持 C++17 的 g++ 的 Linux 环境中，无需联网。新环境可先用 `python -m pip install -r research/requirements.txt` 安装依赖。不要使用 `python -O`。输出必须为不存在的新路径。

```bash
set -eu
w=research/shared/v19-window
out=$(mktemp -d)
(cd "$w" && sha256sum -c INPUTS.sha256 && sha256sum -c SHA256SUMS && sha256sum -c AUDIT.sha256)
python "$w/run.py" --output "$out/results"
python "$w/verify.py" "$out/results" --output "$out/audit"
diff -rq "$w/results" "$out/results"
diff -rq "$w/audit" "$out/audit"
```

三次回放的十份结果、三次最终复核的三份诊断分别逐字节相同。跨平台浮点末位与 gzip 字节可能有差别。脚本还会校验原归档、A02、伙伴第二轮及四版复核的清单。后续若其他研究更新旧依赖，可在本轮报告提交对应的独立工作树重放。

可选的联网复采只调用公共市场数据，使用 curl 和 OKX 官方逐笔压缩包。下面命令新建缓存，避免覆盖冻结输入。交易所可能滚动删除接口历史或修订统计，复采差异请另存。

```bash
w=research/shared/v19-window
tmp=$(mktemp -d)
python "$w/collect.py" --output "$tmp/check" --tape "$tmp/okx.zip"
diff -rq "$w/inputs" "$tmp/check"
```

本轮用同一份逐笔文件、重新下载其余接口数据复采，三份输入一致。OKX 前 16 小时逐笔重建，末 8 小时使用本所公开汇总，数据可见时间的实际延迟仍未知。5 分钟 K 线以收盘后可用为假设，0、5、10 分钟等待只移动成交价格，不模拟原始行情源延迟。

## 复核边界

- 起点 f76f2da。主方案 c105b75，数据源补充 41ee8cd，新增输入 28ec7be，拟合与计分 7755947，十份结果 1e94cb5，独立算术与扰动复核 4438780。结果提交显式指定无命中时的两列缺值类型，消除了 pandas 警告，输出与首跑相同。
- [model.py](model.py) 单所独立拟合。沿用 V18 历史可用性条件和路径分数，叠加主动量窗口完整性。OKX 历史分钟记录从第 184 天开始，覆盖本轮训练所需区间。历史有一根无法与 K 线对齐，前两段训练集的可用样本从 17,268 降至 17,220。历史测试期币安可用 25,314 根，原掩码排除 594 根，OKX 可用全部 25,908 根。单日回放只使用本轮必需的共同输入，Neutral 读取归档封存路径库，校准在新增日前完成。单日没有重建 Price、R15 和 A02。
- [run.py](run.py) 不重新估计旧版，历史提醒沿用 A02 冻结输出，并逐时点核对重建的 Neutral。每次只使用训练时已经到期的事件，合格时点平分事件权重，负例总权重与正例相同。排序不要求固定提醒数。计分才读取未来行情。
- [verify.py](verify.py) 独立按价格差重建事件、配对、标签权重、全部交易成本、资金费和主检验区间。重建两套归档末路径库。对每所四段分别将中点后的价格乘以扰动项、互换主动买卖量，调用相同拟合程序，检查中点及以前特征和预测不变，之后分数确有变化。该检查固定历史 V18 掩码和已存路径分数，没有独立重写回归求解器。原路径模拟的独立验证参见[归档脚本](../../verify.py)。
- 复核通过 52,368 行决策、8,048 行模型提醒、4,695 行模型与事件组合、1,080 行压力结果。四个旧方法按两所及全部、多、空共 24 组，核对提醒数、普通与十分钟命中、方向正确率、延迟正确率和净均值。重复模型及两所数据不能当作相互独立的交易样本。

## 数据字典

| 文件 | 读法 |
|---|---|
| [decisions.csv.gz](results/decisions.csv.gz) | 每所每个可到期时点一行。i 自 2025-12-16 00:00 UTC 起按五分钟开盘编号，发信时间为 1765843200000 + 300000 × (i + 1) 毫秒。ready 为假时无可用决策。未运行的模型留空。1 多、−1 空、0 观望。choice 为 Neutral 倾向，anchor 为过去一小时方向，cont 和 rev 为各自扣费后为正的模型分数，edge 为延续毛变动估计，单位 bp |
| [folds.csv](results/folds.csv) | seg 为从零起的 UTC 日，275、305、335、365 分别从 2026 年 9 月 17 日、10 月 17 日、11 月 16 日、12 月 16 日开始。events 为可训练事件数，positive 为正时点数，vol_cut 为本段训练波动中位数。训练与校准末标签不跨段 |
| [alerts.csv.gz](results/alerts.csv.gz) | 每条提醒的发信收盘 t、方向 s、延迟入场及终点、普通配对 hit、十分钟配对 early。主入场为第 i+2 根开盘，终点第 i+12 根收盘。多空分别按不利方向调整成交价，在入场和退出两侧成交额上计费，除以未滑点入场价。funded_bp 再按开仓后至退出时含退出的结算计实际资金费，按八小时名义时刻对齐，OKX 用结算前标记收盘 |
| [events.csv.gz](results/events.csv.gz) | 每个模型每个事件一行。e 为事件终点，d 为事件方向，first 为首次 0.25% 收盘行号。possible 和 usable 为十分钟价格窗口数及其中可用数。reason 解释十分钟命中或漏报，普通命中仍可能没有十分钟余量 |
| [summary.csv](results/summary.csv) · [periods.csv](results/periods.csv) · [regimes.csv](results/regimes.csv) | archive 为 90 日，extra 为一日。按方向拆分时事件按实际方向、提醒按信号方向。按段时提醒归发信段，事件归终点段。跨段配对只记一次。状态表以提醒时刻分组，空分母留空 |
| [stress.csv](results/stress.csv) · [changes.csv](results/changes.csv) · [tests.csv](results/tests.csv) | 单边费与滑点各以 bp 计，等待以分钟计。新增或丢失的事件按终点比较，提醒按发信时点比较。主比较差值和区间用小数 |
| [reasons.csv](audit/reasons.csv) · [heads.csv](audit/heads.csv) · [ranking.csv](audit/ranking.csv) | 事后诊断。事件漏报与未配对提醒分别归因，省略计数为零的类别。方向分数在同一批 Window 时点上评估。排名表按时点统计十分钟窗口与过线情况，未据此重新调参 |

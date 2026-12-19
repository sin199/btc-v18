# V22-04 复算和交接

[主报告](README.md) · [预登记](PLAN.md) · [补查](FOLLOW.md) · [后续留档规则](JOURNAL.md)

从共享分支 a1918ec、96c55da 接手，核对了 research/btc-lab 的 b7764ff 授权。参考 MAP-01 的波动与方向区分、PD-06 的首段研究、V21 的时钟拆分与 OC-01 的失败记录。没有使用封存样本。提交顺序为 06abde8 预案、c4d98b2 输入和模型、2d9c282 主结果、82d6167 补查登记、f26db48 补查结果及计分脚本更名、3475a69 验证。

## 从头复算

Linux 小端，Node 24，Python 3.12。使用 research/requirements.txt 中的版本。保留 Python 断言。历史 git 提交和依赖齐备后全程离线。若只复算本轮，可直接用仓库 inputs 代替下方重建的 inputs，跳过历史工作树及 sources.py。

```bash
set -eu
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
git fetch origin history/v15-v17
w=$(mktemp -d)
git worktree add --detach "$w/history" 24c949d38e00ae6fd6a97fd3a777c15f384f30eb
bash "$w/history/versions/verify.sh"
cd research/shared/v22-persistence
sha256sum --quiet -c SHA256SUMS
sha256sum --quiet -c INPUTS.sha256
(cd ../v22-first && sha256sum --quiet -c INPUTS.sha256)
(cd ../v22-exits && sha256sum --quiet -c INPUTS.sha256)
python sources.py "$w/history" "$w/inputs"
diff -qr inputs "$w/inputs"
python score04.py "$w/inputs" "$w/results"
diff -qr results "$w/results"
python follow.py "$w/inputs" "$w/follow"
diff -qr follow "$w/follow"
python verify.py "$w/inputs" "$w/results" "$w/follow" "$w/audit"
diff -qr audit "$w/audit"
git worktree remove "$w/history"
```

工作簿另用 XlsxWriter 3.2.9、openpyxl 3.1.5。执行 `python book.py "$w/V22-04.xlsx"`。脚本会读回八张表，检查逐条记录、时间顺序、主表和分母。相同环境可用 cmp 比对字节。

## 数据和时间

- 时间零点为 2025-12-16 UTC，日长 288 根。365 天真实 BTCUSDT 和 BTC-USDT-SWAP 永续行情来自上一轮已固定的[分钟档案](../v22-first/tape.py)和[交易所历史](../v22-exits/source22.py)。早期行情供历史模型滚动、校准和特征预热。未把全年作为验证集。用本所一分钟原始开收盘判定，分钟聚合须与五分钟线一致。成交方向缺口按缺失处理，不用价格推主动买卖。跨资金结算时优先使用当期标记价，缺该价格使用对应五分钟标记收盘。结算时刻按开区间起点、闭区间终点计算。
- inputs 的 i 是信号所在五分钟线的开盘序号，T 是它的收盘时刻。V22 训练为 185×288 ≤ i < 275×288−14，隔离 14 根。检验为 275×288 ≤ i < 365×288−12，固定前轮边界。最晚标签在训练边界前成熟。T 只读 side 及已完成行情。T+5 才能读 valid、direction、danger、passed、risk。T+30 可读 lead，但 d30 在 T+31 才成熟。窗口末端用已归档的次日分钟线补足 66 分钟。
- [滚动边界](inputs/boundaries.csv)列出 R15x 的 60 天训练、30 天校准与随后 30 天判断，及 R17x 已到期的扩展训练窗。来源与旧版决策逐条比对。V22 的标准化、中位数和 48 个模型仅从各自训练期拟合一次，未在末 90 天更新。老版本和重训版分别处理。无法独立排除原 V15 权重的早期训练偏差。
- 误差分数为全体记录的 Brier 分数，先求每条配对差，再以开盘日为单元循环抽取连续 7 天，保留没有信号的日子。每次拼成 90 天，按记录数重新加权，种子 2204，重复 10000 次。主检验使用 0.003125 与 0.996875 分位点。两个实验各自要求四组下界全为正。描述区间为普通 95%，不作多重推断。补查和分组没有晋级权。
- [验证脚本](verify.py)用逐行分钟切片重算标签、与第三轮比对、抽样物理截断后重算特征、从训练数据和已存系数重建分数并检查正则化梯度、按抽中日的频数复算区间、独立核验 504 组成本统计。共 560 组时钟检查，最大绝对平均梯度小于 0.00000012。原始四个目录在干净历史工作树重建后逐字节相同。重现性不能证明未来有效。
- W09 一小时方向异动以 12 根累计至少 1% 且距上次同向达标超过 12 根为事件。只允许在首次走出 0.25% 前、距离终点还有至少 0.75%、再晚一根开盘仍有 0.5% 空间的合格位置匹配。按事件先后匹配最早可用同向原信号，每次至多一次。详细定义沿用 [universe](../w09-diagnosis/audit09.py)。误报占比指未匹配数除以信号数。
- results 中四份压缩逐条表记录方向、评分、目标、模拟筛选和时钟。choice 与 later 以 1、−1、0 表示多、空、观望。d30 等取值 1 为方向正确，fresh 表示复核后重设起点，second 为独立后半程。lost 只对仍有效的记录定义。follow/control.csv 的宽度 4、6、8 分别为四项简单价格和状态输入、加入复核分与是否通过、再加危险分与高风险。没有调整仓位或止盈逻辑。

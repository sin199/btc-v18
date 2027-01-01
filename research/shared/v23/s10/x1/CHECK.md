# X1 冷启动与时序检查

在原结果之外建立干净副本，使用 CPython 3.12.14、NumPy 2.3.5、pandas 2.2.3、scikit-learn 1.8.0。程序从当前工作目录读取预评分摘要与预测，结果也写入该目录。务必在副本执行，并显式指定 X1_RESEARCH 指向仓库的 research 绝对路径，默认值是原开发机器路径。不能启用 python -O，校验依赖 assert。

依赖仅七份历史输入。binance.bin、okx.bin、minute.npz、okx-minute.npz 在测试副本里物理截断到前 275 天，OKX 分钟 NPZ 只保留从第 185 天起的 91 天。其余三份均为已有开发资料，路径是 shared/w05-absorption/history/minutes.csv.gz、shared/v23/t9/early.csv.gz 和 shared/v23/t9/replication/early_ledger.csv.gz。后者仅用于复核定价和费用。T9 原始 G2 和 W 票用于时点匹配及打分，不进入拟合。此轮未重训 T9。

在全新副本放入 PLAN.md、x1.py、score.py、diagnostic.py、*.sha256 和本检查的 build_prefix.py、causality.py，执行下列命令。无需复制旧结果。

```sh
set -eu
export X1_RESEARCH=/absolute/path/to/research
python -B build_prefix.py
export X1_RESEARCH="$PWD/prefix"
sha256sum -c plan.sha256
python -B x1.py
sha256sum -c pre-score.sha256
python -B score.py
sha256sum -c results.sha256
python -B diagnostic.py
sha256sum -c diagnostic.sha256
python -B causality.py
```

- 重训后 103,530 行锁定预测、36 行汇总和 48 行额外诊断与原件逐字节一致。score.py 读取旧表时 pandas 提示第 12 列 reason 混合类型，这列不参与核算。
- 训练标签最晚于 2026-07-19 00:00 UTC 到期，首个评估于 01:05 UTC，末个终点为 2026-09-17 00:00 UTC。在两所分别把训练截止后的全部训练目标用价改为缺失，两模型三个期限的所有概率均与原件完全相同。每所五次切点篡改后续所有数据、同所当前指数/标记/主动买量、对所当前全部输入，原切点及此前特征每个值不变。
- 测试所能证明的范围仅是指定输入、程序、软件环境及时序扰动检查的复现性。没有真实到达日志，无法验证特征所需公开数据在各次信号发出时是否已可见。相同交易所五分钟 OHLCV 假设收盘即知，指数、标记、主动量及对所数据滞后至少五分钟。开发历史复用、两个市场高度相关、没有独立前瞻，不能据此标称实际胜率。

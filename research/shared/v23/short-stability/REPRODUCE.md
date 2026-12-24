# 重跑与交接

起点为 [dec22a7](https://github.com/sin199/btc-v18/commit/dec22a77df5b45c9e531cf6c42a8aec36102ff73)，接续分支为 `research/v23-review-dec22a7`。在该分支的 `research/shared/v23/short-stability` 使用 Python 3.12、[仓库依赖](../../../requirements.txt)和 sha256sum。开启 Python 断言。各阶段仅读取已提交输入并写入新路径。脚本之间经已提交的冻结清单连接，因此务必比较每一步。无需联网。

```bash
set -eu
export OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
for f in *.sha256; do sha256sum --quiet -c "$f"; done
python -B -m unittest test_policy test_bridge
python -B ../frequency20/test_receipt.py
d=$(mktemp -d)
for item in develop:development freeze_policy:locked rolling_price:rolling grade_bars:bars receipt:results roll_receipt:supplemental review_policy:policy_checked.csv review_bars:bars_checked.csv review_receipt:execution_checked.csv latency:latency.csv timing_bridge:diagnostic; do
  prog=${item%:*}
  dst=${item#*:}
  python -B "$prog.py" "$d/$dst"
  diff -rq "$dst" "$d/$dst"
done
```

2026-12-24 UTC 重新执行以上各阶段。上游的 17 份清单共 68 项通过校验，前十步与 dec22a7 文件逐一一致。最后一步另跑两遍，输出与本分支一致。六项本目录测试及两项上游核价测试通过。额外诊断首次联合运行测试时遇到上游同名 latency 模块遮蔽，改用本脚本目录和独立声明时段，单跑和联合运行结果相同。其他上游修订见 [BUILD.md](BUILD.md)。

* [模型和门槛复核](policy_checked.csv)对每所检查 120 个模型、62 次更新。按原始价量重建候选，核对已成熟样本、训练梯度、每日排序和过线首条。最大梯度绝对值低于 1e−7。[分钟复核](bars_checked.csv)分别检查 31426 和 31096 行候选延迟组合、每所 672 行汇总及 248 项后续误差检查。分钟归因穷举四项的 24 种顺序。
* [逐笔复核](execution_checked.csv)核验去重后 1900 条时刻与延迟组合，含两个端点及资金费，末价缺测为零，平均幅度计算误差的逐条最大值小于 1.2e−12 bp。此次使用已归档的候选行情和端点配对证据。没有重新下载所有官方 ZIP。来源、相邻编号、时间和定点价格见 [主项来源](prints/sources.csv)、[主项成交](prints/prints.csv)、[补充来源](more/sources.csv)、[补充成交](more/prints.csv)，另复用 [dual-clock](../dual-clock/REPRODUCE.md) 及 [frequency20](../frequency20/REPRODUCE.md) 的相邻证明。原始 ZIP 再取数可分别运行 `python -B collect.py 缓存目录 新主项目录` 和 `python -B collect_more.py 缓存目录 新补充目录`，需要公开档案网络访问、校验文件、足够空间及时间。归档记录无法提供个人的成交或看到时间。
* [延迟分解](diagnostic/endpoints.csv)中 at15 与 at89 为两个固定跨度正确数。start89_end15 和 start15_end89 分别仅推迟起点或终点。起点贡献为前者减 at15 与 at89 减后者的均值。终点贡献为后者减 at15 与 at89 减前者的均值。逐条校验贡献和等于正确数之差。新表逐项与上游 [latency.csv](latency.csv) 核对，另列 common 供检查替换项。执行顺序无关。交叉项不作为新预测结果。
* [输入检查](diagnostic/admissions.csv)以每个更新段、方向和单项特征为单位。helped 为获准且下一段候选 Brier 降低的次数，false_allow 为获准但未降低的次数，missed 为未获准但会降低的次数。每段按单项加入量价基线计算，不能据此推断同时启用多个特征的合并效果。

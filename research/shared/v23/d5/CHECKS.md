# D5 复核与交接

[升级与复现步骤](README.md) · [事后检查](STRESS.md) · [固定 240 格方案](PROSPECT.md) · [草稿 PR](https://github.com/sin199/btc-v18/pull/17)

复算环境使用 Python 3.12.14、NumPy 2.3.5、pandas 2.2.3、scikit-learn 1.8.0、Node.js 24.22.3 和 Git 2.56.1。运行位置为本研究目录。无需交易所账户。

## 离线回归

```sh
set -eu
d=$(mktemp -d)
sha256sum -c PROSPECT.sha256
python -B test_d5.py
python -B test_prospect.py
python -B test_session.py
python -B ../supervised/test_direction.py
node ../supervised/test_market.mjs
node --experimental-vm-modules ../supervised/test_live.mjs
node ../supervised/test_d5.mjs
python -B report.py "$d/report.html"
cmp V23-D5.html "$d/report.html"
node test_report.mjs "$d/report.html"
python -B ../supervised/build_live.py "$d/static"
python -B ../supervised/build_portable.py "$d/V23-D5-live.html" --zip "$d/V23-D5-live.zip"
node ../supervised/test_portable.mjs "$d/V23-D5-live.html"
cmp V23-D5-live.zip "$d/V23-D5-live.zip"
```

- `test_d5.py` 检查镜像、输入窗口、训练与结算边界、平价判错、空样本和双窗选择门槛。
- `test_prospect.py` 和 `test_session.py` 仅在临时目录使用模拟时钟及本地测试材料。故意构造缺失、平价、空子集和错误到期时间，检查拒绝伪造结果的路径。测试不接入真实采集目录或远端，也不产生研究数据。
- 浏览器代码在 Node.js 中核对方向、原始价格、前台可见性逻辑、断线、行情拒绝、条件等待柱、相邻成交和导出。单文件测试的行情响应为本地夹具。真实浏览器的站点权限、跨域连通和显示须另行确认。

## 原始记录与复算

固定判断的实现与输入锁见 [首批前的代码](https://github.com/sin199/btc-v18/tree/b0634d78088da6a9b3d7011434e94b03be84aa3c/research/shared/v23/d5)。`PROSPECT.sha256` 的 SHA-256 为 `7b916127b23a92d71e71f3f926b034397f7d8d2d3e8c0b2719649664142eea9f`。原件在[单独证据分支](https://github.com/sin199/btc-v18/tree/research/v23-d5-evidence-897ed0f/research/shared/v23/d5/stream)。只读复核不用启动采集器。

完成后，下面的命令从证据分支的完整 Git 历史复算。先在本研究目录保存路径，再读证据分支。两个目录的模型和签发程序都受同一份锁约束。若存档已在本地，可直接把 `e` 设为其研究目录。

```sh
set -eu
d=$(mktemp -d)
review=$PWD
git clone --single-branch --branch research/v23-d5-evidence-897ed0f https://github.com/sin199/btc-v18.git "$d/evidence"
e="$d/evidence/research/shared/v23/d5"
(
  cd "$e"
  test "$(git rev-parse --is-shallow-repository)" = false
  echo '7b916127b23a92d71e71f3f926b034397f7d8d2d3e8c0b2719649664142eea9f  PROSPECT.sha256' | sha256sum -c -
  sha256sum -c PROSPECT.sha256
  python -B verify_prospect.py stream --base b0634d78088da6a9b3d7011434e94b03be84aa3c --complete --replay \
    --cache "$review/results/forward/trade-pages.jsonl.gz" --output "$d/recomputed"
)
python -B review_session.py "$e/stream" "$d/recomputed" --complete
(cd results/forward && sha256sum -c SHA256SUMS)
for f in publication.csv comparison.csv summary.json
do
  cmp "results/forward/$f" "$d/recomputed/$f"
done
```

如果 GitHub 活动还可查询，可在两条 Python 命令中都另加 `--github`，查验每批父提交、新提交、活动编号与服务端时间。存档回执与实时查询覆盖范围不同，活动从短期接口消失时应说明，不能断言已新查到所有事件。若某批最初只有本地回读，后来实时取得活动，以留存的原始回执和活动分别说明差异。

`review_session.py` 独立重建 240 × 3 的日程、每 5 格清单与回执、逐笔起止价及前一成交、签发后首笔取价、缺失状态、非重叠选择和所有分组的命中数。它重新汇总两小时区块并重算配对区间，同时运行浏览器版 JavaScript 核对分数与方向。主统计按每个期限实际核实的成交计分，所有漏发和未核实的到期另列。浏览器历史分母、收盘回放分母和固定前瞻分母彼此独立。

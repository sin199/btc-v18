# D1 / D2 同刻前瞻 · 离线复算与交接

在 `research/shared` 的本目录运行。需要完整 Git 历史与独立证据分支、Python 3.12 和 [仓库依赖](../../../requirements.txt)。只重算已有判断时不访问交易所。以下例子新建临时工作树，不改变当前窗口分支。

```bash
set -eu
export PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
tmp=$(mktemp -d)
git fetch origin refs/heads/research/v23-d2-ledger-118cb2b
git worktree add --detach "$tmp/evidence" FETCH_HEAD
folder="$tmp/evidence/research/shared/v23/paired/window"
sha256sum --quiet -c LOCK.sha256
sha256sum --quiet -c SCORING.sha256
python -B -m unittest -q
python -B live.py check "$folder"
python -B score.py "$folder" --replay --out "$tmp/results"
python -B audit.py "$folder" "$tmp/results"
```

[计分程序](score.py)只读原件里的方向和当时可知的顺势方向。--replay 按每份原件的 289 根输入评估已固定的模型，要求方向相同、分数相符。该检查不会新增、覆盖或重建原件。相邻成交核验缺失时，分母明确减少，不能按重算得到的收盘价填入。

[audit.py](audit.py)使用独立的时间常数、十进制价格和另一种按块权重汇总的方法。检查原件摘要、重复时点、起点编号递增、相邻两组重合行情的修订数、到期、逐笔编号、平价、各侧分母、间隔抽取及结果表。该方法不需要调用训练或交易所代码。

## 第一版提交和追加逐笔

[原件](https://github.com/sin199/btc-v18/tree/research/v23-d2-ledger-118cb2b/research/shared/v23/paired/window)按五个预定收盘一批，最后四个位置一批。每批在 Git 中只增加当时签发的原件和清单。清单含上一批的提交号与回读记录。首个基点为 d5d37ca。核验时逐批检查父提交、文件列表、首次提交的实际字节和最终保留的字节。Git 时间按秒记录，比较到期时保守取该秒末。远端确认指 git ls-remote 读到相同 SHA 后本机的记录。另列 GitHub API 读回相同 SHA 时响应头的日期。两种回读日志均为研究端保存。不能证明用户在某刻看到或接收到提醒。

核验结束后证据分支另存 receipts.json、answers/ 及扩展交易页。以下步骤只读取这些文件，不向交易所发送请求。

```bash
python -B certify.py "$folder" --csv "$tmp/publication.csv"
python -B event_times.py "$folder" "$folder/events.csv"
python -B crosscheck.py verify "$folder" "$folder/crosscheck.jsonl.gz"
python -B diagnose.py "$folder" "$folder/crosscheck.jsonl.gz" "$tmp/extra"
```

[追加方法](CROSSCHECK.md)按成交编号向后错开 4 个编号取 8 笔，检查原始报价及到期相邻成交的编号、时间与价格，另查研究程序签发时刻或稍后首笔成交。改用这个起点只能用于敏感性对照。实际核验与签发的主口径始终相同。各条逐笔证明按原件或到期文件摘要一对一绑定，扩展回查失败不伪造证据。

需要重新查询已有成交时，用 `python -B crosscheck.py fetch "$folder" 新的缓存目录`。仍需 OKX 历史接口开放相应时段。结果含新的网络返回时刻，比较交易编号、价格和成交时间。程序遇到实质矛盾会停止核对。密集调度的重叠性和单一时段的限制不因复算而消失。

[采集时钟](event_times.py)逐条核对终端写入后记录的毫秒时间与签发、成交编号。每次收盘重试原因仅保留类别。重复与未确认两个状态会触发同一条拒绝规则，不能进一步区分。签发至日志的耗时包括文件写入和调用日志之间的间隔，不能视为用户接收耗时。

## 看板

需要 Node.js 22+，界面测试另需 Playwright 和 Chromium。自动化测试只在本机隔离环境使用合成行情。成品从已验证的实际数据构建。

```bash
python -B viewer/parity.py "$folder"
python -B viewer/build.py "$folder" "$tmp/V23-D2.html"
python -B viewer/test_visible.py
python -B viewer/test_display.py
python -B viewer/test_display.py "$tmp/V23-D2.html"
```

[看板设计](viewer/plan.md)分开保存研究数据与浏览器数据。打开页面先展示内嵌的研究样本。切到本机观察并按开始后才访问 OKX。若浏览器禁止本地文件脚本或持久存储，可把 HTML 单独放到一个空目录，在该目录下用 `python -m http.server 8765 --bind 127.0.0.1`，从同一设备浏览器打开 `http://127.0.0.1:8765/V23-D2.html`。清理浏览器、换设备或换本机地址会影响已有记录的可见性。个人数据可导出，不自动发到 GitHub。

浏览器侧使用 IndexedDB 唯一键及同源 Web Locks，报价到期或新一期收盘时撤回当前显示。判定区完整在视口内才可登记，起算点为第一帧准备展示时的毫秒，第二帧确认仍可见。页面真正在用户眼前出现的时刻无法独立证明。无法支持所需能力时显示原因并停止本机记录。在线个人样本的分母不会加入研究结果。

## 行情时钟与中文导出

`freshness.py` 查每组已签发的成交时间、接收时间和交易编号。分别对每个期限与模型，在相邻两个有效位置上比较方向、上行分数和起点。方向相同不表示没有刷新，价格相同也可能对应不同成交。按签发前一小时已收盘涨跌的分组只用于查看偏向。该分组在首批到期后追加，不改变原有判断或主结论。

中文工作簿和 CSV 可从完整固定报告导出。工作簿另需 XlsxWriter 3.2.9 和 openpyxl 3.1.5。CSV 为 UTF-8，含北京时间和精确到毫秒的起止证据。表格的前三行标题不参与计数。确认全部结果文件齐备再运行。

```bash
python -B freshness.py "$folder" "$tmp/freshness"
python -B export.py report "$tmp/exports"
git worktree remove "$tmp/evidence"
```

逐条行按时点和期限排列。全部预定位置均保留，错过、未到期、缺测和已核验分列。工作簿顶部从逐条记录按期限用公式计数，其他页为固定研究快照。导出程序会重新打开文件，校验每个期限的分母、正确数与比例。工作簿使用可选依赖，核心评分程序不需要安装它们。

## 回读时间和两批后续对照

用 `python -B publication_windows.py "$tmp/results/paired.csv" "$tmp/publication.csv" "$tmp/sensitivity.csv"` 复核[首个到期前回读和迟到提交](EVIDENCE.md)对正确数的影响。主计分不受补充检查影响。

[D3 持续涨跌副批](d3/README.md)有独立报价和签发毫秒，需同时读取两条证据链。[次日上午三种方法共用一笔起点](confirmation/README.md)在前两批全部预定到期后再签发。三张表分别核算，不累加。

## 三个版本的本机首显

`viewer/build.py` 的 --common 参数构建带次日三模型样本的观察页。浏览器版直接从最近完整的两个小时分别计算变化，扣除七项投影后得到 D3 分数。按实际原件逐组比较 Python 与 JavaScript 方向。脚本默认不访问市场，只有手动开始本机观察才访问 OKX，退出或切换页签时停止签发。三版本和旧双版本使用独立的本地数据库，避免口径混用。

```bash
python -B viewer/three.py --source "$main_ledger" --folder "$d3_ledger"
python -B viewer/three.py --folder "$common_ledger"
python -B viewer/build.py --common "$common_ledger" "$tmp/V23-observe.html"
python -B viewer/test_visible.py --common
python -B viewer/test_display.py --common
python -B viewer/test_display.py "$tmp/V23-observe.html"
```

上面三个账本变量分别为三条证据分支的 window 目录。个人记录可从本机观察页导出 JSON。研究分支上的样本不代表个人真实收到，用户不需上传个人数据才能查看研究结果。

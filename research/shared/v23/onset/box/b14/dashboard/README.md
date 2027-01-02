# 每轮研究的看板交付

[交易计划看板](https://btc-v23-trade-desk.daring-stoat-1533.chatgpt.site/) · [方向复核看板](https://btc-v23-review.daring-stoat-1533.chatgpt.site/) · [B14 交互结果](https://btc-v23-trade-desk.daring-stoat-1533.chatgpt.site/research.html) · [本轮报告](../README.md)

用户要求每轮同步看板。保留当前研究的原始页面和脚本。在下一轮独立目录生成新研究页，两个构建器都取同一份新文件作为 research.html，保持书签有效。首页入口写明新编号及实际状态，指向该页。失败或无样本也更新，避免把回放分数当实时胜率。不要因展示更新而改信号引擎、已发记录或账户逻辑。

1. 在共享分支同步预案、无标签票、评估和独立核对。研究页说明相对上一版的改对、改错、漏报、到达时钟、样本量、成本、失败案例及可见的研究范围。无数据的分母不显示胜率。
2. 用当前站点源码的最新基线，仅更新研究入口与研究页。保留用户随后新增的其他功能。核对两个入口与页面中的实际数据，确认热切换交易所、样本期和延迟以及点击案例都读取正确记录。用同一份数据重建两处发布包。已有站点更新维持原访问范围。
3. 通过 Sites 保存和发布研究展示。两个入口均核对线上版本，记录成败。同步看板源码和说明至 research/shared。看板部署成功不等于交易模型上线，研究结果只读。

本轮运行位置为 research/shared/v23。使用干净的输出目录。B14 的 build.py 无参数时只重建本轮独立历史文件，带两个现有站点的本地源码目录时还会在相应 dist 中替换标记区并写入研究页。后续轮次不应再用 B14 脚本覆盖新站点。

```sh
p=onset/box/b14/dashboard
python3 -B "$p/build.py"
node "$p/check.mjs"
out=$(mktemp -d)
python3 -B supervised/build_live.py "$out/desk"
python3 -B s10/board/build.py "$out/review"
node s10/board/check.mjs "$out/review"
cmp "$p/research.html" "$out/desk/research.html"
cmp "$p/research.html" "$out/review/research.html"
(cd supervised && python3 -B test_build.py)
```

## B14 实际发布

交易计划站第 6 版源码 4091bd34300b6d44ff5c8062ed8637cf6e91d450，方向复核站第 2 版源码 290dbae7562db63667ee6c124beea48cd8896ee6。Sites 均返回发布成功，未改公开访问范围。已重新构建整站并与各自部署目录逐文件比对一致。Node 离线单测覆盖 8 组比较、双延迟合计 140 条改向记录（含过期及重复时点）、8 个案例视图及两个入口。已检查历史回放、失效与构建测试。托管预览中继未就绪，未完成真实浏览器排版与点击复查。没有连接账户，没有将 B14 用于实时交易计划。

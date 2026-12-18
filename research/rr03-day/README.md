# RR-03 · 连续 24 小时只读影子验收

## 已冻结的窗口

2026-12-18 10:10 至 12-19 10:10 UTC，共 288 个五分钟收盘，窗口末根的截止时间为 12-19 10:11 UTC。币安期货公开时间请求在 12-18 10:07:19 UTC 返回 HTTP 451，采集器随即停用该所。该记录表示一次访问限制，其余时点标为未请求。OKX 公开时间请求返回 HTTP 200，独立运行。窗口为连续滚动日，完整 UTC 日的 Lab 运行就绪判定另行处理。

[冻结验收预案](plan.md) · [窗口清单](evidence/run.json) · [币安预检](evidence/preflight-bn.json) · [OKX 预检](evidence/preflight-okx.json)

## 复算与证据

使用 Python 3.12、Git 和仓库既有的研究依赖。从仓库根目录执行。复用 RR-01 与 RR-02 固定提交中的公开行情采集、价格校验和回执代码，模块在导入前逐个核验 SHA-256。以下两次 fetch 只在本机缺少对应 Git 对象时需要。

```sh
git fetch origin research/receipt-recovery-b7764ff
git fetch origin research/rr02-shadow-b7764ff
```

本轮的 `evidence/h00.jsonl.gz` 到 `h23.jsonl.gz` 按相对小时划分，每份 12 行，每行含同一目标收盘的交易所目录。每份原始成功响应使用原文字符串留存，失败请求保留 HTTP 状态、大小、时钟和摘要。每条路径保留进程阶段、退出码、文件哈希、发布凭据与未发布的暂存文件。文件采用规范 JSON 并以换行结束，归档时核对原字节。每张回执绑定本所快照哈希。按时点统计行情覆盖率，重复写入或恢复均不会增加行情样本数。

到期后独立复算只读上述证据。复算程序核对冻结文件、原始响应、合约字段、确认状态、时序、哈希、发布前后中断和重复调用。没有 `finished.json` 或未过最后截止时禁止结算。输出目录须为新目录。

```sh
python -B research/rr03-day/review.py research/rr03-day/evidence ../rr03-replay
python -B research/rr03-day/review.py research/rr03-day/evidence ../rr03-repeat
diff -r ../rr03-replay ../rr03-repeat
```

`markets.csv` 列出两所完整分母。延迟为四接口最晚接收时刻减目标收盘时间，包含主动等待、传输和本地启动开销。实际发布时间可能更早。`requests.csv` 列出实际发出的行情批次，预检单列。`receipts.csv` 按三条独立路径列出发布时间及剩余预算。发布前中断在临时文件同步后直接退出，恢复负责首次正式发布。发布后中断在正式文件与凭据落盘后退出，恢复负责辨认已发布文件。恢复耗时从父进程确认中断到新进程完成恢复，包含进程启动和退出。每次恢复后再重复一次检查幂等性。`verdict.json` 分别给出两所和双所交集结论。

## 采集与接续

下面的命令会访问公开市场数据。采集需要 Linux 和支持 `%header{retry-after}` 的 curl，影子程序只写本地文件，无需账户。首次启动固定窗口，重启时指定同一 live 目录，控制器使用非阻塞文件锁。每小时结束后可用相同命令增量归档，原证据若有差异会报错。新观测应使用独立目录。

```sh
python -B research/rr03-day/observe.py ../rr03-live
python -B research/rr03-day/progress.py ../rr03-live
python -B research/rr03-day/archive_day.py ../rr03-live research/rr03-day/evidence
```

每次进度核对仅纳入已经超过 60 秒截止并额外等待 30 秒的时点。合约、指数和标记三价必须同批确认，过期回填不得纳入。仅评估本机上这一轮 REST 行情接收及文件恢复。没有外部时间见证、实际下单或线上部署。

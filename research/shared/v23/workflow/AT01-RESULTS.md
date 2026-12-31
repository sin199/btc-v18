# V23-AT01 本地验证与独立交接

基线 cea2f68111d1a41d602a8611ba239513638a2fa4；预案 1ae4a8b99f4c5f1e71878c820fbd15d29faafedb；实现 42fad9c13a4dd1b7b41997e9e690ff4f505e28b6。在 Linux Python 3.12.16 / Node 24.24.0 / Git 2.56.1 的临时目录，从 GitHub 固定 base 获取 sparse source 文件并核验 blob SHA，新增文件上传时与本地 Git blob 完全匹配。未从远端完整 clone（TLS 证书链校验未通过，没有关闭验证），真实 Git 完整历史执行由本分支 Draft PR 的三平台 Actions 核验；本地 Git 历史用完全可重放的临时合成仓库。

## 实测
- `python -B research/shared/v23/workflow/run.py`：10/10 组，22.86 秒（不含安装；草稿/本地复算，未伪称真实 HEAD 历史检查）。
- 原 18 项 Python 独立通过，保留原 60 秒上限；全量 unittest discovery 41/41，通过 23 项新增 AT01 回归。全量预算 240 秒仅用于新增 Git 测试，不变更研究通过标准。
- 原七组 Node（guard_ledger、storage、answers、market、review、receipts、live）通过；额外运行当前基线新 test_paper.mjs 通过，不改变原模拟盘。
- gate.py、reference.py、import_lc03.py、旧两份 Python 测试以及 LC03 五个归档文件与基线 blob 一致。固定 PR #20 与当前基线 LC03 整树均为 817ea5cd55ad6939f03475fda7ff6684f603bbec。无真实新案例注册。

| 新回归 | 结果 |
|---|---|
| 合法 bootstrap、真实四阶段新案例；PR merge 候选第一父链 | 通过 |
| 修改窗口、重算清单和替换 marker 后首个/下一 push | 拒绝 FROZEN；追加精确恢复后通过 |
| 删除 case/marker、覆盖 marker、重复 ID、文件 mode 漂移 | 拒绝 |
| 缺少历史 blob、缺少可达侧父链 commit、浅克隆、无固定起点第一父链 | 失败关闭 NOT_VERIFIED |
| 伪造 commit、存在但不在祖先链、错序阶段、提前出现结果、改写 locked | 拒绝；未曾接受的伪造登记纠正后可通过 |
| 原始源路径/Blob 错误、复核摘要不一致、缺失新协议 | 拒绝 |
| 完全相同时点复用未声明、显式 replay、删除保留 staging | 未声明拒绝；合法复用通过；删除拒绝 |

具体验证见 test_trust.py 中 23 个真实临时 Git 测试，且无真实冻结实验修改。异常注入仅发生在临时仓库，旧失败研究不删样、不重算阈值。

## 复现
在本分支完整 Git 历史、干净 checkout:
```sh
python -B research/shared/v23/workflow/run.py --base cea2f68111d1a41d602a8611ba239513638a2fa4 --expect-head "$(git rev-parse HEAD)"
```
CI 也会对精确 PR merge 候选执行该逻辑，full history + sparse checkout。PR 运行结果以实际 Actions 为准；本文件记录上传之前的本地验证，不声称已通过其他平台。

## 安全与权限边界
不修改 main、共享分支、真实账户、线上部署、冻结案例、仓库权限。没有中心化审批者，任何授权且有写权限的 Agent 可自主研究、登记、复核、提交，保护仅限已接受证据。继续依赖已保留的第一父 Git 历史和未被绕过的检查器，不能抵御强推删除历史、修改检查器或跳过工作流。未设置分支保护；直接推送发生后检查只能报告，普通精确恢复可通行。Partial clone 的必要公开历史对象缺失时必须 NOT_VERIFIED，先只读物化所需对象。不读取未开放封存。Git 源对象关系和摘要一致并不等于真实行情/特征到达时间、作者独立性或前瞻盲测。只比完全相同时点集合，不将部分重叠视作自动独立证明。保持所有原 Agent 权限。

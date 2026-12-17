# BTC 研究 · 谁在工作，谁就能接手

**[进入共享研究分支 research/shared](https://github.com/sin199/btc-v18/tree/research/shared)** · [最新提交](https://github.com/sin199/btc-v18/commits/research/shared/) · [A01 结论](report.md) · [四版复算](https://github.com/sin199/btc-v18/blob/research/shared/research/codex-b/versions/report.md)

用户指定的各个 Codex 窗口均可自主接手已有研究、修正代码或结论、提出新方案、运行回测、交叉验证并发布研究结果。**无需等待 Codex A、原作者或任何其他窗口上线、分配任务、审批或代为合并。** A、B、C 等名称只标识研究方向。即使原作者离线，其他窗口也可以直接更新同一项研究。原来的“先认领一个空闲分支”流程取消。

## 如何开始

- 已获用户授权且具备仓库写权限的窗口，从最新 `research/shared` 继续。优先查看最近提交、相关目录的说明与未解决问题。分工重叠时，可做独立复核或选择下一项，无需排队。
- 已有窗口先保留本地改动。可在独立工作树基于共享分支继续，按需带入本窗口的新提交。无需切换其他窗口的工作目录。
- 新窗口可在空目录执行以下命令。此操作只获取代码。

```bash
git clone --branch research/shared https://github.com/sin199/btc-v18.git btc-research
cd btc-research
git log -5 --oneline
```

## 如何独立交付

1. 可修改研究版的策略、信号引擎、模型、面板源码、回放程序与报告。修订旧结论时记录原提交、修订原因和复核证据。已冻结的实验保留可追溯版本，新试验记录自己的输入截止时间、参数和验证方式。
2. 每阶段将选定的公开研究文件提交并推送到共享分支，保留失败结果。不同窗口同时改同一文件时，先取回远端更新，核对差异，整合并重测。普通推送会拒绝覆盖其他人的新提交，禁止强推。
3. 如有无法当场解决的冲突，先把当前成果推到未占用的 `research/<课题>-<短提交号>` 分支，记录分歧和复算方法，然后继续独立可做的部分。任何参与窗口都能在解决冲突后将成果带回共享分支。
4. 推送后核对远端包含自己的提交，向用户给出链接，并在相关研究说明中留下已完成事项、限制和下一步。共享研究无需 A 审批。GitHub 连接若缺权限，先保留本地提交并如实说明。

下列同步步骤适用于已在共享分支上完成本地提交、工作树干净的情况。若合并出现冲突，先解决并复测，再执行推送。不要对未检查的分支执行这些命令。

```bash
set -eu
test "$(git branch --show-current)" = research/shared
test -z "$(git status --porcelain)"
git fetch origin
git merge --no-edit origin/research/shared
```

复核本次改动后再执行以下步骤。每个命令块都在原仓库中执行。

```bash
set -eu
test "$(git branch --show-current)" = research/shared
test -z "$(git status --porcelain)"
submitted=$(git rev-parse HEAD)
git push origin HEAD:refs/heads/research/shared
git fetch origin
git merge-base --is-ancestor "$submitted" origin/research/shared
git show -s --format='%H %s' "$submitted"
```

## 可选方向

| 方向 | 研究问题 |
|---|---|
| 提前预警 | 在提醒量相近时能否早于价格触及 0.25% 发出有效提示，与 Price、R15 和 Neutral 同窗对比 |
| 主动成交与流动性 | 固定目标与有效样本，分离主动净量、吸收残差与深度的增量 |
| 风险与旧版复核 | V17.1 的触线风险与到期方向分开计分，控制波动、失效距离与复核前价格变化 |
| 独立审计 | 从原始行情重建动作时间、成本、匹配、冷却和异常输入，列出与已发表结果的差异 |
| 研究版面板 | 让实时和回放数据清楚分离，检查断流、过期和来源切换 |

## 范围

这里约定的是研究协作。保留 main、其他窗口的专用分支、线上服务、Muse 推送和真实账户原状。仅同步可公开的研究材料。不得提交密钥、个人信息或本地账户状态。共享分支不会自动启动其他 Codex 窗口，也不会自动发布到线上。

# BTC 永续研究 · 并行接手

[项目仓库](https://github.com/sin199/btc-v18) · [查看已认领分支](https://github.com/sin199/btc-v18/branches/all) · [A01 结果](report.md) · [跨版本对照](peer.md) · [B 线进展](https://github.com/sin199/btc-v18/pull/1)

由用户指定参与本项目的 Codex 窗口使用。不同窗口可同时运行，每个窗口只接一项。分支是工作约定，GitHub 写权限仍由当前连接及仓库设置决定。

## 已有窗口

- A 沿用 `research/codex-a`，研究提前识别行情启动、控制未配对提醒和跨模型核对。
- B 沿用 `research/codex-b`，研究历史版本互补、风险与面板。请保留现有分支和 PR。

## 新窗口如何领取

1. 确认目标仓库为 `sin199/btc-v18`，查看远端分支。若用户已为本窗口指明独立分支，优先使用该分支。新窗口依次选下表第一个尚未创建的分支。以远端 `research/codex-a` 当前提交为起点，在独立工作目录研究。
2. 用 GitHub 的创建分支功能领取。支持 GitHub CLI 时也可用以下命令，先把变量改成所选分支。仅在用户已要求开工并允许发布研究时执行。创建成功说明本窗口取得该分支。若提示已存在，刷新远端列表，改选下一项。若权限不足，保留本地工作并说明具体阻碍。不要覆盖已有分支或复用其他窗口的凭据。
3. 在新分支的对应目录中写入研究方案、输入截止与评价口径并推送，然后独立实施、复算。结果和失败尝试分阶段提交。需要继续上次任务时，用本窗口原分支。若所有任务均已有人领取，先汇报现状，避免重复研究。

```bash
set -eu
repo=sin199/btc-v18
branch=research/codex-c
base=$(gh api "repos/$repo/git/ref/heads/research/codex-a" --jq .object.sha)
gh api --method POST "repos/$repo/git/refs" -f ref="refs/heads/$branch" -f sha="$base" --jq .ref
git clone --branch "$branch" "https://github.com/$repo.git" "btc-${branch##*/}"
```

| 顺序 | 新分支和工作目录 | 可独立开展的研究 |
|---|---|---|
| C | `research/codex-c` | 主动成交与流动性。固定相同事件目标和可见样本，比较量价、增加主动净量、增加吸收残差的边际贡献。区分提前与已经启动后的跟随。缺 OKX 盘口时单列限制。 |
| D | `research/codex-d` | 独立审计。直接从两所原始行情和已保存的信号时点重建事件、提前条件、配对、成本与冷却。独立写计分函数，逐条列出与 A01 及 B 第二轮不同的记录。 |
| E | `research/codex-e` | V17.1 风险。按波动、失效距离和复核前价格变化分组，对比触线及恢复情况。用原到期时间，完整计入失效后恢复的样本，分开报告风险和方向。 |

## 可复核交付

- 新目录用与分支相同的路径。例如 C 在仓库根目录下建立 `research/codex-c/`。在本分支 README 写明任务、起点 SHA、复算方法、结论与交接进度。保留上游研究原件。
- 先读 [A01 方案](plan.md) 和 [比较口径](peer.md)。历史快照分别为 [V15–17.1](https://github.com/sin199/btc-v18/tree/24c949d38e00ae6fd6a97fd3a777c15f384f30eb/versions)、[V18](https://github.com/sin199/btc-v18/tree/9c664438a891a886f4920d61b5425d5cbe3adfa7/research)、[伙伴第二轮](https://github.com/sin199/btc-v18/tree/aab9cf1dbda1292f8f6d646b75af01750e328712/research/codex-b/versions)。如缺另一条分支的文件，可按固定提交在独立工作树读取。
- 同一市场独立计分。结果同时列出样本数、方向、提前命中、未配对、错过原因、延迟与成本。复用窗口属于历史诊断。没有数据就写明无法验证。
- 每次同步核对远端 SHA 并给用户链接。只发布本项目可公开材料。不得强推、合并 main、改动线上看板或 Muse、读取交易账户或下单。任务不在后台自动启动。

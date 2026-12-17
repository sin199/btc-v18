# PR #1 · 交叉复核

对应伙伴提交 82c54b8。原报告 10 份表已重建且逐字节一致。这里保留上轮独立核验和对照，不重复计算为新增证据。

从仓库根目录运行，输出目录应尚未存在。依赖与 research/requirements.txt 一致。

```bash
(cd research/codex-b && python ../codex-a/prior/audit_codex_b.py ../../../audit)
for f in audit/*.csv; do cmp "$f" "research/codex-a/prior/$(basename "$f")" || exit 1; done
```

- overlap 按同一交易所、事件终点和方向对齐 V18 量价与伙伴 flow_event，extra、lost 分别表示替换后新增和丢失的事件。event_ids 列两版至少捕捉一方的终点和提前量。periods 为分段表现。side 的 −1、1、0 分别指下行、上行和合计。
- ablation 在 micro 同一有效样本上固定事件目标，逐步加入主动成交、吸收残差。下跌平均精确率 AP 在币安依次为 0.04543、0.05388、0.05436，OKX 为 0.04459、0.05459、0.05109。后两段增量不稳，AP 不能解释为本次信号成功率。方向与事件目标混用可能夸大主动成交本身的作用。
- 脚本重算全部 20,377 条记账行，含同一提醒的多窗口统计。每条净变动单位为 bp，未含资金费。用同一段复用历史，没有独立盲测。

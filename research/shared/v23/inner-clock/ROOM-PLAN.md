# LC10 补充核算 · 送达时有余量，到后来有没有可用行情？

看到[主结果](https://github.com/sin199/btc-v18/commit/ae0413d449404d5d4d8e2ca7bc9f9b2d56d46915)后追加。两档均 ready 的条数从 J 的 544 到 X 的 654，joint 却从 91 到 90。以下全部是历史机会诊断，不改预测、不调参、不替换主检验。

1. 在所有已测方案的锁定发送时点上，按 events.observe 还原同一时点**任一方向**是否有可能满足双档 use。把每个时点依次归入以下互斥组。两档至少一档不 ready 为 unavailable。其后任一档终价缺失或 first=−2 记 incomplete，任一档 first=−1 记 no_touch，任一档首次触上下两侧同分钟记 ambiguous。其余任一档 first<5 或 first=5 且该分钟首笔毫秒延迟小于入价首笔毫秒延迟记 too_soon。两档合格首触方向相反记 split。两档合格首触同向但任一档终点不支持该方向记 faded。其余为 potential，分别列向上与向下，按预测方向拆成 realized 和 missed。realized 必须等于主结果 joint。分组有优先级，不能解释为因果。
2. 到达时有余量可能只因更少触边。另对两档都 fresh 的时点去掉 inside 要求，其余标准不变。列 fresh_both、loose_potential、loose_realized，不能混入原 use。比较同一时点能提前抓到的上、下行次数和实际选择。不报告事后挑选的具体成交建议。
3. 输出 room.csv，每种方案一行，列 model,n,unavailable,incomplete,no_touch,ambiguous,too_soon,split,faded,potential,up,down,realized,up_hit,down_hit,missed,fresh_both,loose_potential,loose_realized。另输出 bounds.csv，列 model,ready,both,fast_only,slow_only,neither,best480,max70。只取两档都 ready 的同一批时点，保持原判向，套用 LC09 的任意事后删选上限。best480 是恰留 480 条的两档最小命中数的最大值，不足填 −1。max70 是两档命中率都达 70% 的最大可留数量。只约束各方案自身，不合并不同的时钟。
4. 独立程序从定价记录及首笔档案交叉验证，另用独立方法验算两表。两档联合命中的机会是事后路径性质，不是可事先识别的信号。

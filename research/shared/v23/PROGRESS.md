# V23 研究进度与原件索引

2026-12-24 接手时，共享分支停在 4e26466。另有 38 条 V23 专题分支。一条独立复核 D1 首批公开签发，其余 37 条按 Git 祖先关系连成一条线，合计新增 246 个提交，最后是 dec22a7。很多试验复用行情和候选时点，不能把分支数量当独立验证次数。[完整分支名、提交和入口](branches-20261224.csv)

## 直接看未来方向

[D4 四版本同刻核验](d4/stage/README.md)从北京时间 2026-12-25 20:30 开始，计划观察 14 日。登记 5432a04，权重和签发程序 151ed51，计分 6e96fa6。首批原件 e8da606，后续按[专用原件分支](https://github.com/sin199/btc-v18/tree/research/v23-d4-ledger-5432a04/research/shared/v23/d4/window)清单逐批保留。

2026-12-25 已完成三批 OKX 真实签发核验。先看[次日 48 组](paired/confirmation/README.md)和[离线对照表](paired/comparison/README.md)。D2 和 D3 的 60 分钟均未达到各自预先约定的改善条件。D3 的 30 分钟在较早的[206 组副批](paired/d3/README.md)对 137 组，次日对 19/48，优势未保持。早期主批和副批共用市场，逐段保留原始分母。

* [D1 与 D2 同刻前瞻](paired/README.md)按 OKX 实际签发毫秒和同一笔起点成交比较 30、45、60 分钟，结果另存。查看[原件分支](https://github.com/sin199/btc-v18/tree/research/v23-d2-ledger-118cb2b/research/shared/v23/paired/window)。
* [D1 旧原件审计](d1-audit/README.md)接自 09e4238，仅计算 12 月 21 日在 Git 上提前提交的两份，现已核完六个终点。两组高度重叠。
* [空头稳定性复核](https://github.com/sin199/btc-v18/tree/bfaaa867da6cd04e816fbbd700320722f1a7c697/research/shared/v23/short-stability)接自 dec22a7。主段 89 秒延迟时 307/509，15 秒时 295/509。收盘后计时与模拟收到后计时不同，这里用后者的 15 分钟方向。未达到原方案的升级条件。

## 历史专题按先后排列

以下链接固定在当时的提交上，保留原来的试验边界、失败结果和复算路径。上游大量文件留在原分支上，不需要把全部历史导入共享分支。

### 1 至 8 · 提前量与方向

核对启动前判断、等待确认和方向校准。增加等待会改变可捕捉的行情，分母不能直接沿用。

[复算基线](https://github.com/sin199/btc-v18/blob/48cef0859c346d0f00e30981d51dae55479ec4dd/research/shared/v23/foundation/README.md) · [分钟首触](https://github.com/sin199/btc-v18/blob/cdddc4c9f7fffd753667d9c4df911579e910aca7/research/shared/v23/minute/README.md) · [启动前方向](https://github.com/sin199/btc-v18/blob/b815b8af829e907ed4947d95b139228a4cb10dd6/research/shared/v23/advance/README.md) · [再等一根](https://github.com/sin199/btc-v18/blob/03f7571af446237390630cfa28d06f253fb7e9fe/research/shared/v23/confirm/README.md) · [现货与永续价差](https://github.com/sin199/btc-v18/blob/3cd6c579f8a504f83a55fc8014e48162ec74af1c/research/shared/v23/basis/README.md) · [多空校准](https://github.com/sin199/btc-v18/blob/d23ff3704ba540ec8b649bd26a1c4ad13f70168d/research/shared/v23/balance/README.md) · [三类预警](https://github.com/sin199/btc-v18/blob/669827e89f3b0196ec759e60613e79ceca0daef6/research/shared/v23/onset/README.md) · [启动时机](https://github.com/sin199/btc-v18/blob/ea12f5d1565f9d52acbb333ff1f86be7c7a8420b/research/shared/v23/timing/README.md)

### 9 至 15 · 成交流与标签

尝试主动量、突破路径和整波标签。分侧收益有时互相抵消。

[主动成交](https://github.com/sin199/btc-v18/blob/38e76347743de16013dfcd1798ab562c46ba5d85/research/shared/v23/flow/README.md) · [卖出吸收](https://github.com/sin199/btc-v18/blob/dc678f8514d0b369779e6d2d6e99c98f3fe10c19/research/shared/v23/hold/README.md) · [调训练比例](https://github.com/sin199/btc-v18/blob/f55f76b878afda54f6185f5995b772d6d5817cd5/research/shared/v23/skew/README.md) · [突破收回](https://github.com/sin199/btc-v18/blob/56c77de533f5568957e4b4d3235e0941d2314f9d/research/shared/v23/reclaim/README.md) · [漏报归因](https://github.com/sin199/btc-v18/blob/5bf9ec53fe25e2b62f35e14bdb4545f04522d3da/research/shared/v23/wave/README.md) · [首触时间训练](https://github.com/sin199/btc-v18/blob/d7f422eb896955f15b9475c32e9406adbd9aa927/research/shared/v23/lead/README.md) · [训练标签](https://github.com/sin199/btc-v18/blob/6575aa6c677b02ca4eb9cbcc8c54ab076dd13f54/research/shared/v23/labels-test/README.md)

### 16 至 22 · 延迟和减少提醒

比较不同收到时间、数量预算和跨市场同向。更少提醒不自动带来同批方向提升。

[送达后核价](https://github.com/sin199/btc-v18/blob/9e597ef5cae48d339a22ba735004046a126dc297/research/shared/v23/receipt-test/README.md) · [新增六天](https://github.com/sin199/btc-v18/blob/0adaacaeb24345ce5405e6966749621c47cee606/research/shared/v23/receipt-extension/README.md) · [延迟分解](https://github.com/sin199/btc-v18/blob/93fb6e635b85f31ea8b5805cbc8ae35f0dd2e1b0/research/shared/v23/delay-attribution/README.md) · [预期收益选时](https://github.com/sin199/btc-v18/blob/71326141d647b11ab11278eb3f57298142c4b4d4/research/shared/v23/payoff/README.md) · [严格筛选](https://github.com/sin199/btc-v18/blob/b268ce981b3d8cbdce69f4cb3c9bd2cc0abe9be1/research/shared/v23/precision/README.md) · [跨市场确认](https://github.com/sin199/btc-v18/blob/876862df37e2dec46d5c67451d8cc5878123ad5e/research/shared/v23/cross-confirm/README.md) · [减少提醒](https://github.com/sin199/btc-v18/blob/7a6c4a27446c0e5490b6e90e4bff7a8211a07682/research/shared/v23/breadth/README.md)

### 23 至 31 · 反转与关键价位

研究成交反应、前日高低点和第一段行情。多个方案改为只考察方向，仍未证明达到其设定的 70%。

[反转与回调](https://github.com/sin199/btc-v18/blob/00909771a05db9576d1a5d547a9f14f87bd72d3a/research/shared/v23/reversal/README.md) · [成交背离](https://github.com/sin199/btc-v18/blob/59c5ab91709eb9591abc441298016e4b30f43127/research/shared/v23/flow-response/README.md) · [前日极值](https://github.com/sin199/btc-v18/blob/76467971e2a26ecf73ddc675e405e829c404fd9a/research/shared/v23/first-approach/README.md) · [大错过滤](https://github.com/sin199/btc-v18/blob/653865f978989a5558912c3bce458f7ff5cc291c/research/shared/v23/approach-risk/README.md) · [启动与多空](https://github.com/sin199/btc-v18/blob/7dbc706e067cc962e7c57c9604096ce271a712e6/research/shared/v23/launch-mix/README.md) · [首分钟反应](https://github.com/sin199/btc-v18/blob/589222570234210077e109c17a0e2fc117c6270d/research/shared/v23/minute-reaction/README.md) · [突破与回落](https://github.com/sin199/btc-v18/blob/4b22c32ba235ba9b4ff3a6f8cd2614e1aa96fe81/research/shared/v23/level-path/README.md) · [极值复核](https://github.com/sin199/btc-v18/blob/2ddf508f623cd1e7ae301d58870fe24bb1d1dc98/research/shared/v23/final-reach/README.md) · [收到后的方向](https://github.com/sin199/btc-v18/blob/0d5d71d58dbcf8a3054ade00f101c064a6244ebc/research/shared/v23/first-leg/README.md)

### 32 至 37 · 每月约 20 条与短期准确率

在这一组中，F20 和量价对照 price20 都有 507 条，但正确数为 280 和 297。最后一轮改变了选中时点，换一个送达延迟后增量消失。

[持仓量选时](https://github.com/sin199/btc-v18/blob/ac6272537793b329172d3354e6ace47048984b6f/research/shared/v23/oi-selection/README.md) · [异合约与时钟](https://github.com/sin199/btc-v18/blob/cfa2428cdb7ce0b6742222dffe9d26c0b420c6a2/research/shared/v23/usdc-clock/README.md) · [月均 20 条](https://github.com/sin199/btc-v18/blob/2796a5fc69e33a6416606308fcc47493c527323b/research/shared/v23/frequency20/README.md) · [指数改判](https://github.com/sin199/btc-v18/blob/b82350b342a5d9367479b4d04f7551aab87e24f9/research/shared/v23/f20-direction/README.md) · [延续与反转](https://github.com/sin199/btc-v18/blob/680a492fa1e7c235fb72361489eb6ff2686109bb/research/shared/v23/dual-clock/README.md) · [空头稳定性](https://github.com/sin199/btc-v18/blob/dec22a77df5b45c9e531cf6c42a8aec36102ff73/research/shared/v23/short-stability/PLAN.md)

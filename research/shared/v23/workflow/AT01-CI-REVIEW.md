# AT01 首轮三平台 CI 自审及修复记录

[Draft PR #21](https://github.com/sin199/btc-v18/pull/21) · [运行 52922095079](https://github.com/sin199/btc-v18/actions/runs/52922095079)。初始实际候选 57abc5af093889fe2c6b4a6c58e11603de30213b，目标基线 e6a7c36d6f7478cc09b1c5f07e63934bf6458208。并发模拟盘六文件变化与本研究不重叠；组合本地测试 10/10、41/41，额外 test_paper.mjs 通过。

| 平台 | 实际首轮 CI |
|---|---|
| Linux | 10/10，41/41，8.72s；固定 LC03 锚验证通过 |
| macOS | 10/10，41/41，32.40s；固定 LC03 锚验证通过 |
| Windows | 9/10，41 tests 中 2 ERROR，90.23s；实际固定 LC03 锚验证通过 |

Windows 错误均发生于测试准备步骤 obj.unlink()，Git loose object 只读，WinError 5 Access is denied：test_missing_historical_blob_never_reanchors 和 test_missing_side_parent_history_fails_closed。保留首轮失败证据，未降低或跳过任何断言。仅在临时 Git 测试仓库将待模拟丢失的 object chmod(0o600) 后删除，依然验证缺对象必须失败关闭。生产 trust.py、原计分、冻结文件、锚和权限均不变。本地两个针对性补丁测试 2/2，继续等同一 Draft PR 更新后的真实三平台 CI。并发研究原件不修改，不合并或部署。

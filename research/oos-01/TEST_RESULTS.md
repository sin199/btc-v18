# OOS-01 审查测试记录
2026-12-18，隔离工作树，Python 3.12.16、Node 24.24.0、numpy 2.3.5、pandas 2.2.3、scipy 1.17.0、scikit-learn 1.8.0。未下载或评分真实12-15之后的市场数据；夹具仅用于代码回归。
| 核验 | 结果 |
|---|---|
| freeze.py | PASS 两所冻结银行逐元素、原 full/price 校准门槛误差 <1e-12；Neutral 各8628行历史校准 |
| test_oos.py | PASS 6 tests，11.333秒：成本、事件一对一、源哈希、完整附加特征每所3根与原 factors 一致、缺失输入、两所时间平移重放 |
| 重复重放 | PASS 两所输出逐字节相同 |
| verify.py | PASS 两所原 score.py 独立核验事件、匹配、方向、成本、V17.1 风险触线标签 |
| node tests/guards.mjs | PASS |
| node tests/test.mjs | PASS 两所各42对分数，最大误差 1.5321e-14 / 4.1078e-15 |
| node tests/tape.mjs | PASS 66462条 OKX 成交/12根回放 |
| node tests/review.mjs | PASS 144组合，拒绝错配归档 |
| python tools/panel.py --check | PASS |
| Python 编译 | PASS 所有新增 Python 文件 |
| 注册 / 真实采集 / 实际 OOS 性能 | 未执行；无结果 |
scikit-learn 的无正则化校准拟合发出参数兼容性 warning，未致测试失败。未运行全部原历史重训、浏览器 Playwright，亦未测试真实公开行情 API。时间平移夹具不构成事实性市场样本。
原 tracked 文件 git diff --exit-code HEAD 无变化，新增仅 research/oos-01/；未 git add/commit/push/merge。

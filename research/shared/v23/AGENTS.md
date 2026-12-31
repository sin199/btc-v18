# V23 模拟研究接手

继承根目录授权，各窗口都可接手。先看 [流程](workflow/README.md)、[目标](workflow/project-goals.md)、[原则](workflow/design-principles.md) 和 [验证方法](workflow/empirical-research.md)。先查已有问题和最近分支。能复算就先复算，重复历史不能宣称新盲测。

新想法先填流程里的任务卡，分开提交预案、实现与锁定预测、结果、独立复核。按当前研究问题选对应检查。改动 V23 后从仓库根目录运行 `python -B research/shared/v23/workflow/run.py`，并运行本实验的专用验证。固定时点、全量可定价、两档延迟的配对历史回放可按流程登记新案例。保留原失败和未开放封存，勿为让检查通过而删样、覆盖旧案例或改动原判分标准。

合入目标只用 `research/shared`。一个批次由一人核对准确版本，遇到并发更新重测。结果写明独立复核的实际范围、未运行项和远端 SHA。仅模拟，不动 main、线上服务、账户或下单。

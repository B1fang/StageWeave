# P3-C 首轮状态

## 已完成

- `taskbridge/rulebased.py`：EMAPredictor（完成事件 EMA）、JointPriority、ResourcePacking、DAGAwareScheduler、JointScheduler。
- EMA 只在 Task 成功回收后更新；初始预测只读取 P3-B 闭合历史。
- Dependency-aware priority 记录 System 剩余 MD、Future Scope 屏障、ETA 和理由。
- ResourcePacking 对 Ready 集合做多维 CPU/DCU/Memory 组合搜索，目标联合优先级与资源利用率，不是 FIFO First-Fit 包装。
- 每个 epoch 记录 DAG 版本、Ready、ETA、优先级理由、资源快照、选中/跳过及启动结果。
- 本地 **15 项测试全部通过**。
- 真实 Slurm Smoke Test `1163071` 通过：2 个真实 P3-A MD Task，2 个并发独立 Step，JointScheduler 274 个 epoch，Future Scope 正确保持 declared，两个 Task 均 succeeded。

## 当前边界

Smoke Test 只验证了联合策略的真实执行、资源打包和日志契约，还没有把完整 8×4 工作负载的 FIFO、ETA-LPT、DAG-aware、Joint 各跑三次，也没有完成 Offline-only/Online ETA 消融。完整矩阵将在 Smoke 通过后使用同一参考输入、Adapter、Runtime 和 2-DCU 单节点 Allocation 执行；本文件不把尚未运行的矩阵写成结果。

真实 Smoke 原始归档：[smoke_1163071.tar.gz](artifacts/smoke_1163071.tar.gz)，SHA256 `b3f489e3648fbf4531fdf06ec122414cf0f81dadd2730963a1821f8abfda1e77`。

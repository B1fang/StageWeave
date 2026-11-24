# Joint System 时间线审计

本审计只读取已完成的 FIFO/Joint epoch、lifecycle 和 Adapter 事件日志，没有修改算法。

## 结论

Joint 的主要问题发生在 **MD Scope 完成之前**：它把 MD Task 分散到不同 System，导致 System 0 的最后一个 MD 很晚才完成。随后又出现 **Adapter Select 顺序等待**：System 7 的 MD 早已完成，但 FP 注册仍必须等前面的 System Select 依次完成。最后才是 FP 注册后的资源等待。

| 阶段 | FIFO 三次均值 | Joint 三次均值 | 判断 |
|---|---:|---:|---|
| 最后 MD → FP 注册 | 10.76 s | 459.75 s | Joint 的主损失来自 MD 分散 + 顺序 Select 等待 |
| FP 注册 → FP 实际启动 | 0.61 s | 57.10 s | Joint 还存在资源打包/已有 MD 占用造成的等待 |

FIFO 中每个 System 的最后 MD 大约按 118、240、360…955 秒依次完成；对应 FP 注册约晚 10.8 秒，FP 启动再晚约 0.61 秒。

Joint 中三个重复呈现稳定模式：

- System 7 最后 MD 约 118 秒完成，但 FP 约 1025 秒才注册，Adapter 顺序等待约 **907 秒**。
- System 0 最后 MD 约 942–949 秒完成，FP 约 952–960 秒注册，Adapter 等待约 **10.5 秒**。
- System 0 的 FP 注册后仍等待约 **114 秒**才启动；System 7 注册后约 **0.85 秒**启动。

这说明问题顺序是：

1. Joint priority/packing 让 System 0 的 MD 成为拖尾，先造成科学屏障延迟。
2. DP-GEN Adapter 的 System 顺序 Select 让已完成的后续 System 不能提前注册 FP；这是科学控制顺序约束，不是 Runtime 资源问题。
3. FP 注册后，Joint 的资源打包还会让早注册的 FP 等待正在运行的 MD/资源组合释放。

因此不能只修 ResourcePacking。下一步应先在不改变 RNG/Select 顺序的前提下，审计和重新定义“避免 MD 屏障拖尾”的优先级；同时把 Select 顺序等待明确记录为控制依赖，而不是误判为 Slurm 资源等待。

原始机器可复核数据见 [P3C_JOINT_TIMELINE_AUDIT.json](P3C_JOINT_TIMELINE_AUDIT.json)。

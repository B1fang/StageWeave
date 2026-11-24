# P3-B 首轮调度策略实验

本目录在 P3-A 的 Adapter、DependencyManager 和 SlurmRuntime 之上增加 ETA Predictor 与 ETA-LPT，不修改 Manager 的依赖语义。运行先执行 8 System × 4 MD Task 的原生 DP-GEN 参考，再执行 FIFO 与 ETA-LPT 各 1 次；参考失败时策略比较不会开始。

`taskbridge/strategy.py` 从已闭合的 P3-A `task_summary.json` 离线加载按类型/资源/输入规模归一化的历史吞吐模型；任务启动前只读取静态输入特征，完成后才写入 `eta_errors.jsonl` 并更新后续预测。每次实验自己的未完成 Task 绝不会进入初始模型。`LPTScheduler` 只替换 Ready Task 排序，依赖、Scope、Select、RNG 和 FP 发布仍由原 Adapter 控制。

复现：

```bash
sbatch stageweave_p3b/scripts/session_b.sbatch
```

原始运行目录包含 `native_reference/`、`fifo_1..3/`、`lpt_1..3/`，每个目录保留 SQLite、Adapter 事件、调度事件、Step 元数据、ETA 误差、科学输出和 RNG。`verify_b.py` 必须在策略实验前确认参考存在，且最终逐次核对 32 份 MD、8 份 FP、标签、RNG、record、训练输入和 Scope。

本轮固定单节点 16 CPU / 40 GiB / 2 DCU；每个 MD 4 CPU/1 DCU，每个 CPU FP 4 CPU/0 DCU。报告将同时记录 Makespan、预测误差、冷启动、CPU/DCU 采样、FP 注册时间和调度控制开销，不预设 LPT 优于 FIFO。

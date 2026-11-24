# P3-A.5

P3-A.5 在 P3-A 执行闭环上增加 DynamicGraph 和 EventDrivenScheduler，不改变 DependencyManager 的既有 Task 状态协议或 FIFO 资源选择。Future Scope 只表达未来结构，必须由 Adapter 在科学依赖满足后展开并封闭。

本地验证：

```bash
PYTHONPATH=provisioning/site:. python3 -m unittest discover -s taskbridge/tests -v
```

真实回归使用：

```bash
sbatch scripts/session_a5.sbatch
```

`session_a5.sbatch` 运行 T1/T2/T3；最终严格验证使用 `scripts/verify_a5.sbatch`。本轮归档见 `artifacts/p3a5_run_1162830.tar.gz`。

# P3-A.5 Dynamic DAG Construction & Event-driven Scheduling

**结论：PASS。** 在不改变 P3-A FIFO 选择规则和 DP-GEN 科学控制顺序的情况下，已实现并验证 Eager Construction、Future Scope、Dynamic Expansion、事件合并唤醒和低频兜底 epoch。

## 机制

`taskbridge/dynamic.py` 增加 `DynamicGraph`：

- Adapter 可以提前注册已知 Task，Manager 仍保存真实 Task 节点和状态。
- `declare_future_scope()` 在 MD 生成时声明 FP 的预期结构，但不生成 FP Task，也不执行 Select。
- `expand_scope()` 只接受 Adapter 在 MD Scope 完成后发布的真实 Task，并原子写入成员/图版本/事件。
- `seal_scope()` 禁止未展开 Scope 直接完成；成员全部成功后才发布 `future_scope_completed`。
- 重复展开必须具有完全相同成员，否则拒绝；相同重放是幂等的。
- `snapshot()` 同时提供图版本、Task、Future Scope 和 Ready 队列。

`EventDrivenScheduler` 使用条件变量和按 `(kind, subject)` 合并的事件队列。每个 epoch 读取当前 Manager 状态并调用现有 FIFO Scheduler；慢的 Adapter 回调通过线程池执行，不持有调度锁；即使没有事件，`fallback_seconds` 也会触发兜底 epoch。P3-A.5 真实回归设为 0.5 秒兜底，事件 epoch 原始日志已保留。

## 本地验证

本地控制面测试从 P3-B 的 10 项增加到 **13 项全部通过**，新增覆盖：Future Scope 依赖门禁、重复扩展幂等、图版本不重复增长、事件合并、慢回调不阻塞调度 tick，以及无事件兜底 epoch。

## 真实 Slurm 回归

作业 `1162830`，节点 `f11r3n03`，16 CPU / 40 GiB / 2 DCU。T1/T2/T3 均通过原始 `accepted.json` 和后续独立 CPU Slurm 验收作业 `1162956` 的严格 `verify.py`：

- T1：1 个真实 MD Task，独立 Step `1162830.0`。
- T2：2 个 MD + 1 个 FP，Scope 完成后动态发布 FP，3 个独立 Step。
- T3：4 个 MD + 2 个 FP，6 个独立 Step；Future Scope 在 MD 阶段已声明，FP 仅在 Select 完成后展开。
- 总计 10 个 StageWeave Step，CPU affinity/GRES/cgroup 检查通过。
- 候选、FP 标签、训练输入、RNG、`record.dpgen` 与原生参考一致；两份 FP 标签坐标、能量、力和 virial 最大绝对差均为 0。
- T3 真实 MD/FP 计算重叠 **62.6803 s**。
- T1/T2/T3 的 event epoch 日志分别保留在各 case 的 `event_epochs.jsonl`；T3 记录了 187 个 epoch，包含事件唤醒和无事件兜底 epoch。

回归脚本最初漏带 `verify.py`，导致批处理收尾返回 2；这不是计算失败。补齐脚本后，独立 CPU Slurm 验证作业 `1162956` 返回 0，并输出 `P3A_VERDICT.json` 全部 PASS。该收尾缺陷已记录，未覆盖原始科学结果。

## 边界

当前 Future Scope 的科学依赖由 Adapter 声明和检查，通用 Manager 不理解 DP-GEN/RNG。事件驱动机制不改变 FIFO 选择、资源配额或 Slurm Runtime。线程池只隔离控制回调；科学 Select 的幂等和崩溃恢复仍不自动获得 exactly-once 保证。多控制器、多节点、跨进程恢复和其他 Workflow 尚未验证。

- [完整真实运行归档](artifacts/p3a5_run_1162830.tar.gz)，SHA256 `5992c8f28e92ea6420dacd38179e66ee2fb7fc60d15321b60f0b06380b9e6dbe`。
- [动态机制实现](../../taskbridge/dynamic.py)
- [动态机制测试](../../taskbridge/tests/test_dynamic.py)
- [P3-A.5 回归脚本](scripts/integration_a5.py)

# StageWeave Runtime Architecture

```text
DP-GEN Adapter (experiments/*/scripts, taskbridge/dpgen*.py)
    │ 捕获原生 Task → TaskSpec（填写 attrs: kind/work/cpus/dcus/group）
    │ 维护 Select、RNG、科学顺序；展开 Future Scope
    ▼
DependencyManager (core.py, SQLite)        DynamicGraph (dynamic.py)
    │ 依赖、Scope、状态、持久事件              │ Future Scope、DAG 版本
    └──────────────┬───────────────────────────┘
                   ▼
         Scheduler 引擎 (engine.py) ◄── EventDrivenScheduler 唤醒
           │  收集 → finish → 规划 → 预留 → begin → launch → 日志
           ├── Policy  (policy.py)   选择/排序 Ready Task      ← 可插拔
           ├── Ledger  (ledger.py)   资源记账与放置             ← 可插拔
           └── Runtime (slurm.py / multinode.py)
                 ├── Staging (staging.py) 文件契约              ← 可插拔
                 └── srun Job Step（单节点 / gang / 异构组件）
                   │ 完成事件
                   └──────────────▶ Manager ──▶ Adapter
```

## 插拔点

| 插拔点 | 接口 | 内置实现 |
|---|---|---|
| Policy | `plan(ready, ctx) -> Plan`；可选 `observe(task, actual_s, choice)` | `fifo`、`lpt`、`dag_priority`、`joint`（DAG 优先级 + 资源打包）、`RankedPolicy`（包装任意 `rank()` 对象） |
| Ledger | `request_total`、`reserve -> Reservation`、`release`、`free_total`、`snapshot`、`start_fields` | `PoolLedger`（单向量）、`NodeLedger`（每节点账本 + gang 放置 + 非均匀拆分） |
| Runtime | `launch(task, attempt, reservation.runtime_arg)`、`collect(handle, validate)` | `SlurmRuntime`、`MultiNodeSlurmRuntime`；GRES 名可配置 |
| Staging | `prepare(task, stage, work)`、`collect(task, work)` | `DispatcherStaging`、`NoStaging` |
| ETA 特征 | `features(task) -> {kind, cpus, dcus, work}` | `strategy.attrs_features`（默认）、`dpgen_policy.dpgen_features`（旧版推断） |

任意 Policy 都可以和任意 Ledger 组合；失败处理（`max_retries`）、启动异常回滚、日志字段对所有策略一致。`PolicyContext` 只提供通用信息：Task 行（id/scope/state/attempt）、Scope DAG（依赖、被依赖、状态）、聚合空闲/容量、`request_total`。

引擎分两阶段准入：先在同一个账本视图上试预留，确定本轮批次（可审计）；再逐个重新预留并启动。账本是确定性的，第二阶段与第一阶段结果一致。

## 边界

- `core.py` 只管理通用 Task 和 Scope，不解释 `attrs`、System、RNG、候选结构或 FP。
- `engine.py`、`policy.py`、`ledger.py`、`strategy.py` 不导入 DP-GEN 代码、不解析 Task ID（由 `test_engine.DecouplingTests` 守护）。
- `dpgen.py` 在捕获时调用 `dpgen_policy.dpgen_task_attrs` 填写 `attrs`，这是 DP-GEN 知识进入调度器的唯一通道。
- Adapter 的 Select、FP 发布、`post_fp`、`make_train` 和 `record.dpgen` 属于科学控制面，通过 Manager 的完成事件推进，不能下沉到 Scheduler。
- `NodeLedger` 的非均匀拆分以整 rank 为单位，每个组件至少一个 rank；内存按 CPU 份额设下限（避免 Slurm 把 `--mem=0` 解释为整节点内存）。

## 已知未解耦部分

- `execution.py` 仍包含 DP-GEN LAMMPS restart 模板的解析（`_restart_body`）。
- `Resources` 的加速器字段仍叫 `dcus`（语义上是“该分配 GRES 类型的设备数”，GRES 名已可配置）。

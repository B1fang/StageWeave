# StageWeave Runtime Architecture

```text
DP-GEN Adapter (experiments/*/scripts, taskbridge/adapters/dpgen/)
    │ 捕获原生 Task → TaskSpec（填写 attrs: kind/work/cpus/dcus/group）
    │ 维护 Select、RNG、科学顺序；展开 Future Scope
    ▼
DependencyManager (state/manager.py)       DynamicGraph (state/graph.py)
    │ 依赖、Scope、状态、持久事件              │ Future Scope、DAG 版本
    └──────────────┬───────────────────────────┘
                   ▼
         Scheduler 引擎 (scheduling/engine.py) ◄── EventDrivenScheduler (scheduling/events.py)
           │  收集 → finish → 规划 → 预留 → begin → launch → 日志
           ├── Policy  (scheduling/policy.py)   选择/排序 Ready Task      ← 可插拔
           ├── Ledger  (scheduling/ledger.py + placement.py) 资源记账与放置 ← 可插拔
           └── Runtime (runtime/slurm.py / runtime/multinode.py)
                 ├── Staging (runtime/staging.py) 文件契约      ← 可插拔
                 └── srun Job Step（单节点 / gang / 异构组件）
                   │ 完成事件
                   └──────────────▶ Manager ──▶ Adapter
```

## 设计前提：独占节点的私有资源池

StageWeave 面向独占分配的整节点：分配到的节点构成私有资源池，账本假定没有其他用户占用这些资源，调度器在池内尽量做到最优。
`AllocationResources` 会检测分配是否独占：Slurm 的 `OverSubscribe=NO`，且每个节点分配到的 CPU 等于 `CPUTot`。检测结果写入 `allocation_resources.json`；传入 `require_exclusive=True`（实验驱动里设 `SW_REQUIRE_EXCLUSIVE=1`）时，分配不独占或无法确认就直接拒绝运行。
外部租户造成的干扰不在设计范围内。P7 实测共享节点上同一 FP 最多慢 1.7 倍，这类数据不能用于性能结论。我们自己的任务在同一节点上相互干扰（内存带宽、NUMA）则在范围内。

## 插拔点

| 插拔点 | 接口 | 内置实现 |
|---|---|---|
| Policy | `plan(ready, ctx) -> Plan`；可选 `observe(task, actual_s, choice)` | `fifo`、`lpt`、`dag_priority`、`joint`（DAG 优先级 + 资源打包）、`RankedPolicy`（包装任意 `rank()` 对象） |
| Ledger | `request_total`、`reserve -> Reservation`、`release`、`free_total`、`snapshot`、`start_fields` | `PoolLedger`（单向量）、`NodeLedger`（每节点账本 + gang 放置 + 非均匀拆分） |
| Runtime | `launch(task, attempt, reservation.runtime_arg)`、`collect(handle, validate)` | `SlurmRuntime`、`MultiNodeSlurmRuntime`；GRES 名可配置 |
| 放置策略 | `strategy(candidates, ctx) -> (combo, allocation)`；`ctx` 含 task、空闲/容量、运行中 Task 的放置（`register_placement`） | `best_fit`（默认，打包）、`spread`（均衡负载） |
| Staging | `prepare(task, stage, work)`、`collect(task, work)`（Runtime 必填） | `runtime.staging.NoStaging`；`adapters.dpdispatcher.DispatcherStaging` |
| 仿真 | `Scheduler(clock=...)` + 仿真 Runtime | `simulation.SimRuntime`（固定耗时）、`simulation.RateSimRuntime`（按同时运行任务计算减速，处理器共享） |
| ETA 特征 / 历史 | `features(task)`、`history(row) -> ({kind, cpus, dcus, work}, seconds)` | 通用：`attrs_features`、`history_features`；DP-GEN：`dpgen_features`、`dpgen_history_features` |
| 启动计划 | `task.contract['execution']`：`status`、`launcher`、`payload`、可选 `conditional`（按标记文件选 payload） | 通用解析 `runtime.launch.analyze_command`；DP-GEN restart 模板 `adapters.dpgen.analyze_dpgen_command` |

任意 Policy 都可以和任意 Ledger 组合；失败处理（`max_retries`）、启动异常回滚、日志字段对所有策略一致。`PolicyContext` 只提供通用信息：Task 行（id/scope/state/attempt）、Scope DAG（依赖、被依赖、状态）、聚合空闲/容量、`request_total`。

引擎分两阶段准入：先在同一个账本视图上试预留，确定本轮批次（可审计）；再逐个重新预留并启动。账本是确定性的，第二阶段与第一阶段结果一致。

## 边界

- 分层：`model` ← `state` / `runtime` / `scheduling` ← `adapters` ← `legacy`；`state`、`runtime`、`scheduling` 互不导入。
- 通用层（`model`、`state`、`runtime`、`scheduling`）不导入 DP-GEN/DPDispatcher，代码中不出现它们的词汇（资源字典键、文件契约键、restart、relayout 开关等），`scheduling` 不解析 Task ID。以上由 `tests/test_layering.py` 守护。
- 应用知识进入调度器只有两条通道：`TaskSpec.attrs`（策略和 ETA 可读）和 `TaskSpec` 的显式拓扑字段（`nodes`、`ranks_per_node`、`relayout`、`placement_policy` 等，放置求解可读）。`task.contract` 对 `state`/`scheduling` 不透明；Runtime 只读其中的启动计划 `execution`，其余交给 staging 插件。
- `adapters/dpdispatcher/`：DPDispatcher 资源字典 → 拓扑字段与预算检查；共享文件系统文件契约（`DispatcherStaging`）。
- `adapters/dpgen/`：原生 Task 捕获、restart 模板 → `conditional` 启动计划、`attrs`、旧版 Joint 规则与特征推断、科学 RNG 绑定。
- Adapter 的 Select、FP 发布、`post_fp`、`make_train` 和 `record.dpgen` 属于科学控制面，通过 Manager 的完成事件推进，不能下沉到 Scheduler。
- `NodeLedger` 的非均匀拆分以整 rank 为单位，每个组件至少一个 rank；内存按 CPU 份额设下限（避免 Slurm 把 `--mem=0` 解释为整节点内存）。

## 顺序无关约定

调度器可以任意重排 Ready Task（LPT、Joint、relayout 都会改变完成顺序）。它之所以可以这样做，是因为 **Adapter 保证科学决策与完成顺序无关**。这是应用一侧的责任，核心层不检查也无法检查。DP-GEN Adapter 的做法是：每个科学边界（train、md、按 System 的 select）使用从逻辑身份派生的独立 RNG 流（`adapters/scientific_rng.py`），只绑定到 DP-GEN 模块内部（`adapters/dpgen/rng.py`），不消耗也不依赖进程全局 `random`/`numpy`。

`tests/test_dpgen_order_invariance.py` 用真实 DP-GEN `make_fp` 和 P2 fixture 验证：System 的 Select 顺序反转、全局 RNG 处于不同状态时，候选结构和 FP 输入哈希都不变，并且与归档的 P5-F 结果一致。去掉 RNG 绑定后该测试会失败。

除 RNG 外，DP-GEN 还有依赖目录顺序的决策：`make_train` 用未排序的 `glob` 收集上一轮标签数据，目录顺序随 FP 完成顺序变化。`adapters/dpgen/determinism.bind_sorted_glob` 在每个控制操作中让 DP-GEN 内部的 `glob` 返回排序结果。

对照基准（Controlled Baseline）必须做出与 Adapter 相同的科学决策：原生 DPDispatcher 执行每个 Task，但 Select 也按 System 逐个使用各自的流（P6 `run_native`）。

多轮验证：P6 Job `1376489` 用两轮完整迭代比较 Controlled Baseline 与 fifo、joint（两种不同完成顺序），训练输入、LAMMPS 输入、候选、FP 输入、`record.dpgen` 逐字节一致，标签差为 0，两轮结束时进程全局 RNG 状态（含 index）也相同。覆盖范围：2 轮、toy 规模、LAMMPS + ABACUS 分支；更多轮次、其他引擎分支未覆盖。接入新应用时，必须为它提供同等的顺序无关保证和测试。

## 已知未解耦部分

- `Resources` 的加速器字段仍叫 `dcus`（语义是“该分配 GRES 类型的设备数”，GRES 名已可配置）。
- 旧模块路径（`taskbridge.slurm` 等）经 `legacy/` 保留历史默认值：DPDispatcher staging、DP-GEN ETA 推断、E3 嵌套包装检查。只供已归档脚本使用。

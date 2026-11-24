# StageWeave

StageWeave 是运行在固定 Slurm Allocation 内的多 Task 科学计算 Workflow 调度器原型，以 DP-GEN（Train → MD → Select → FP）为代表应用。调度策略可插拔，调度核心与应用解耦：应用知识只经由 Adapter 和 `TaskSpec.attrs` 进入调度器。

先看 [仓库指南](docs/REPOSITORY_GUIDE.md)，再看 [运行时架构](docs/ARCHITECTURE.md)。

## 目录

```text
StageWeave/
├── taskbridge/      唯一的核心实现（引擎、策略、资源账本、Runtime、DP-GEN Adapter 边界）
│   └── tests/       本地控制面与 Runtime 回归
├── docs/            架构、仓库指南、集群运维记录
├── experiments/     各阶段 Adapter、提交脚本、报告与证据
│   ├── p0_platform/ 平台可行性：preflight、GPU 闭环、P0/P1 报告
│   ├── p2/          E1/E2/E3 资源画像与跨 Stage 原型
│   ├── p3a/ p3a5/   真实 Slurm 接管；DynamicGraph 与事件驱动
│   ├── p3b/ p3c/    ETA-LPT；DAG/Resource/Joint 规则与平局修复
│   ├── p4/          4-DCU 整轮迭代；resource_audit/ 资源与扩展性审计
│   ├── p5/          多节点账本、跨节点 MPI、P5-E 双节点 DP-GEN 闭环
│   └── p6/          异构负载 + 跨节点 MPI FP（进行中）
└── provisioning/    本地依赖与镜像（不入库，见 .gitignore）
```

## 核心模块

| 文件 | 职责 |
|---|---|
| `taskbridge/core.py` | `TaskSpec`（含应用属性 `attrs`）、`DependencyManager`、Scope、持久事件 |
| `taskbridge/engine.py` | 唯一的调度引擎：收集 → 完成 → 规划 → 预留 → 启动 → 日志；失败重试与回滚 |
| `taskbridge/policy.py` | 可插拔策略与注册表：`fifo`、`lpt`、`dag_priority`、`joint` |
| `taskbridge/ledger.py` | 可插拔资源账本：`PoolLedger`（单节点）、`NodeLedger`（多节点 gang 放置） |
| `taskbridge/strategy.py` | 与应用无关的 ETA 预测（特征来自 `attrs`） |
| `taskbridge/staging.py` | 可插拔文件搬运；`DispatcherStaging` 实现 DPDispatcher 契约 |
| `taskbridge/slurm.py`、`multinode.py` | 单节点 / 多节点 Slurm Job-Step Runtime，节点资源求解 |
| `taskbridge/dynamic.py` | `DynamicGraph`、Future Scope、`EventDrivenScheduler` |
| `taskbridge/execution.py`、`payload.py` | Launcher 拓扑解析，payload 原样执行 |
| `taskbridge/dpgen.py`、`dpgen_policy.py`、`dpgen_rng.py` | DP-GEN Adapter 边界：Task 捕获、`attrs` 填充、旧版 Joint 规则、科学 RNG |

`FIFOScheduler`、`LPTScheduler`、`JointScheduler`、`DAGAwareScheduler`、`NodeAwareScheduler` 仍可导入，它们是“引擎 + 账本 + 策略”的兼容组合，旧阶段脚本无需修改。

## 本地验证

```bash
PYTHONPATH=provisioning/site:. python3 -m unittest discover -s taskbridge/tests -v
```

真实 Slurm 作业的入口、环境变量和远端路径写在对应阶段的 README 与 `scripts/*.sbatch` 中。不要从归档快照或结果目录反向寻找当前实现。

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

## 核心代码分层

```text
taskbridge/
├── model/        纯数据：TaskSpec（含应用属性 attrs）、Resources、NodeCapacity / PlacementRequest / Placement
├── state/        持久状态：DependencyManager（Task/Scope/事件，SQLite）、DynamicGraph（Future Scope）
├── runtime/      执行：SlurmRuntime、MultiNodeSlurmRuntime、AllocationResources（分配发现）、
│                 staging（文件契约）、launch（launcher 拓扑解析）、payload、LocalRuntime
├── scheduling/   决策：engine（唯一调度引擎）、policy（策略与注册表）、ledger（资源账本）、
│                 placement（节点放置求解）、eta（ETA 预测）、events（事件驱动循环）
├── adapters/     应用：scientific_rng（通用）；dpdispatcher/（资源字典翻译、文件契约 staging）；
│                 dpgen/（capture、restart 模板 launch、attrs 与旧版 Joint 规则、rng、rngtrace）
├── legacy/       旧调度器类名（FIFOScheduler 等）与旧模块路径别名（taskbridge.slurm 等）
└── tests/
```

依赖方向：`model` ← `state` / `runtime` / `scheduling` ← `adapters` ← `legacy`。`state`、`runtime`、`scheduling` 三者互不导入；应用知识（包括 DPDispatcher 的资源和文件契约）只出现在 `adapters/`，经 `TaskSpec.attrs` 和显式拓扑字段进入调度器。`tests/test_layering.py` 检查依赖方向和应用词汇；调度器可以重排任务的前提是 Adapter 保证科学结果与顺序无关，见 [ARCHITECTURE](docs/ARCHITECTURE.md#顺序无关约定)。

内置策略：`fifo`、`lpt`、`dag_priority`、`joint`（DAG 优先级 + 资源打包），通过 `scheduling.make_policy(name)` 选择，用 `register_policy` 扩展。任意策略都可以和 `PoolLedger`（单节点）或 `NodeLedger`（多节点 gang 放置、非均匀拆分）组合。

旧的平铺路径（`taskbridge.core`、`taskbridge.slurm`、`taskbridge.multinode`、`taskbridge.rulebased` 等）仍然可以导入，由 `legacy/` 转发到新位置，已归档的实验脚本无需修改；新代码请使用分层路径。

## 本地验证

```bash
PYTHONPATH=provisioning/site:. python3 -m unittest discover -s taskbridge/tests -v
```

真实 Slurm 作业的入口、环境变量和远端路径写在对应阶段的 README 与 `scripts/*.sbatch` 中。不要从归档快照或结果目录反向寻找当前实现。

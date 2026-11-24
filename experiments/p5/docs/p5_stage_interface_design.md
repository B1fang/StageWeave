# P5.2 三阶段执行接口冻结设计

本文件冻结 DP-GEN 0.14.0 的 Train、Model Deviation、FP 三类任务进入
StageWeave Adapter 的最小接口。本轮只完成设计和证据整理，不修改
Adapter、Scheduler 或 Runtime。

## 1. 设计边界

DP-GEN 的 `make_submission()` 是本设计的输入边界。它把以下内容交给
DPDispatcher：

- `commands`：每个 DPDispatcher Task 的完整命令字符串；
- `work_path` 与 `run_tasks`：任务目录和目录名；
- `forward_common_files`、`forward_files`、`backward_files`：文件契约；
- Stage/Submission 级的 `machine`、`resources`、`group_size`。

DPDispatcher Task 没有一个由 DP-GEN 自动填充的“科学程序 MPI rank”字段。
因此 Adapter 必须把 Stage/Job 资源预算和 Task 执行拓扑分开保存：

```text
stage_budget  !=  task_request  !=  execution_topology
```

`group_size` 只表示一个 Job 打包多少个 DPDispatcher Task，`para_deg` 只
表示 Job 内同时运行多少个 Task；二者都不能被解释成 MPI rank。完整的
上层审计见 [p5_dpgen_task_boundary_audit.md](p5_dpgen_task_boundary_audit.md)
和 [p5_execution_semantics_audit.md](p5_execution_semantics_audit.md)。

## 2. 统一 TaskSpec

三类任务使用同一个结构。阶段差异只体现在 `execution` 和
`placement` 的值，不在 Core 中增加应用分支。

```yaml
task_id: iter0.md.task.000.000000
stage: model_devi

scientific:
  original_command: <DP-GEN 生成的完整 Task.command>
  workdir: iter.000000/01.model_devi/task.000.000000
  io:
    forward_common: [graph.000.pb, graph.001.pb]
    forward: [conf.lmp, input.lammps]
    backward: [model_devi.log, model_devi.out, traj]
  atomic: true

execution:
  mode: mpi | direct | serial_sequence
  launcher: srun | mpirun | direct | unknown
  total_processes: 4
  total_ranks: 4                 # direct/serial 任务为 1；MPI 任务必填
  cpus_per_rank: 2
  omp_threads: null
  dcus_per_rank: 0
  payload: <去掉外层受控 launcher 后的科学 payload>
  restart: <分支条件和两个 payload，不能只保留一个布尔值>

placement:
  min_nodes: 2
  max_nodes: 2
  allow_cross_node: true
  fixed_world_size: true
  rank_distribution: fixed | flexible | single_node

resource_context:
  stage_budget: <原始 Resources 原样保存>
  group_size: 1
  para_deg: 1
  task_request_source: command | application_profile | explicit_user_contract

validation:
  status: resolved | original_only | rejected
  template: dpgen_train_serial_v1 | dpgen_lammps_restart_v1 | dpgen_abacus_direct_v1
  evidence: [源码行号或运行证据路径]
  unresolved: []
```

约束如下：

1. `total_ranks` 只有来自显式 launcher、应用日志或冻结的应用配置时才可
   使用；不能从 `cpu_per_node`、`group_size` 或 `para_deg` 推断。
2. `task_request` 是 Scheduler 预留的真实 Task 需求；`stage_budget` 只
   用于一致性校验和审计。
3. 对 `group_size > 1` 的 Submission，不能把整份 Stage 预算复制给每个
   Task。每个 Task 必须有独立的请求，或整个 Submission 被标记为
   `original_only`。
4. `scientific.original_command`、WorkDir、I/O、环境变量、容器入口、
   Restart/Freeze 顺序必须保留。Runtime 只允许在已经解析并验证过的模板
   上重建一次 Job Step。

## 3. Train / DeePMD

### 3.1 最小规范化用户输入

DP-GEN 配置层使用：

```yaml
train_command: dp
train_backend: pytorch       # 由 jdata 选择，DP-GEN 自动追加 --pt
train_resources:
  number_node: 1
  cpu_per_node: 8
  gpu_per_node: 1
  memory_size: 20
train_group_size: 1
```

`dp` 是环境中的可执行入口；在曙光已验证包装环境中，它等价于
`python3 -m deepmd`。这里不在用户命令中写 `srun`、`torchrun` 或
`mpirun`。如果部署使用容器，容器入口属于环境/Runtime 配置，不能改变
DP-GEN 生成的科学命令。

### 3.2 DP-GEN 生成的真实命令结构

`run_train_dp()` 从 `mdata["train_command"]` 读取入口并追加 backend flag
（`run.py:1563-1568`），然后在 `run.py:1604-1609` 构造 checkpoint 分支：

```sh
/bin/sh -c '{ if [ ! -f model.ckpt.pt ]; then
  dp --pt train input.json;
else
  dp --pt train input.json --restart model.ckpt;
fi }'
```

对非 `pt2` 模型，DP-GEN 随后把 Freeze（以及可选 Compress）作为同一
Submission 的后续 command（`run.py:1625-1638`）。`Dispatcher.make_submission()`
以 `&&` 连接 `commands`，因此本例完整 Task.command 为：

```sh
/bin/sh -c '{ if [ ! -f model.ckpt.pt ]; then dp --pt train input.json; \
else dp --pt train input.json --restart model.ckpt; fi }' \
&& dp --pt freeze
```

实际环境若用 `python3 -m deepmd --pt` 或容器脚本替代 `dp`，Adapter 必须
保存捕获到的原始入口，不得自行改写成另一个入口。训练任务的
`forward_files` 包含 `input.json`、训练数据及可选初始模型；
`backward_files` 包含 `lcurve.out`、`train.log`、checkpoint、frozen model
等（`run.py:1655-1738`）。训练完成后 `post_train()` 将 frozen model
整理成 `graph.*`，这构成 MD 的释放条件。

### 3.3 Train TaskSpec

```yaml
stage: train
execution:
  mode: serial_sequence
  launcher: direct
  total_processes: 1
  total_ranks: 1
  cpus_per_rank: 8              # 当前 P5 校准的保守预留契约
  omp_threads: 1                # 当前已验证环境变量；不是 CPU 预留量
  dcus_per_rank: 1              # DCU DeePMD 配置；CPU 训练时为 0
  payload: [train_branch, freeze]
placement:
  min_nodes: 1
  max_nodes: 1
  allow_cross_node: false
  fixed_world_size: true
  rank_distribution: single_node
validation:
  status: resolved
  template: dpgen_train_serial_v1
```

这里的 1 个 trainer 是命令、`NUM_WORKERS=0`、无 `torchrun/mpirun` 和
DeePMD 入口行为共同支持的结论；历史 P5-E 没有完整 PID 树，因此不能把
容器辅助进程数量也宣称为科学进程数量。`cpus_per_rank: 8` 是资源预留
契约，`omp_threads: 1` 是当前运行设置，二者不能混为一谈。

Train 是单节点原子 Task。多个 Train Task 可以共置，但必须按每个 Task
明确的 CPU、内存和 DCU 请求做准入。Checkpoint、Freeze 和导出不能被
Scheduler 拆成独立科学 Task。

## 4. Model Deviation / LAMMPS

### 4.1 最小规范化用户输入

```yaml
model_devi_command: >-
  srun -N 2 -n 4 -c 2 --mpi=pmix
  singularity exec /apps/lammps.sif lmp
model_devi_resources:
  number_node: 2
  cpu_per_node: 8
  gpu_per_node: 0
  group_size: 1
  para_deg: 1
```

这里由用户明确声明 4 个 MPI rank、每 rank 2 CPU、2 个节点以及容器和
可执行文件。DP-GEN 不会从 Resources 自动添加 launcher。

### 4.2 DP-GEN 真实 Task.command

`run_md_model_devi()` 在 `run.py:3096-3101` 读取用户命令；没有 nbeads
时在 `run.py:3133-3141` 添加 Restart 判断：

```sh
/bin/bash -c '{ if [ ! -f dpgen.restart.10000 ]; then
  srun -N 2 -n 4 -c 2 --mpi=pmix singularity exec /apps/lammps.sif lmp \
    -i input.lammps -v restart 0;
else
  srun -N 2 -n 4 -c 2 --mpi=pmix singularity exec /apps/lammps.sif lmp \
    -i input.lammps -v restart 1;
fi }'
```

WorkDir 是 `iter.<iter>/01.model_devi/task.*`；DP-GEN 传递
`conf.lmp`、`input.lammps`，并回收 `model_devi.log`、`model_devi.out`、
`traj`（`run.py:3143-3163`）。若使用 nbeads 或 GROMACS/AMBER，命令
结构不同，第一版 Adapter 不应误判为这个模板。

### 4.3 MD TaskSpec

```yaml
stage: model_devi
execution:
  mode: mpi
  launcher: srun
  total_processes: 4
  total_ranks: 4
  cpus_per_rank: 2
  omp_threads: null
  dcus_per_rank: 0
  payload: singularity exec /apps/lammps.sif lmp ...
  restart:
    marker: dpgen.restart.10000
    branches: [restart=0, restart=1]
placement:
  min_nodes: 2
  max_nodes: 2
  allow_cross_node: true
  fixed_world_size: true
  rank_distribution: flexible
resource_context:
  stage_budget: {number_node: 2, cpu_per_node: 8, gpu_per_node: 0}
validation:
  status: resolved
  template: dpgen_lammps_restart_v1
```

Scheduler 只能在每个节点满足 `2 ranks × 2 CPU = 4 CPU/node` 且总 DCU、
内存满足约束时选择放置。Runtime 必须在 Forward 文件 staging 完成后的
正确 WorkDir 中判断 marker，并只启动一个 MPI Job Step；不能把原始
`srun` 外面再套一层 `srun`。Adapter 解析失败、分支拓扑不一致、出现
第二个 launcher 时，状态为 `original_only` 或拒绝自动 Rank Placement，
不能回退到 rank=1 的默认值。

历史 P5-E 的 MD 是单 rank LAMMPS，不能证明上面的 4-rank 科学等价性；
这个 TaskSpec 只有在独立的 4-rank LAMMPS 回归通过后才可用于多节点实验。

## 5. FP / ABACUS

DP-GEN 的 ABACUS 分支在 `run.py:5272-5293` 准备 `INPUT`、`STRU`、
`pporb`（按需要加 `KPT`），回收 `output`、`OUT.ABACUS`，随后把用户
`mdata["fp_command"]` 原样放入 `make_submission()`（`run.py:5166-5225`）。
DP-GEN 不为 ABACUS 自动添加 launcher 或设备参数；设备模式来自
`INPUT`/构建的可执行文件和用户环境。

### 5.1 CPU ABACUS

规范化用户输入：

```yaml
fp_style: abacus
fp_command: /apps/abacus/abacus_pw_serial
user_fp_params:
  device: cpu
fp_resources:
  number_node: 1
  cpu_per_node: 1
  gpu_per_node: 0
  group_size: 1
  para_deg: 1
```

最终 Task.command 是单条直接命令：

```sh
/apps/abacus/abacus_pw_serial
```

TaskSpec：

```yaml
stage: fp
execution:
  mode: direct
  launcher: direct
  total_processes: 1
  total_ranks: 1
  cpus_per_rank: 1
  omp_threads: 1
  dcus_per_rank: 0
placement:
  min_nodes: 1
  max_nodes: 1
  allow_cross_node: false
  fixed_world_size: true
  rank_distribution: single_node
validation:
  status: resolved
  template: dpgen_abacus_direct_v1_cpu
```

P5-E 证据确认该构建为 `ENABLE_MPI=OFF`、`USE_OPENMP=OFF`，日志为
`This is SERIES version` 和 `RUNNING WITH DEVICE: CPU`，监控到一个求解器
进程、一个逻辑 CPU 亲和性，`OMP_NUM_THREADS=1`。这些是已验证的 CPU
profile；内存值必须由实际输入规模校准，不能把 Stage 的 `memory_size`
直接复制成每个 Task 的内存需求。

### 5.2 DCU ABACUS

规范化用户输入必须换成已验证的 DCU 可执行文件/构建：

```yaml
fp_style: abacus
fp_command: /apps/abacus/abacus_pw_dcu
user_fp_params:
  device: gpu
```

Task.command 仍是一条直接命令；设备选择由该 ABACUS 构建及其 INPUT/环境
完成，不由 Adapter 猜测 CUDA/DCU launcher：

```yaml
stage: fp
execution:
  mode: direct
  launcher: direct
  total_processes: 1
  total_ranks: 1
  cpus_per_rank: <需标定>
  omp_threads: <需显式配置并验证>
  dcus_per_rank: 1
placement:
  min_nodes: 1
  max_nodes: 1
  allow_cross_node: false
  fixed_world_size: true
  rank_distribution: single_node
validation:
  status: original_only
  template: dpgen_abacus_direct_v1_dcu
```

已有 P2/native 日志确认 ABACUS 的设备行是 `GPU / BW`，但 P5-E 接管路径
实际运行的是 CPU 构建；尚没有完整的 DCU FP 进程、CPU affinity、设备
环境和线程计数证据。因此 DCU profile 在专门的 smoke test 记录这些信息
前不能标记为 `resolved`，也不能据 CPU 数量猜 MPI rank 或线程数。

## 6. Adapter/Core/Runtime 职责

**Adapter**：识别三个冻结模板，解析显式 launcher/rank/CPU，保存原始
命令、分支、WorkDir 和 I/O，补充经过验证的 Train/ABACUS 应用 profile，
校验 Task request 与 Stage budget 的兼容性。

**Scheduler**：只读取 TaskSpec，执行资源准入、单节点或跨节点放置、
MPI World 的合法分布选择；禁止解析科学命令字符串。

**Runtime**：完成 staging，在 staged WorkDir 中执行 Restart 判断；按
TaskSpec 发起一次 Job Step，设置 CPU、内存、DCU、rank 分布和环境；回收
Backward files 并按 DP-GEN 契约处理退出状态。

## 7. P5.3 开始前的准入条件

接口现在可以冻结为三个模板：

1. `dpgen_train_serial_v1`：单节点、串行 train+freeze 原子 Task；
2. `dpgen_lammps_restart_v1`：显式 `srun`、固定 MPI world、Restart 分支；
3. `dpgen_abacus_direct_v1_cpu/dcu`：单进程直接 ABACUS，CPU/DCU 采用不同
   profile。

仍需在实现前补齐的运行证据只有三项：Train 的完整运行时 PID/world-size
采样、4-rank LAMMPS 科学等价性、ABACUS DCU 的进程/线程/设备采样。它们
不会阻止先实现解析和拒绝策略，但在证据到位前不能启用相应的自动 Rank
Placement 或将 CPU/DCU 性能混为一谈。


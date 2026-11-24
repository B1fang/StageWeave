# DP-GEN / DPDispatcher MPI Rank 溯源审计

审计对象：DP-GEN 0.14.0、DPDispatcher 1.1.0 当前部署源码；具体运行实例 P5-E Allocation **1188637**，包含 StageWeave 捕获的 2 Train、4 MD、2 FP。审计只读源码、配置和已完成作业证据；没有提交新作业，没有修改 Scheduler、Adapter 或 Runtime。

## 结论

1. **目前不存在由 DP-GEN Adapter 提取出的通用、可信的科学程序 MPI rank 字段。** 捕获器只复制 Task.command、文件契约及 submission 层资源；`ranks_per_node=1` 是 TaskSpec 默认值。
2. **当前这组任务没有被发现丢失一个原本由 Slurm Backend 自动插入的 MPI launcher。** 实际机器配置是 `Shell/LocalContext`。参考执行依靠 P0 包装脚本中的 `srun -N1 -n1 -c8` 创建 Step；DPDispatcher 没有为它生成 Slurm SBATCH 请求。不能把此参考称为“DPDispatcher Slurm Backend”。
3. 当前 Slurm Backend 的 `number_node → #SBATCH --nodes`、`cpu_per_node → #SBATCH --ntasks-per-node` 是 **Job 资源/Slurm task 配置**，**不会自动给每条 Task.command 加 srun/mpirun/torchrun**。因此不能由 cpu_per_node 推断科学 Task 的 MPI rank 数。
4. 真实程序：4 个 MD 的 LAMMPS 日志全部确认 communicator 大小为 1；两个 FP 是串行 ABACUS（MPI OFF），采样仅一个求解器进程；Train 是命令链和源码支持的单 trainer 路径，没有完整 PID 树实测，不能把其整个容器进程数宣称为 1。
5. **P5-E 有独立的资源契约错误：账本 8 CPU、实际 Step 1 CPU。** 并非 rank=8 丢失为 rank=1；原始参考本来就是一个 Slurm task、8 CPU/task，而 StageWeave 变成一个 Slurm task、1 CPU/task。历史单节点 Runtime 用 `--ntasks=1 --cpus-per-task=resources.cpus`，与新多节点 fallback 不同。

## 1. 源码和版本可信性

远端 `/public/home/scnethpc26111/stageweave-p0-20261116/cpu_runtime_v2.tar.gz` 的 metadata 为 dpgen 0.14.0 / dpdispatcher 1.1.0。`cpu_env.sh` 将其解包至 `/tmp/sw_p0_$SLURM_JOB_ID/site`，实际控制进程从该环境运行。

已将归档内以下源码 SHA256 与本地 provisioning/site 对照，完全一致：

| 文件 | SHA256 |
|---|---|
| dpgen/generator/run.py | a4c322638e977816a461741921f1e28b249cf7ef3a0efdeb8d9aaa7158b78fe7 |
| dpdispatcher/submission.py | 05e7a2e4974ed17810e276fee407e48ceb4f5490f9be12da68506588e208b947 |
| dpdispatcher/machine.py | 9136676fce30b62bd5cdb90cc1b03390a081b91174e0c39b145b2e58e2a86089 |
| dpdispatcher/machines/slurm.py | 2fa7515d1739c3a861ff0f0a082384bf596f7723c5a96a05c224c9935643bd8f |
| dpdispatcher/machines/shell.py | c83bbf398ebab538a8d86c3670a5fda5f3e2b610d12b81d510d9e015d014518b |

作业自身 `runtime_versions.json` 的 DP-GEN SHA 与上表一致，capture 的 check_version 也约束 run.py / submission.py。结论针对这些部署文件，不把版本标签当作未修改官方发布源码的保证。当前源码快照 SHA 见 [source_hashes.json](source_hashes.json)；远端包装脚本副本保存在 evidence 下。远端当前文件可能晚于历史运行，实际启动参数以该次 transfer.json 和 accounting 为准。

## 2. DP-GEN 怎样构建资源与命令

`dpgen/remote/decide_machine.py:4 convert_mdata()` 将 `mdata[stage].machine/resources/command` 展平为 `stage_machine/stage_resources/stage_command`，并读取 group_size。这里没有推导 MPI rank。

| Stage | 原生调用链及行号（run.py） | Task.command 构成 |
|---|---|---|
| Train | run_train:1494 → run_train_dp:1502 → make_submission:1751 | `train_command` 加 backend flag（本次 --pt），构造 checkpoint/restart shell 分支，再拼 freeze；本次 pth 在同一个 Task 内串行 train / freeze |
| MD | run_model_devi:3266 → run_md_model_devi → make_submission:3250 | `model_devi_command` 加 `-i input.lammps -v restart 0/1`，封装为 bash 条件分支 |
| FP | run_fp:5233 → ABACUS 分支 → run_fp_inner:5156 → make_submission:5217 | 使用 `fp_command`，本次无额外 MPI launcher；ABACUS forward/backward 文件表由 DP-GEN 设置 |

`dpgen/dispatcher/Dispatcher.py:9 make_submission()` 对每次提交执行：

- `Machine.load_from_dict(mdata_machine)`；`Resources.load_from_dict(mdata_resources)`。
- `command = '&&'.join(commands)`，每个 run_task 建一个 DPDispatcher Task。
- **Resources 属于 Submission/生成的 Job，DPDispatcher Task 自身没有标准 per-task MPI rank 字段。**
- `Task.command` 是用户/配置提供的 shell 命令，可以含 launcher，也可以是指向 launcher 的脚本；DP-GEN 不将 CPU 数自动变成 `mpirun -np`。

本次 Train 每个模型对应一个 Task；MD 每条轨迹一个 Task；FP 每个候选结构一个 Task。`group_size=1`、`para_deg=1` 并不意味着 MPI rank=1，只描述 Job 打包和 Job 内科学命令并发。

## 3. DPDispatcher Slurm Backend 的真实行为

`dpdispatcher/machines/slurm.py:46 gen_script_header()`：

| 输入字段 | 实际生成 |
|---|---|
| number_node | `#SBATCH --nodes N` |
| cpu_per_node | `#SBATCH --ntasks-per-node C` |
| gpu_per_node > 0 | 默认 `#SBATCH --gres=gpu:G`；DCU 需要 custom_gpu_line/自定义指令 |
| queue_name | `#SBATCH --partition ...` |
| custom_flags | 由 Machine 原样加入自定义 SBATCH 行 |
| memory_size | 此 Slurm 默认 header 没有直接映射；值存入 kwargs 不等于已申请内存 |

没有默认生成 `--cpus-per-task=cpu_per_node`；没有在每个科学命令前自动插入 `srun`。离线直接调用 header renderer 的例子：number_node=2、cpu_per_node=8、gpu_per_node=1 得到 nodes=2、ntasks-per-node=8、gres=gpu:1。它表示申请拓扑，而不是已经运行了 16 个科学进程。

`Slurm.do_submit()` 用 `sbatch --parsable` 提交脚本。`Machine.gen_script_command():543` 在对应 Task 目录运行原有 command、做日志重定向及完成标记；`gen_script_wait():611` 用 para_deg 插入 wait。真实 MPI world 是否展开仍取决于 command、包装脚本或其他应用 launcher。`mpirun` 没写 -np 时也可能读取已有 Slurm allocation；这需要审计具体命令和环境，不能仅看 TaskSpec。

`group_size`：一个 Job 打包的 DPDispatcher Task 数；`para_deg`：一个 Job 同时运行几条 Task.command；二者均不是单个程序 rank 数。P5 参考日志里的 Shell job_id 是后台 PID，不是新 Slurm 作业 ID。

## 4. Shell/LocalContext 和捕获边界

参考真实链路：

```text
DP-GEN make_submission → Shell + LocalContext
 → nohup bash <job>.sub（DPDispatcher Shell 的后台 PID）
 → Task.command 指向 P0 bin/train、model_devi 或 fp
 → 包装脚本 srun -N1 -n1 -c8 --mpi=none --mem=20G --gres=dcu:1
 → Singularity exec --cleanenv → inside_stage_exec.sh → 科学程序
```

`LocalContext` 处理本地执行和 staging，不决定 rank；`Shell.do_submit():44` 使用 nohup bash，而不是 sbatch。包裹脚本显式为一个 Slurm task 分配 8 CPU。

StageWeave 链路：

```text
DP-GEN make_submission → capture_tasks 原样捕获 command + contract
 → 压制 Submission.run_submission，保留 generate_jobs 控制副作用
 → NodeAwareScheduler 资源回调 → MultiNodeSlurmRuntime
 → srun --nodes=1 --ntasks-per-node=1 --cpus-per-task=1 --mpi=none
 → 容器 → task_exec_p4.sh → 科学程序
```

实验 prepare() 已把原生 command 改为不含 srun 的容器内 payload，避免嵌套 Step。这是实验接入层改写，capture 本身没有自动剥离 launcher。因捕获不调用 `Machine.gen_script()`，Submission/Job 层处理也不随 Task.command 自动执行：SBATCH header、module/source、DPDISPATCHER_* 环境变量、prepend/append、自定义 GPU 映射及 para_deg 控制均需要由新执行路径显式实现/替代。虽然其原始字段部分保存在 contract 中，目前 Runtime 并不通用地消费这些字段。

因此回答“是否丢失原本由 Slurm Backend 处理的信息”必须区分：

- **这一运行不是 Slurm Backend 输入，所以不能声称丢了它隐式生成的 MPI ranks；没有这类证据。**
- **通用捕获机制确实绕过后端 Job 脚本，不能把只复制 Task.command 当成完整后端语义。**
- 已证实的 CPU 丢配来自 fallback `PlacementRequest(1, Resources(8,...))` 保持 cpus_per_rank=1，而 Runtime 按此构造 -c1。Slurm accounting 也确认了实际分配。

## 5. 逐 Task 结果

所有 Task 的原始配置：number_node=1、cpu_per_node=8、memory_size=20、group_size=1、para_deg=1。Train/MD gpu_per_node=1；FP gpu_per_node=0。全部原始机器配置为 Shell/LocalContext。StageWeave 资源回调却为本次所有 Task（包括 CPU FP）预留 8 CPU/20480 MiB/1 DCU。

| Task ID | 节点 | 实际 Step 启动拓扑 | 科学进程 / MPI 证据 |
|---|---|---|---|
| iter0.train.000 | f13r2n20 | 1 Slurm task × 1 CPU | 命令串行启动一个 PyTorch trainer 和后续 freeze；无全进程树实测，无 MPI launcher |
| iter0.train.001 | f13r3n01 | 1 Slurm task × 1 CPU | 同上，独立模型；不是两个模型共同组成 MPI world |
| iter0.md.task.000.000000 | f13r2n20 | 1 Slurm task × 1 CPU | 日志 `1 MPI tasks`、`1 by 1 by 1 MPI processor grid` |
| iter0.md.task.000.000001 | f13r3n01 | 1 Slurm task × 1 CPU | 同上 |
| iter0.md.task.001.000000 | f13r2n20 | 1 Slurm task × 1 CPU | 同上 |
| iter0.md.task.001.000001 | f13r3n01 | 1 Slurm task × 1 CPU | 同上 |
| iter0.fp.task.000.000000 | f13r2n20 | 1 Slurm task × 1 CPU | MPI OFF；7 次采样均一个求解器 PID（2397819）；监控父 PID=2397790 |
| iter0.fp.task.001.000000 | f13r2n20 | 1 Slurm task × 1 CPU | MPI OFF；7 次采样均一个求解器 PID（2397912）；监控父 PID=2397883 |

所有实际 Step 都是 --mpi=none、--mem=20480M、--gres=dcu:1。这里的 --mpi=none 表示 Slurm MPI 插件选择，不能单独证明应用不使用 MPI；MD rank=1 的结论来自 LAMMPS 自己的日志。

### 最终科学命令与间接启动

全量不缩写的每条 captured command 和实际 srun argv、资源、输出验证、进程证据，逐一保存在 [task_rank_provenance.json](task_rank_provenance.json)。相同阶段的具体 payload 如下，外围 shell checkpoint/restart 分支保留在该 JSON 中。

**Train**：

```bash
python3 -m deepmd --pt train input.json
# 已有 model.ckpt.pt 时用 --restart model.ckpt
python3 -m deepmd --pt freeze -c model.ckpt.pt -o frozen_model.pth
```

由 `srun → Singularity → bash task_exec_p4.sh train` 调用；task_exec 包装器会检查 frozen_model.pth，DP-GEN 的后续 freeze 命令可以再次调用此幂等包装器。未发现 torchrun、mpirun 或二次 srun。vendor_env.sh 显式 NUM_WORKERS=0、OMP/BLAS=1；DeePMD 日志确认 PyTorch、cuda:0、visible GPUs=1。镜像的 DeePMD PyTorch 入口仅当 LOCAL_RANK 被设置时初始化 DDP，没有发现入口自动 spawn 多个训练 rank 的路径。**单 trainer 由命令和源码推断；没有 Train 的 PID 树/运行时 world_size 采样，因此不宣称观察到了全部 OS 进程数。**

**MD**：

```bash
exec "$SW_GPU_STAGE/prefix/bin/lmp" -v restart 0 -in input.lammps
```

由 `srun → Singularity → bash task_exec_p4.sh md → exec lmp` 启动，无额外 launcher。包装器当前固定 restart=0 并忽略 DP-GEN 传入的 restart 参数；本次是初始无 checkpoint 路径，不影响本轮 rank 判定，但不能据此宣称恢复路径完整支持。四条轨迹各一个 communicator world size=1；它们不是一个四 rank Task。

**FP**：

```bash
exec python3 /public/home/scnethpc26111/stageweave_p2/scripts/monitor_run.py \
  fp_cpu "$SW_GPU_STAGE/abacus_build/abacus_pw_serial"
```

monitor_run.py 用一次 subprocess.Popen 执行该二进制，不创建 MPI world。构建 CMakeCache 为 ENABLE_MPI=OFF、USE_OPENMP=OFF；日志明确 `This is SERIES version`、`RUNNING WITH DEVICE : CPU`。DSIZE/GSIZE=1 是程序串行配置，不把 DRANK=1 当成零基 MPI rank ID。监控进程、容器辅助进程不计入求解器 MPI rank 数；采样不能排除采样间隙的短暂辅助进程。

### 参考与 StageWeave 不完全对齐

accounting_before_exit.txt 中参考 Steps .0–.9 各 cpu=8；StageWeave Steps .10–.17 各 cpu=1。FP monitor 的 affinity=[112]（一个逻辑 CPU）与此一致。原生 Train 可能分别为 train/freeze 创建 Step；一个 DPDispatcher Task 不保证对应一个 Slurm Step。

此外，参考 FP command 指向 P0 bin/fp → inside_stage_exec.sh fp，StageWeave FP 指向 task_exec_p4.sh fp_cpu。参考 ABACUS 日志显示 GPU；StageWeave 显示 CPU。原始配置中的 gpu_per_node=0 也没有阻止参考包装器申请 dcu:1。**所以这次 reference 不能作为 CPU/DCU 执行后端、CPU 配额完全一致的性能对照。**标签数值接近不能代替资源公平性验证。

## 6. 概念和边界

| 名称 | 当前含义 | 能否直接得 MPI rank |
|---|---|---|
| DPDispatcher Task | 一个目录及一条可能很复杂的 shell 命令 | 不能；可能启动一个程序，也可能多个串行/并行程序 |
| DPDispatcher Job | 打包一组 Task，拥有 Submission Resources | 不能；group_size / para_deg 不是 rank |
| Slurm task | Step 中的一份启动进程槽位，-n 指定数量 | 只有在 launcher/应用映射明确时才与 rank 一一对应 |
| CPU per task | 一份 Slurm task 可用的 CPU 配额 | 不是 MPI rank；8 CPU/task 可以仍只有一个 rank |
| MPI rank | 某个 MPI communicator 内的进程编号 | 看实际 MPI launcher、MPI_Comm_size 或程序日志 |
| DDP worker/rank | PyTorch 分布式训练进程 | 不等同于 MPI rank；本次无 torchrun/DDP 展开证据 |

源码中的 nodes/ranks_per_node 默认值不能当作经过科学程序确认的拓扑。手工构造的 P5-D 跨节点 LAMMPS Task 有显式 MPI 拓扑，是另一条验收路径，不能用于证明 DP-GEN Adapter 已自动捕获 MPI ranks。

## 7. 审计复现与限制

本目录 evidence.tgz 保存本次作业的 transfer、step_spec、srun 日志、科学程序日志、FP 进程采样和 Slurm accounting；wrappers.tgz 保存相关远端脚本与捕获文件。只读取已完成作业，未复跑科学计算。报告不修复上述缺口，也不把进程数未知的情形补写为 cpu_per_node。

本轮证据足以确认 MD/FP 进程模型、真实 launcher 链和 P5 CPU 配额错误。它不足以恢复 Train 在每一时刻的完整 OS 进程树，也不足以证明任意未来 MPI/DDP 应用的 rank 布局。后续应将资源预算、应用并行拓扑和后端启动契约分别显式描述，再做运行时验证；本报告不执行该改造。

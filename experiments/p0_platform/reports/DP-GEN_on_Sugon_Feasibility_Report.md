# DP-GEN on Sugon Feasibility Report

验证日期：2026-11-16 至 2026-11-17。**P0/P1 准入及全 DCU 最小闭环验证已完成。**范围：DP-GEN 调度研究 P0/P1 可行性；小型真实计算与调度验证，不验收势函数精度或性能模型。

## 当前结论

**P0 已通过，所定义的两项 P1 已通过。** 已在固定 Slurm Allocation 内运行真实的 DP-GEN → DPDispatcher → DeePMD / LAMMPS DeepMD → ABACUS 闭环，并将新标注数据投入下一轮训练；CPU 训练与 DCU 计算可以隔离并发。2026-11-17 在 Allocation **1145823 / f11r2n20** 完成 **DCU DeePMD 训练 → LAMMPS DeepMD 探索 → ABACUS GPU 标注 → 新数据回流并再次 DCU 训练**，判据 passed=true。当前证据足以支持搭建研究原型，尚不等于可投入大规模生产或性能研究已完成。

## 准入结果

| 等级 / 能力 | 结果 | 实测证据与边界 |
| --- | --- | --- |
| P0：Slurm、Python、任务启动及 CPU 资源隔离 | PASS | 1135760：两个 Step 重叠约 8 秒，CPU [32,33] / [34,35]，独立 cgroup 路径；实际测试为正常任务隔离，未测试恶意越界 |
| P0：DeePMD 训练和推理 | PASS（CPU） | DeePMD 3.1.2，以两个真实 ABACUS Si2 标注帧训练 20 步、冻结、推理能量/力/virial 有限；推理最终成功证据在 006c |
| P0：LAMMPS DeepMD 接口 | PASS（CPU） | 新离线 LAMMPS wheel 2025.7.22.2.0 配合匹配 DeepMD 插件，执行真实模型偏差探索；旧集群 HIP LAMMPS 不具备该接口 |
| P0：实际 FP 求解器 | PASS | 公共 Singularity 镜像内 ABACUS 3.9.0.2，Si2 种子及探索帧的真实 SCF 收敛，返回能量/力 |
| P1：CPU/DCU 同节点并发 | PASS | 1135892：CPU DeePMD 训练与 HIP LAMMPS 的 lj/cut 计算同时成功，任务窗口重叠 6.418785268 秒，CPU [48,49] / [50,51] |
| P1：小规模 DP-GEN 完整迭代 | PASS | 1135892：迭代 0 的阶段 0–8 全部完成，回收 1 帧，并完成迭代 1 的阶段 0–2，下一轮输入包含新标注数据 |
| DCU / MPI / 运行库 | 基础能力 PASS | BW/gfx936 的 HIP kernel 结果 42；单节点两 Rank MPI_Allreduce 正确；CPU Step 枚举 0 张、DCU Step 枚举 1 张设备 |
| DeePMD DCU 训练 / 推理 | PASS（Python PyTorch 后端） | 1145704 / f11r2n19：BW/gfx936、海光 Torch 2.9.0、HIP 6.3.26024，训练 20 步、冻结成功，两帧推理参数位于 cuda:0，能量/力/virial 有限，设备内存分配 67,121,664 bytes |
| 全 DCU DP-GEN 最小闭环 | PASS | 1145823：DCU train / LAMMPS DeepMD / ABACUS FP / 新数据再训练；kernel 计数与四个训练日志均通过，判据 passed=true |

CPU/DCU 共置中的 DCU 势为 **lj/cut**，不作为 DeepMD GPU 算例。共置验证了任务时间重叠和资源划分，没有测量 GPU kernel 级时间重叠、吞吐提升或干扰模型。MPI 仅测试单节点，未测试跨节点通信。

## 环境与实际修复

入口 zz-login01；Slurm 24.05.8；分区 hx1hdnormal01；节点 128 CPU、GRES dcu:Hygon:8。主验证节点 f11r2n19，Allocation **1135892**：4 CPU、12GB、1 DCU，运行 25:31，最终 COMPLETED / 0:0，已主动释放。DTK 26.04、GCC 12.2、OpenMPI 4.1.8 工具链可用。默认 Python 3.12.6 缺少控制层和计算依赖，已在独立用户目录准备离线运行包。

| 问题 | 已执行的处理 | 是否需要管理员 |
| --- | --- | --- |
| Step 继承全部内存导致第二个 Step 串行 | 每个 srun 同时指定 --exclusive --exact、CPU 和 --mem；复测通过 | 否 |
| 默认 OpenMPI 启动 MPI_Init 失败 | 该工具链显式 --mpi=pmix；两 Rank 复测通过 | 否 |
| 分区拒绝纯 CPU Allocation | Allocation 申请至少 1 DCU；其中 CPU Step 使用 --gres=none | 当前政策限制，实验仍可实现 |
| DP-GEN / DeePMD / LAMMPS Python 环境缺失 | 用户目录离线准备 DP-GEN 0.14.0、DPDispatcher 1.1.0、DeePMD 3.1.2 及匹配接口 | 否 |
| DP-GEN 0.13 与 DeepMD 3 不匹配 | 升级 DP-GEN 0.14.0 并跑通实际闭环 | 否 |
| 默认 PATH 找不到 FP 求解器 | 使用平台已有 ABACUS 镜像及其 SG15 Si 赝势 | 否 |
| 计算节点 PyPI DNS 失败 | 实际使用离线包；在节点 /tmp 暂存运行环境 | 否 |
| 旧 SQLite Python DB-API 不支持 SQLAlchemy 所需 deterministic 参数 | 项目级 pysqlite3-binary 兼容层加新版 SQLite；独立推理复测成功 | 否 |
| 共享存储解包及跨节点文件名缓存延迟 | 运行环境放节点 /tmp；队列文件在计算节点侧提交可见名称 | 否 |
| CUDA wheel 不能用于海光 DCU | 海光 DTK/PyTorch 镜像配合宿主机 HYHAL，使用 Singularity 默认设备挂载、保留 Slurm 掩码后，DeePMD DCU 训练及推理通过 | 尚无必须由管理员修改的证据 |

未修改系统、驱动、集群 Slurm 配置、公共镜像或 Perfbench。没有使用 Docker 或 root。CPU LAMMPS wheel 携带的 MPICH 与集群 OpenMPI 是不同运行栈，不可混用 MPI ABI。CPU wheel 中为装载依赖提供的 CUDA runtime 不构成 DCU 支持。

## 真实最小闭环

DPDispatcher 使用 Shell / LocalContext，在同一已有 Allocation 内通过 srun 启动任务，不为每个计算另提交 sbatch。运行两模型训练 → LAMMPS DeepMD 探索 10 个 MD 步 → 产生 3 个候选 → 选取第 5 步几何 → ABACUS 标注 → 回收 1 帧 → 下一轮两模型训练。

`workflow_verdict.json` 为 passed=true；`record.dpgen` 记录 (0,0)–(0,8)、(1,0)–(1,2)。下一轮 training systems 同时包含初始数据和 `../data.iters/iter.000000/02.fp/data.000`，因此不是只生成目录或跳过 FP 的模拟运行。

种子 Si2 的两次 SCF 能量为 -197.48065137 / -197.48065289 eV。设置 30 Ry、Gamma、SCF 阈值 1e-6；训练 20 步。这些参数仅用于链路验收，不代表收敛的物理精度或可用势函数。DP-GEN 默认清理了探索原始 traj，归档中相应 conf.dump 符号链接目标不再存在；所选 POSCAR、STRU、SCF 输出及 model_devi.out 仍保留。

## 证据与复现入口

- [登录节点完整环境](20261116T063044Z_environment.txt)、[缺口汇总](20261116T063044Z_summary.txt)、[工具链补充](loaded_stack_inventory.txt)。
- [最初计算节点验证及修复](compute/COMPUTE_VALIDATION.md)。
- [完整闭环判据](full_validation/minimal_case/workflow_verdict.json)、[迭代记录](full_validation/minimal_case/record.dpgen)。
- [共置判据](full_validation/session_1135892/results/004_train_colocate/colocation_verdict.json)、[最终 CPU 推理](full_validation/session_1135892/results/006c_inference_backend/inference.log)。
- [主 Allocation 最终记账](full_validation/final_accounting.txt)：既包含成功，也包含定位过程中失败的 Step；不以 Allocation 总返回值掩盖单项失败。
- 完整归档 `full_validation/full_validation_1135892.tar.gz`，SHA256：`3e04eab5697bb5bd7c1305ea336da0bde1fc7b9dd14ac96b5315fb8755aab58d`。

复现脚本在工作区 `preflight/`、`validation_tasks/`；已执行版本及 source.sha256 也保留在证据归档中。持久 CPU 离线包在远端 `/public/home/scnethpc26111/stageweave-p0-20261116/cpu_runtime_v2.tar.gz`，SHA256 `2b9929bdb499e7b784c3444101c867756e8e989523449700793eaec38a6d2916`。新 Allocation 应将该包解压至 `/tmp/sw_p0_${SLURM_JOB_ID}/site` 再 source runtime_env.sh；共享目录中中止解包的 cpu_runtime 残留已按用户要求清理；应使用上述完整归档。首次准备流程及后续修改保留在任务脚本和日志中，尚未整理为一键生产安装器。

## 2026-11-16 暂停时的历史检查点

以下为暂停当时的历史记录，已由下述 2026-11-17 成功复测更新。按用户要求停止时，DCU 补充测试 1136729、1136786、1136829、1136893、1136930、1136968 均未取得 DeePMD DCU 通过结果。已完成镜像上传及计算节点完整 SHA256 校验；已尝试库路径补齐、设备节点透传、宿主机 HYHAL 只读挂载、保留 Slurm 设备掩码及 DTK 对照。最后对照中容器 HIP 返回 100 / 0 设备；镜像 DTK 路径另有 /dev/urandom 打开失败，宿主机 DTK 路径另有 libmsgpackc.so.2 缺失。尚未判明根因，不将这些现象推断为必须修改管理员配置。已有 CPU 完整闭环及调度共置通过结果有效；不能声称 DP-GEN 的 DCU 计算链路已打通。后续尝试原始日志仍在远端本次项目目录的 vendor_job_*、vendor_matrix_* 下，未继续执行归档或新测试。

## 2026-11-17 DCU 补充验收

作业 **1145704** 在 f11r2n19 完成：原生 HIP 枚举、容器 PyTorch 双精度张量运算、DeePMD 20 步训练、TorchScript 冻结和两帧推理。最终设备为 `cuda:0`（HIP 使用 PyTorch cuda API 命名），`deepmd_dcu_verdict.json` 为 passed=true。模型精度仍不作为准入标准。训练计算设备和 `Enable custom OP: False` 均见 train.log。

关键修正是**移除手工对 /dev/kfd、/dev/mkfd、/dev/dri 的显式绑定，使用运行时默认 /dev 挂载**。1145658 中，显式设备绑定时 Singularity 与 Apptainer 均出现 EACCES；1145679 去掉该绑定后，默认 Singularity 和 --userns 两种模式都通过 HIP 和 Torch 实算。正常挂载下，Slurm cgroup 仍阻止访问未分配的卡，未修改设备权限或绕过资源分配。同时只读挂载宿主机 `/opt/hyhal`、绑定项目可写 hylog 目录，并在 Step 内把 Slurm 实际设备掩码传入 cleanenv 容器。

没有启动 Docker、使用 root 或修改系统。镜像来自公开海光 OCI 仓库，在本地用户态转换为 gzip SquashFS；镜像 tag 提及 2.9.1，但实际 Torch 为 2.9.0，HIP 6.3.26024，架构 BW/gfx936。DeePMD 原版源码关闭不匹配的自定义扩展后使用纯 PyTorch 路径；当时尚未验证 C++ / LAMMPS DCU 接口；该接口现已在下述 1145823 闭环中通过，模型压缩仍未验收。

持久文件已在远端本次项目目录准备好：`vendor_hygon.sqsh`、`vendor_python.tar.gz`、`vendor_env.sh`、`vendor_gpu_probe.sbatch` 与两个验证 Python 脚本。计算节点不需要联网；在该目录运行 `sbatch vendor_gpu_probe.sbatch` 可复现此 DCU 最小训练／推理测试。脚本在节点 /tmp 暂存环境和镜像、校验 SHA256；输入读取 minimal_case/initial 的真实 FP 数据。每个作业保留实际使用的脚本副本与哈希。

本地证据位于 [DCU 复测目录](dcu_backend/resume_20261117/)，包含三个诊断／验收作业的输入输出、模型和最终 Slurm 记账。完整归档 `dcu_validation_20261117.tar.gz` SHA256：`34817506aad9fa485f5dd82fc6a3425c8a79942352444dd5f06936c1be0de822`。镜像及依赖来源见 [provenance.json](dcu_backend/provenance.json)。

因此，这套环境已具备固定 Allocation 内真实异构 Task 的 Sub-Scheduler 研究基础，以及完整 CPU DP-GEN 闭环和独立 DCU DeepMD 训练／推理能力。后续 1145823 已补齐并验证同一 DP-GEN 迭代中的 DCU DeepMD / LAMMPS / FP 链路；性能干扰模型、跨节点扩展及势函数精度仍不在已通过结论内。

## 2026-11-17 全 DCU 最小闭环：PASS

固定 Allocation **1145823**，节点 **f11r2n20**，8 CPU / 24GB / 1 DCU。DP-GEN 0.14.0、DPDispatcher 1.1.0 通过 Shell/LocalContext 调用 allocation 内的 srun；单张卡的计算 Step 按资源排队，无嵌套 sbatch。控制层运行于 CPU，三个主要计算阶段使用 DCU，并不表示每条指令均在 GPU 上执行。

- DeePMD 3.1.2 / 海光 Torch 2.9.0：迭代 0、1 各两个模型，均记录 cuda:0，20 步训练和冻结成功。
- LAMMPS stable_29Aug2024_update2 + 匹配 Torch ABI 的 DeepMD C++/PyTorch 插件：两模型加载至 gpu 0，10 步 MD。实际闭环成功 HIP kernel launch 计数 2579 + 48；独立接口验证的 PyTorch profiler 还记录了 2204 个 GPU kernel 事件。
- ABACUS v3.9.0，USE_ROCM=ON、PW、serial：SCF 收敛，GPU / BW，实际闭环成功 HIP kernel launch 计数 4944 + 1158。
- 产生 3 个候选、回收 1 个新标注帧，下一轮训练系统包含 data.iters/iter.000000/02.fp/data.000。record.dpgen 覆盖 (0,0)–(0,8)、(1,0)–(1,2)。

ABACUS 源码仅在本次副本将 C++11 改为 C++14 以匹配 rocPRIM，补丁与构建日志保留。LAMMPS 自动插件路径使用 prefix/lib/deepmd_lmp。DeepMD 自定义算子为 CPU 构建，模型 forward 的 Torch GPU 张量和 HIP kernel 已实测；未声称构建了原生 DeepMD HIP 自定义核或测试模型压缩。ABACUS 为单进程 GPU 算例，未验收 MPI GPU 扩展。

成功与失败的诊断均保留：004 构建因 C++11 失败，004b 成功；005 的判据因收敛措辞不同误判，005b 按原始日志和残差独立复核通过；006 完整闭环与 007 打包返回 0。不以 Allocation 总状态代替逐项证据。

本次详细证据见 [全 DCU 验收报告](gpu_closure_20261117/REPORT.md) 及该目录的 case/gpu_closure_verdict.json。远端可复用运行包 gpu_closure_1145823/gpu_native_runtime.tar.gz（44MiB），SHA256 **c98c4aafed78031bebeba96a399c3822dc73a05837bab00e57a0f0f97c316c3d**；需要保留 vendor_hygon.sqsh、vendor_python.tar.gz 和 CPU 控制层离线包。复现脚本 gpu_closure/scripts/replay.sbatch 已整理，未另跑第二次全闭环。

两原子 Si、20 步训练与短 MD 仅用于链路验收，不能据此认定势函数精度、长时间稳定性或调度性能收益。

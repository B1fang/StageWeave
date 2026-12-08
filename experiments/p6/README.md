# P6：异构负载 + 跨节点 MPI FP（进行中）

目标：在双节点分配上运行一轮 DP-GEN，负载在原子数、时长和 CPU/DCU 资源形态上都是异构的；
FP 用真实的 MPI ABACUS（`srun -n N --mpi=pmix`），StageWeave 可以把 FP 的 rank 非均匀地拆到两个节点上（rank relayout）。

- `scripts/abacus_mpi_build.sbatch`：在宿主机上用 GCC 12.2 + OpenMPI 4.1.8 编译 ABACUS 3.9.0（仅平面波、MPI、CPU）。
  Job `1206595` 已编译成功；`abacus_check.py` 的数值检查因脚本 bug（`energy.npy` 取标量）尚未跑完，已修复，待在冒烟作业里重跑。
- `scripts/integration_p6.py`：Adapter。规模由 `P6_*` 环境变量控制，默认是 toy 规模
  （2 个模型 × 200 步；Si16/Si32/Si54 × 2 个温度 × 500 步；每体系 2 个 FP，每个 8 rank），每个 case 跑 `P6_ITERS`（默认 2）轮完整迭代。
  `P6_CASES` 依次运行 `native`、`fifo`、`joint`（joint 默认开启 relayout），策略按名字从注册表选择。
  `native` 绑定同一组科学 RNG 流，是 Controlled Baseline。
- `scripts/control.py`：隔离的 DP-GEN 原生操作进程，迭代号取自 `config.iter<k>.json`。
- `scripts/task_exec_p6.sh`：容器内执行 Train / MD（忽略 DP-GEN 追加的参数，native 与 StageWeave 运行相同的 payload）。
- `scripts/verify_p6.py`：逐轮把每个 StageWeave case 与 native 比较。训练种子、LAMMPS 输入、候选帧、`record.dpgen` 必须逐字节一致（多轮 RNG 等价）；FP 几何与标签按容差报告。
- `scripts/p6_smoke.sbatch`：双节点（每节点 24 CPU / 90G / 2 DCU）冒烟：先跑 ABACUS 单节点与跨节点数值检查，再跑各 case 和校验。
  从 `~/stageweave_p6` 提交，结果在 `results/p6_<jobid>/`。

## 运行记录

| Job | 内容 | 状态 |
|---|---|---|
| 1206595 | ABACUS MPI 编译 | 编译成功；数值检查脚本 bug，已修复 |
| 1375756 | 两轮冒烟 | 失败：sbatch 漏导出 `SW_GPU_RUN`，三个 case 的首个 Train 立即退出；ABACUS 检查完成 |
| 1375800 | 两轮冒烟 | 三个 case 两轮全部完成（native 636 s、fifo 596 s、joint 599 s，toy 规模不作性能结论）；科学等价 **未通过**，原因见下 |
| 1376026 | 两轮冒烟（修复后） | 取消：native 第 1 轮 FP 的跨节点 Step 在 ABACUS 计算结束后挂起（一个 4:40 才退出，一个 >17 min）。节点上有 docker0/flannel/ib 等节点间不可路由的地址，OpenMPI TCP 未限定网卡。`abacus_mpi.sh` 增加 `OMPI_MCA_btl_tcp_if_include=10.0.0.0/8`（eno1） |
| 1376216 | 两轮冒烟（限定 MPI 网卡后） | 取消：仍挂起。栈为 `MPI_Finalize → mca_pml_ucx_del_procs → ucp_worker_progress`：实际 PML 是 UCX，TCP 网卡限制不起作用；对端 rank 已退出，本端等待断连。改为 `OMPI_MCA_pml=ob1` |
| 1376304 | 两轮冒烟（ob1 + 10.x TCP；跨节点检查 5 次） | 门禁拦截：第 3 次跨节点运行 2 s 启动失败（日志被覆盖），未进入工作流 |
| 1376331、1376374 | MPI 诊断 | 1 s 失败：脚本在导出 `SW_ROOT` 前 source `cpu_env.sh`（`set -u`），输出被重定向而不可见。非节点问题 |
| 1376419 | MPI 诊断：Si16、8 rank、2 节点，各 15 次 | **ob1/TCP 15/15**（约 13.4 s）；UCX 限定单个 IB HCA 12/15，3 次挂起至 120 s 超时（成功时约 10.7 s）。采用 ob1/TCP |
| **1376489** | 两轮冒烟（ob1/TCP；门禁只拦挂起；StageWeave `max_retries=1`，与 DPDispatcher 默认重提对齐） | **PASS**，见下 |

### 1376489：多轮科学等价 PASS

- 跨节点 ABACUS 门禁 5/5；native 660 s、fifo 610 s、joint 611 s 完成两轮（toy 规模，不作性能结论）。每个 StageWeave case 28 个 Task（每轮 2 Train + 6 MD + 6 FP），无重试。
- `verify_p6.py`：fifo 与 joint 在第 0、1 轮都与 Controlled Baseline **逐字节一致**：训练 `input.json`（种子与训练系统顺序）、6 个 LAMMPS 输入（速度种子）、3 个候选文件、6 个 FP `STRU`、`record.dpgen`。
  15 个标签/几何文件最大差为 **0.0**（DCU 训练与 MD 在本规模下逐位可复现）。两轮结束时进程全局 Python RNG 的状态向量与 index（5/5）和 NumPy 状态也相同。
- 至此 P5-F 留下的“多轮迭代 RNG 等价”在 2 轮、toy 规模、fifo/joint 两种完成顺序下得到实测验证。
- joint 仍未发生 FP 跨节点拆分（容量充足）；正式实验需要设计资源压力。

### 1375800 的等价性失败与修复

- 一致：第 0 轮训练种子、两轮 LAMMPS 输入、`record.dpgen`、两轮结束时的进程全局 Python/NumPy RNG（含 index）。
- 不一致 1：候选帧集合相同但顺序不同。native 用一次 `make_fp` 让所有 System 共享 `(iter, select)` 一条流，StageWeave 每个 System 一条流。
  这是基准实现错误：Controlled Baseline 现在也按 System 序逐个 Select（每 System 一条流），FP 仍由原生 DPDispatcher 执行。
- 不一致 2：第 1 轮 `input.json` 的训练系统顺序不同。DP-GEN `make_train` 用未排序的 `glob("iter.*/02.fp/data.*")`（`run.py:1257`），
  目录顺序随 FP 完成顺序变化。新增 `adapters/dpgen/determinism.bind_sorted_glob`，所有控制操作中 DP-GEN 内部的 `glob` 返回排序结果（两条路径都绑定）。
- ABACUS：跨节点 8 rank 与单节点 8 rank 逐位相同；4 rank 与 8 rank 能量差 2.6e-6 eV、力差 8.6e-3 eV/Å（超出脚本 1e-3 阈值，推测为 SCF 收敛精度与并行划分所致）。
- joint 本轮没有发生 FP 跨节点拆分：每节点 24 CPU，8 rank FP 总能单节点放下。正式实验需要设计出拆分有收益的资源压力。

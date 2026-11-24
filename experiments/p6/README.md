# P6：异构负载 + 跨节点 MPI FP（进行中）

目标：在双节点分配上运行一轮 DP-GEN，负载在原子数、时长和 CPU/DCU 资源形态上都是异构的；
FP 用真实的 MPI ABACUS（`srun -n N --mpi=pmix`），StageWeave 可以把 FP 的 rank 非均匀地拆到两个节点上（rank relayout）。

- `scripts/abacus_mpi_build.sbatch`：在宿主机上用 GCC 12.2 + OpenMPI 4.1.8 编译 ABACUS 3.9.0（仅平面波、MPI、CPU）。
  Job `1206595` 已编译成功；`abacus_check.py` 的数值检查因脚本 bug（`energy.npy` 取标量）尚未跑完，已修复，待在冒烟作业里重跑。
- `scripts/integration_p6.py`：Adapter。规模由 `P6_*` 环境变量控制，默认是 toy 规模
  （2 个模型 × 200 步；Si16/Si32/Si54 × 2 个温度 × 500 步；每体系 2 个 FP，每个 8 rank）。
  `P6_CASES` 依次运行 `native`、`fifo`、`joint`（joint 默认开启 relayout），策略按名字从注册表选择。

尚缺：`control.py`、`task_exec_p6.sh` 和冒烟 sbatch；集群目录为 `~/stageweave_p6`。

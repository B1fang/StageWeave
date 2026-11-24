# 曙光计算节点验证 — 2026-11-16

> 此文是早期基础验证快照。后续已跑通完整 CPU 应用闭环和异构共置，当前结论见 [总报告](../DP-GEN_on_Sugon_Feasibility_Report.md)。

本轮确认了同一 Slurm Allocation 内两个独立 CPU Step 可以并发运行；DCU 的 HIP 基础编译与内核运行通过。DP-GEN 完整应用链路仍未通过验收。

| 作业 | 节点 | 结果 |
| --- | --- | --- |
| 1135741 | f11r2n20 | FAILED 1:0，两个 CPU Step 串行；每个 Step 继承全部 8GB 作业内存 |
| 1135760 | f11r2n14 | COMPLETED 0:0，显式限制 Step 内存后 CPU 并发通过；HIP 内核通过 |
| 1135772 | 未分配 | 因 AssocGrpGRES 排队，主动取消本测试作业以尝试 CPU-only 请求；未执行 |
| 1135788 | f11r3n04 | COMPLETED 0:0，显式 PMIx 两 Rank Allreduce 和 LAMMPS `-h` 均通过 |

1135760 的两个 CPU Step 分别绑定 `[32,33]` 和 `[34,35]`，运行窗口重叠 8.000063827 秒，JobID 和主机相同、StepID 不同，各进程记录了独立的 Slurm cgroup 路径。记账显示各 Step 为 2 CPU、2GB 内存。这里只验证正常任务的绑定和并发，没有做越界访问或强制隔离逃逸测试，也没有验证多节点扩展。

第一轮中两个 Step 均请求了 2 CPU，但因未设置 Step 内存，各自占用完整 8GB 内存并依次使用同一 CPU 集合。修正为 `srun --exclusive --exact -n1 -c2 --mem=2G --gres=none --cpu-bind=cores` 后成功。这说明 Sub-Scheduler 必须同时管理 CPU、内存及 GRES，单独指定 `--exact` 不足以保证任务并发。

1135760 的 DCU Step 申请 1 张 DCU：`rocm-smi` 成功，HIP 枚举到 1 个设备，报告 `BW/gfx936:sramecc+:xnack-`。使用 DTK 26.04 的 hipcc 编译极小内核，实际启动后同步、拷回结果 `42`，所有检查成功。这个结果证明该节点的基础 HIP 链路可用，不证明 DeePMD 支持该设备，也不代表异构应用共置或性能验证。

同一作业中的 LAMMPS `-h` 返回 1，日志显示默认 srun 启动未接通 OpenMPI 的 PMI 接口，失败发生于 MPI_Init。顶层作业 COMPLETED 不能掩盖这一单项失败。

后续作业 1135788 使用 `srun --mpi=pmix`，两 Rank 均报告 `size=2 sum=1 expected=1`，通信测试返回 0；相同启动方式下 LAMMPS `-h` 返回 0。因此本次 MPI 启动问题已通过用户级启动参数解决，无需重编译 MPI。该结果仅验证单节点两 Rank，不验证跨节点互连。

成功取回的 LAMMPS 帮助报告版本为 29 Aug 2024 Update 2，GPU API 为 HIP；内置 pair style 列表没有 `deepmd`，也未列出 `plugin` 命令。该可执行文件在此次环境中尚未提供可用的 DeepMD 接口，不能用于声称 Model Devi 已具备。应继续寻找其他安装或准备匹配版本构建，不把普通 GPU LAMMPS 成功当作 DP-GEN 链路完整。

平台还拒绝了不申请 DCU 的作业，返回 `QOSMinGRES`。因此当前分区需要至少 1 张 DCU 的 Allocation；其内部 CPU Step 可以使用 `--gres=none`。配额排队和应用运行失败应分别处理，无需据此要求修改集群全局配置。

原始 JSON、日志及 allocation 快照位于各 `job_*` 子目录；调度器记账另存于本目录。未更改 Perfbench 代码、作业或结果，未安装软件或修改系统配置。

结论：调度基础子项（正常 CPU Step 的并发和不相交绑定）通过，DCU/HIP 和单节点 MPI 基础测试通过。DeePMD 训练/推理、LAMMPS DeepMD 接口、FP 实算仍未通过，P0 整体保持 UNVERIFIED。CPU/DCU 应用共置未测试，不能把顺序运行的 CPU 与 HIP 测试算作 P1 通过。CPU-only Allocation 的 QoS 限制与内存 Step 请求规则已纳入调度约束。

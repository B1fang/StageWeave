# P5-D 冻结记录

P5-D 的多节点 MPI 执行能力已冻结，后续 P5-E/P5-F 不再修改其放置算法、
PMIx 启动方式或节点资源账本。

| 能力 | 证据 | 结论 |
|---|---|---|
| 双节点 2+2 Rank | Slurm Job `1197960` | PASS |
| 双节点非均匀 1+3 Rank | Slurm Job `1198060` | PASS |
| 单一 MPI World / PMIx | 两个 Job 的 `srun` Step、LAMMPS MPI grid | PASS |
| 每组件 `--chdir` 与文件 Staging | `results/p5d_1198060` 的 `transfer.json`、Step 日志 | PASS |
| Ledger 预留与实际 2/6 CPU 回收 | `rank_mapping.json`、`transfer.json`、最终 ledger | PASS |
| 20 步 LAMMPS 科学结果 | 1198060 对 1197960 的 `data.final` 比较，784 个值 `max_abs=0` | PASS |

Job `1198001` 暴露的首个 `--chdir` 缺陷已经修复；它不是冻结证据。P5-D
冻结后，Runtime 仍可以修复命令保真和文件契约，但不能改变已验证的 MPI
Rank 总数、PMIx 机制或 Placement 语义。

## P5-E 的边界

DP-GEN `make_submission()` 是 Adapter 输入边界。Stage/Submission 的
`number_node/cpu_per_node/gpu_per_node/group_size/para_deg` 保存在
`execution.stage_budget` 和 `resource_context` 中；只有显式、经过模板校验
的 Launcher 命令才能产生 Task 级 Rank/CPU 拓扑。Scheduler 不从 CPU 预算、
`group_size` 或 `para_deg` 猜测 MPI Rank。

Train、MD、FP 的完整原始命令、WorkDir 和 Forward/Backward 文件都保存在
TaskSpec 的 `contract.scientific` 和 `contract` 中。复合 Train/Restart/Freeze
命令保持一个原子 Task；Runtime 通过独立 payload script 执行完整命令，避免
外层重拼接重定向改变 Shell 语义。

## 尚未通过的项目

P5-D 的通过不等于 P5-E/F 通过。需要新的小规模 DP-GEN 回归确认：

1. Train、MD、FP 三阶段 TaskSpec 的实际资源来源和 Runtime 请求一致；
2. 复合命令、Restart、Freeze 和文件 staging 在新 Runtime 中保持科学语义；
3. 多轮 Python `random` 状态索引差异得到解释或被限制在明确的科学等价边界；
4. 8.1 GiB 共享镜像不再被每个作业重复复制。

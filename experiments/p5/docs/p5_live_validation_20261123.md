# P5 三阶段接口曙光实测汇总（2026-11-23）

本轮通过 `zzeshell.scnet.cn:65032` 登录到 `zz-login01`，分区为
`hx1hdnormal01`。没有修改 Adapter、Scheduler 或 Runtime；仅提交了小规模
验证作业，并保留失败证据。

## 已完成的有效科学证据

已完成的 Job `1188637`（两节点、16 CPU、40 GiB、2 DCU）执行了真实的
2 Train → 4 MD → Select → 2 FP → `post_fp` 闭环：

- Train 两个 Task 成功，实际 Task 时长约 80.6 s 和 82.0 s；
- MD 四个 Task 成功，实际 Task 时长约 58.4–58.8 s；
- FP 两个 ABACUS Task 成功，实际 Task 时长约 5.4 s 和 10.7 s；
- `candidate`、FP 输入、标签和 `record.dpgen` 与 native reference 一致；
- 能量、力、virial 在 `1e-8` 容差内一致；NumPy RNG 一致；
- Python `random` 的 MT 向量一致，但内部 index 为 native=2、StageWeave=17，
  因此不能宣称 Python RNG 完全等价。

本地复核命令：

```bash
PYTHONPATH=provisioning/site:. \
  python3 stageweave_p5/scripts/verify_p5e.py \
  stageweave_p5/results/p5e_1188637
```

## 本轮新提交的作业

| Job | 内容 | 结果 | 原因 |
|---|---|---|---|
| 1197870 | P5-D 两节点碎片资源 MPI Task | FAIL | 从 `stageweave_p5` 子目录提交，脚本拼出重复路径，未进入 Runtime |
| 1197877 | 单节点文件 staging smoke | FAIL | Step 退出 0，但复合 shell payload 未加引号，重定向把 `;` 拆到外层，`marker.out` 为空 |
| 1197884 | 修正提交路径后的 P5-D | FAIL | 账本和 2 节点 Placement 正确，但测试 Task 使用 `launcher='mpi'`，旧映射生成 `--mpi=none` |
| 1197897 | 使用 `launcher='srun'` 的 P5-D | FAIL | 真实 Step 已生成 `--mpi=pmix`、2 节点、2 ranks/node、2 CPU/rank；LAMMPS 初始化后 `MPI_ABORT`，无科学输出 |
| 1197889 | 修正版直接文件 smoke | FAIL | Step 返回 0，但原始 shell 命令的外层重定向语义仍导致回收文件为空 |
| 1197910 | 完整 P5-E 重跑 | FAIL | 复制 8.1 GiB vendor 镜像时 `No space left on device`，未进入 Train |
| 1197942 | 清理后再次排队的 P5-E | CANCELLED | 预计启动时间数天后，未启动即取消，避免遗留重复作业 |
| 1197960 | 补齐 Forward 文件契约后的 P5-D | PASS | 2 节点、4 MPI ranks 的 LAMMPS 完成 20 步并正确回收 |

## 资源与执行结论

Job `1197897` 的 `transfer.json` 证明 Runtime 在资源层面生成了正确的
跨节点请求：

```text
nodes=f12r1n02,f12r1n03
ntasks-per-node=2
cpus-per-task=2
mem=8192M per node
mpi=pmix
gres=none
```

资源账本也正确记录了每节点 4 CPU / 8 GiB 的碎片预留，且未出现超分。
这次失败表面上表现为 MPI `MPI_ABORT`，但根因不是跨节点通信：失败的
staged WorkDir 中没有 `in.lammps`。当 LAMMPS 在 MPI World 已建立后找不到
输入文件时，rank 0 调用 `MPI_Abort`，因此只留下 OpenMPI 的通用 Abort 信息。
原测试 TaskSpec 使用了空的 `contract`，没有声明 `forward_files`；成功的
旧 Job 使用 native WorkDir，输入文件天然存在，掩盖了这个问题。

补齐 `forward_files=['in.lammps']` 和输出回收契约后，Job `1197960` 的
真实日志显示：

```text
1 by 2 by 2 MPI processor grid
Loop time of ... on 4 procs for 20 steps
```

该作业的 2 个 occupier Step、1 个跨节点 MPI Step 和 batch Step 全部
`COMPLETED`，最终两节点的 CPU、内存、DCU reservation 均为零。因此，
**曙光当前环境可以运行跨节点 MPI Task；本次 Abort 是文件 staging 契约
错误，不是跨节点能力缺失。**

Job `1197889` 暴露了更直接的 Runtime 保真问题：对
`original_only` 的复合命令直接拼接 stdout/stderr 重定向时，没有把原命令
作为一个整体引用。后续实现必须先执行受控 WorkDir 中的原始 shell 语义，
再进行日志重定向，不能把复合命令交给外层 shell 重新解析。

## 清理

已删除本轮失败 P5-E 作业产生的未完成镜像目录，以及三个历史失败 P5-E
作业的 `shared_stage/vendor.sqsh` 副本；成功作业 `1188637` 的完整科学
结果和日志保留。P5-D 的小型失败日志和生命周期 JSON 保留用于诊断。

## 当前判定

- **Train → MD → Select → FP 科学闭环：PASS***：已有 Job `1188637`，但 Python RNG index 差异仍需修复后才能称为完全等价。
- **TaskSpec 资源/Placement 账本：PASS**：Job `1197897` 的资源请求和账本记录可信。
- **复合 DP-GEN Task.command 的 Runtime 保真：FAIL**：需要修复外层 shell/日志重定向处理。
- **真实 4-rank 跨节点 LAMMPS：PASS**：Job `1197960` 修正文件契约后通过。
- **非均匀 1+3 Rank Placement：PASS**：Job `1198060` 的 rank→hostname 为
  `0→f13r2n15`、`1–3→f13r2n16`，两个异构 Step component 均完成。
- **非均匀任务科学结果：PASS**：20 步 LAMMPS，4 ranks，与 2+2 基线的
  `data.final` 数值数量相同，最大绝对误差为 0。
- **ABACUS CPU/DCU 新接口实测：CPU 依赖已有 P2/P5-E 证据，DCU 本轮未重新启动**。

因此当前可以继续 Adapter 设计和本地测试，但不能把本轮结果描述为
“三阶段接口已在新作业上全部通过”。

## P5-E/F 新版 Runtime 复核（2026-11-23）

本轮完成了本地执行保真修复并同步到曙光用户目录：复合 DP-GEN 命令通过
一次性 `payload.sh` 执行，三阶段捕获结果增加科学契约、资源预算和字段来源
元数据，8.1 GiB vendor 镜像改为项目级缓存。曙光本地控制面测试为 48/48
通过，DP-GEN/DPDispatcher 离线包导入也已补齐。

当时 `sbatch --test-only` 对所需两节点 P5-E 作业返回的首个启动时间为
2027-01-11；一节点覆盖请求也返回同一 priority 延迟。随后按用户要求提交
了真实作业，最终结果见下文 Job `1198426`。

## Job 1198426 后续结果

实际提交的 Job `1198426` 随后获得 Allocation 并完成新版闭环，前述
`--test-only` 预测没有成为实际启动时间。该作业使用节点
`f12r1n14,f12r2n20`，完成 2 Train、4 MD、2 动态 FP 和 `post_fp`，退出码
为 0。candidate、FP 输入、`record.dpgen` 一致，标签通过 `1e-8` 容差，
最终 Ledger 归零；Python `random` 的 MT 向量一致但内部 index 仍为
Native=2、StageWeave=17。

因此新版三阶段计算闭环已通过，Python `random` index 是 P5-F 的剩余科学
控制状态遗留项。

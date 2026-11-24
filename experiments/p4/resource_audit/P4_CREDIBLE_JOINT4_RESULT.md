# P4 可信 4-DCU Joint 回归结果

本报告记录唯一一次配置可信的 4-DCU Joint 回归：Slurm Job
`1187912`。本次没有继续提交重复作业。

## 配置门禁

`1187912` 的 `runtime_initialization.json` 同时记录并通过了以下检查：

| 项目 | 结果 |
|---|---|
| Slurm `ReqTRES` | `cpu=32, mem=80G, gres/dcu=4` |
| Slurm `AllocTRES` | `cpu=32, mem=80G, gres/dcu=4` |
| StageWeave 资源池 | 32 CPU / 81920 MiB / 4 DCU |
| Scheduler 类 | `JointScheduler` |
| 策略 | `joint` |
| Online ETA | 已启用，产生预测和误差记录 |
| 节点 | `f13r1n06` |
| 作业状态 | `COMPLETED`, 00:20:34 |

提交命令和运行时环境、`ReqTRES`/`AllocTRES`、源代码 SHA256 均保存在
[`credible_joint4_1187912/stageweave/runtime_initialization.json`](results/credible_joint4_1187912/stageweave/runtime_initialization.json)。

此前的 `1187822` 在 wrapper 执行权限处退出，`1187829` 在 FP wrapper 中错误调用
不存在的 `singularity` 处退出；二者均不作为性能结果。`1187912` 使用修正后的直接 FP
Job-Step wrapper 完成了同一科学闭环。

## 并发和调度证据

本次保存了 42 个 Task 的完整生命周期、1550 个调度 Epoch、ETA 记录和控制面 SQLite。
`task_started` 中的 `free_before` 是启动前剩余资源，`free_after`/旧字段 `free` 是启动
后的剩余资源，不能把后者当成 Allocation 总容量。

首轮 MD 释放时，32 个 MD Task 已就绪；首批选择集合为
`iter0.md.task.000.000000` 至 `iter0.md.task.000.000003` 四个 Task。生命周期重建得到：

- 完成 Task 数：Train 2、MD 32、FP 8；
- 最大同时运行 Task 数：4；
- 峰值 DCU 预留：4；
- 首轮四个 MD Task 均消耗 1 DCU，启动后账本按 3、2、1、0 DCU 递减；
- 没有证据表明本次 Joint 因资源池只初始化为 2 DCU，或因实例化成 FIFO 而少启动 Task。

调度日志保留在
[`credible_joint4_1187912/stageweave/`](results/credible_joint4_1187912/stageweave/)，包括
`lifecycle.jsonl`、`event_epochs.jsonl`、`eta_errors.jsonl` 和 `manager.sqlite`。

## 科学正确性

远端 `verify_p4.py` 返回 `passed: true`。原生参考和 StageWeave 均完成 Train → MD →
Select → FP，计数为 2 / 32 / 8，科学输出比较通过。RNG 核心状态全部相等；
`after_md` 字节级相等，`after_train`、`after_fp` 和 `final` 的序列化字节不同但核心
状态相等。验证原始结果见
[`scientific_verify.json`](results/credible_joint4_1187912/scientific_verify.json)。

## 时间结果

按纯计算 Task 区间（从首个 Task 启动到最后一个 Task 完成）统计，StageWeave Joint
为 **526.937 s**。历史已完成的 4-DCU FIFO 三次 Task 区间为 **526.818 s、530.353 s、
525.155 s**，均值 **527.442 s**。Joint 本次比该均值少约 **0.505 s（0.10%）**，单次结果
不能支持稳定的策略优劣结论。

按包含 Adapter 控制操作的 StageWeave 端到端口径，1187912 为 **544.883 s**；历史 FIFO
三次为 **544.495 s、548.056 s、543.418 s**，均值 **545.323 s**。两种口径都说明本次
可信 Joint 已恢复到与 FIFO 同一量级，不能再使用旧的约 980 s Joint 异常作为有效性能结论。

本次 Joint 的 Task 关键跨度为 Train 71.062 s、MD 421.958 s、FP 46.458 s；MD/FP
实际重叠 41.710 s。FP 注册到启动的等待分别为 System 0--7：38.727、0.417、23.281、
23.489、24.676、28.250、30.889、0.304 s。Task 时间线和分解见
[`P4_1170724_METRICS.md`](results/credible_joint4_1187912/P4_1170724_METRICS.md)。

## ETA 和资源审计

ETA 共记录 42 次观测：7 次冷启动、35 次在线 EMA 更新；整体 MAPE 约 27.3%，主要受
冷启动样本影响。该指标来自已完成 Task 的历史/在线更新，没有使用当前未完成 Task 的
真实耗时。

本次任务区间的 CPU/DCU/内存预留时间占比均为 **85.80%**，峰值为完整的
32 CPU / 81920 MiB / 4 DCU。资源审计是调度预留账本，不是 DCU 硬件利用率；本次没有
可用的 HCU 采样，因此不能把 Slurm GRES 预留占比解释为硬件计算利用率。审计原始结果在
[`resource_audit/resource_audit.json`](results/credible_joint4_1187912/resource_audit/resource_audit.json)。

历史 FIFO 的部分离线审计文件当时按默认 2-DCU 参数生成，不能用于和本次 4-DCU 预留占比
直接比较；这里只比较其已保存的 Task-span 时间，并明确保留这一限制。

## 结论

这次回归 **PASS（配置可信性、并发账本、科学闭环）**。它证明 4-DCU Joint 在真实
Allocation 内能启动四个并发 MD Task，且结果与原生参考一致。它没有证明 Joint 稳定优于
FIFO：当前只有一次可信 Joint 运行，且与历史 FIFO 的差异低于单次运行和口径差异的量级。
后续若继续做性能研究，应先固定统一的 Task-span/端到端计时口径，再决定是否需要重复
实验或修改调度算法。

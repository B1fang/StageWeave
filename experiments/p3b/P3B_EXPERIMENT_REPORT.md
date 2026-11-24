# P3-B 首轮调度策略实验报告

## 结论

P3-B 的 8 System × 4 MD Task 原生 DP-GEN 参考闭环通过，随后完成了 FIFO 和 ETA-LPT 各 **1 次**真实策略运行。两次运行均为 40 个 Task（32 MD + 8 CPU ABACUS FP），每个 Task 是独立 Slurm Job Step；科学结果与参考一致。按用户调整，本轮不再把取消的重复作业计入样本，也不据此宣称统计显著的性能优势。

- 原生参考：32 个 MD、8 个 FP，`accepted.json` 已生成。
- FIFO：40/40 成功，作业 `1162568`，子工作流 Makespan **1002.53 s**。
- ETA-LPT：40/40 成功，作业 `1162627`，子工作流 Makespan **1026.77 s**。
- LPT 相对 FIFO 本次观测慢 **24.25 s（2.42%）**；这是单次小样本结果，不是普遍结论。
- 两次策略运行的 MD 输入、model_devi、候选、FP 输入、标签、RNG、record 和下一轮训练输入均通过严格比较。

## 参考与门禁

参考使用 DP-GEN 原生 `make/run/post` 和 DPDispatcher 生成 32 个真实 MD Task（8 个 system、4 个温度）和 8 个真实 CPU ABACUS FP Task。参考先于策略执行；策略任务的 `input.lammps` 与参考逐字节一致。参考输出检查了所有 MD 的有限 model_devi、Loop time，FP 的 CPU 标识、有限标签和 record/训练输入文件存在性。

两种策略都满足：每个 Manager 数据库有 40 个 succeeded Task；每个 Scope 的四个 MD 成员成功后才触发对应 Select/FP 注册；FP 以动态 Scope 方式进入 Manager，未预生成全部 FP 节点。

## ETA Predictor

预测器只在构造时读取已闭合的 P3-A 历史 `task_summary.json`，按 Task 类型、请求 CPU/DCU 和静态输入规模归一化。当前运行的未完成 Task 不进入初始模型；Task 完成后才追加 `eta_errors.jsonl` 并更新后续预测。

| 策略 | ETA误差记录 | 冷启动 | 平均绝对百分比误差 |
|---|---:|---:|---:|
| FIFO | 40 | 3 | 40.21% |
| ETA-LPT | 40 | 3 | 40.91% |

误差按 `abs(predicted-actual)/actual` 计算，actual 是 Runtime 从启动到回收的任务生命周期时间，包含 Step/回收轮询；它不是纯内核执行时间。三次冷启动来自历史中没有同类 FP/资源组合的初始观测，后续任务使用在线更新模型。

## 调度和资源观测

| 指标 | FIFO | ETA-LPT |
|---|---:|---:|
| Task 生命周期 Makespan | 1002.53 s | 1026.77 s |
| 文件准备累计 | 2.71 s | 2.70 s |
| Step结束后回收/校验累计 | 17.03 s | 16.71 s |
| CPU采样平均（任务样本平均） | 约0.98 cores | 约0.98 cores |
| DCU利用率采样平均* | 约0.28% | 约0.25% |
| FP注册相对首Task启动 | 129.50, 252.75, 370.47, 489.51, 608.56, 727.36, 846.33, 964.47 s | 132.85, 259.56, 381.31, 502.42, 624.77, 746.30, 867.02, 988.43 s |

*DCU 数值来自平台监视器在各 Task 逻辑设备样本上的聚合；DCU 监视器按采样时刻记录，不能等价为每个 Job Step 的硬件计数器平均。原始 `gpu_timeseries.jsonl`、Step GRES、CPU affinity 和 cgroup 元数据均保留。CPU 采样是每任务应用监视样本的平均，不是 Allocation 利用率。

FIFO 和 LPT 都允许并发：单节点容量固定 16 CPU / 40 GiB / 2 DCU，每个 MD 请求 4 CPU/8 GiB/1 DCU，每个 FP 请求 4 CPU/8 GiB/0 DCU。LPT 只改 Ready Task 的预测时长降序排序；Adapter 的 Scope、Select、RNG、FP 发布逻辑未改。

## 实现边界和修复记录

新增 `taskbridge/strategy.py`（离线/在线 ETA 与冷启动记录）和 `LPTScheduler`；原 `DependencyManager`、Adapter 和 Runtime 的科学依赖协议保持不变。FIFO 增加可选 ETA 观测钩子。首个合并 Allocation 中发现并修复了 FIFO 回收路径缺失顶层 `started` 字段的问题；该 Allocation 的 FIFO 部分结果作废，完整参考数据保留。修复后 FIFO `1162568` 和 LPT `1162627` 各自独立通过。

最初提交的 FIFO2/FIFO3/LPT2/LPT3 因用户要求改为单次策略实验而取消，未计入任何统计。没有用取消任务或未完成任务填充样本。

本轮只验证调度机制和科学等价性，不证明 LPT 的普遍收益、稳定收益或 Makespan 优化；也未执行完整下一轮训练，只准备训练输入。崩溃恢复、exactly-once、多节点和其他 Workflow 仍不在范围内。

## 证据与复现

- [原生参考、FIFO、LPT完整归档](artifacts/p3b_results.tar.gz)，SHA256 `05e437f81b1ed5c0152bcb508a87364e17975f8ea8eb3bc1ad1637cc44abb1a2`。
- [一次性严格核对脚本](scripts/verify_once.py) 已在本地运行并通过。
- 每个案例保留 `manager.sqlite`、`lifecycle.jsonl`、`adapter_events.jsonl`、每 Task `transfer.json`/`step.json`、ETA 误差、科学输出和 RNG。远端原始目录：`/public/home/scnethpc26111/stageweave_p3b/run_1162362`、`run_1162568`、`run_1162627`。
- 本地 10 项控制面/契约/FIFO/ETA 测试通过。

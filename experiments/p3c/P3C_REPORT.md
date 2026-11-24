# StageWeave P3-C 首轮联合规则调度

## 工作负载范围说明

本报告的“8 System × 4 MD”指原生 DP-GEN 控制逻辑驱动的单轮 Model Devi → Select → FP → `post_fp` → 下一轮训练输入准备。MD 和 FP 是真实 Slurm Task；Select、RNG、`post_model_devi`、`post_fp`、`make_train` 和 `record.dpgen` 使用 DP-GEN 原生函数。

本轮没有把 DeePMD Train 作为 StageWeave Task 实际启动：初始模型复用了已通过验证的 `frozen_model.pth`，末尾只生成并核对下一轮训练输入，没有执行 `run_train`/实际训练计算。因此，这不是从零开始的完整 Train → Model Devi → FP → Train DP-GEN 主动学习实验；它验证的是调度器接管真实 MD/FP Task 时的科学控制和依赖语义。

## 当前结果

完整 8 System × 4 MD 工作负载已完成 12 次真实 Slurm 作业：FIFO、ETA-LPT、DAG-aware、Joint 各 3 次。每次 40/40 Task 成功，统一参考核对通过。

| 策略 | 平均 Makespan (s) | 标准差 (s) | ETA 平均绝对百分比误差 | 首个 FP 平均释放 (s) |
|---|---:|---:|---:|---:|
| FIFO | 1006.34 | 3.18 | 40.60% | 129.90 |
| ETA-LPT | 1014.39 | 6.20 | 40.52% | 130.14 |
| DAG-aware | 1003.16 | 4.26 | 41.34% | 128.34 |
| Joint | 1162.05 | 4.64 | 39.81% | 954.65 |

Joint 的当前规则没有产生收益，且因为优先级/打包组合使 FP 释放显著拖后；这是真实负结果，不能把 Joint 宣称为优于 FIFO。DAG-aware 在本轮均值略低于 FIFO，但差异仅为单轮小规模研究结果。

Offline-only ETA 消融已提交为 `1166299–1166302`，结果待完成后追加；当前未将其混入上表。

## 实现

- `taskbridge/rulebased.py`：`EMAPredictor`、`JointPriority`、`ResourcePacking`、`DAGAwareScheduler`、`JointScheduler`。
- EMA 只在 Task 完成后更新；初始值仅来自 P3-B 已闭合历史。
- Priority 读取 System 剩余 MD、Future Scope 屏障、Task ETA 和拖尾项。
- ResourcePacking 对 Ready 集合做多维 CPU/DCU/Memory 组合搜索，联合优化优先级和资源利用率，不是 FIFO First-Fit。
- 每个 Joint/DAG epoch 记录 DAG 版本、Ready、ETA、理由、资源快照、选中/跳过和实际启动结果。

## 验证

本地 15 项测试全部通过。Joint 真实 Smoke Test `1163071` 通过：2 个真实 P3-A MD Task、2 个并发独立 Step、274 个 epoch、两个 Task 均成功。

12 个主矩阵作业全部 `COMPLETED/0`，每次生成 `accepted.json`。远端严格比较确认每个案例的 32 个 MD 输入/数值、8 个 FP 输入/标签、RNG 检查点、`record.dpgen` 和下一轮训练输入与原生参考一致。

## 解释和限制

本轮资源固定为单节点 16 CPU / 40 GiB / 2 DCU，MD 4 CPU/1 DCU，FP 4 CPU/0 DCU，非抢占式。CPU/DCU 采样和原始 Step/GRES/epoch 日志保留在远端各 `run_JOBID`。完整原始结果目录未全部下载到本地，远端保留：`/public/home/scnethpc26111/stageweave_p3b/run_1163105` 至 `run_1163116`。

Joint 的负结果暴露出当前优先级规则需要重新设计：Future Scope 的“屏障重要性”不能只体现在 Ready Task 分数，还要直接约束已释放 FP 的等待时间和资源打包机会。下一轮应先修正规则并用同一输入复验，不能直接进入学习策略。

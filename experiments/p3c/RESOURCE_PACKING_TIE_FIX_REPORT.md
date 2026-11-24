# P3-C ResourcePacking 平局修复

本次只修改 `taskbridge/rulebased.py` 的 `ResourcePacking` 平局处理，未修改 `JointPriority`、ETA、Adapter/Select/RNG、DAG Manager 或 Slurm Runtime。

本次回归的工作负载范围是 DP-GEN 原生控制逻辑下的真实 Model Devi → Select → FP → 下一轮训练输入准备。初始 `frozen_model.pth` 来自已验证的前序实验；没有在这三次回归中实际执行 DeePMD Train，也没有把 `run_train` 纳入 StageWeave 调度。因此“科学等价”结论覆盖 MD/FP、Select、RNG、标签、`record.dpgen` 和训练输入生成，不应解释为从零开始的完整 Train 闭环验证。

组合的原有目标仍为：

```text
value = sum(priority) + 0.1 * resource_utility + 0.001 * task_count
```

只有候选组合的 `value` 在 `1e-9` 容差内相等时，才比较候选在当前 Ready Queue 中的 rank 元组（例如 `(0, 1)`）。Task ID 和递归搜索顺序没有进入目标或平局判断。搜索实现保留了可变遍历顺序的回归入口，以验证遍历顺序不会改变结果。

## 本地验证

`PYTHONPATH=provisioning/site:$PYTHONPATH python3 -m unittest discover -s taskbridge/tests -v`：18/18 通过。

新增测试覆盖：

- 32 个等 Priority MD、2 DCU 容量选择 Ready rank `(0, 1)`，即 `S0-MD0`、`S0-MD1`；
- include-first / exclude-first 两种组合枚举顺序得到同一选择；
- Priority 明显不同时由主目标决定；
- CPU、DCU、Memory 三维容量约束保持满足。

## 旧日志离线重放

使用原始 Joint 作业 `1163114` 的首个 `scheduling_epoch`（32 个 Ready Task、每个 Priority、容量快照和旧选择均完整保存）重建候选组合。结果为：

| 项目 | 修复前 | 修复后 |
|---|---|---|
| 选择 | `iter0.md.task.007.000002`, `iter0.md.task.007.000003` | `iter0.md.task.000.000000`, `iter0.md.task.000.000001` |
| Ready rank | `(30, 31)` | `(0, 1)` |
| Priority sum | 6.041666666666667 | 6.041666666666667 |
| Resource utility | 1.9 | 1.9 |
| 联合目标 | 6.233666666666667 | 6.233666666666667 |

重放输入为 [joint_1163114_epoch1.json](replay/joint_1163114_epoch1.json)，输出为 [joint_1163114_epoch1_replay.json](replay/joint_1163114_epoch1_replay.json)。本次日志足以重建候选集合和目标值，没有使用缺失数据或模拟耗时。

## 曙光真实 Slurm 回归

使用相同的 8 System × 4 MD、单节点 16 CPU / 40 GiB / 2 DCU、原生 DP-GEN 输入和原 Adapter/Runtime，提交了 3 次 Joint 回归：`1166835`、`1166836`、`1166837`。三次均 `COMPLETED`，每次 `40/40` Task 成功。

严格科学等价验证通过：32 个 MD 输入和数值、8 个 FP 输入和 ABACUS 标签、`rng.after_md.pkl`、`rng.after_selection.pkl`、`rng.after_fp.pkl`、`rng.final.pkl`、`record.dpgen` 以及下一轮训练输入均与 `run_1162362/native_reference` 一致。验证脚本输出保存在远端 `scripts/verify_tie_fix.py`，三次结果均 `scientific_equal=true`。

修复后三次首轮选择均为 `S0-MD0/S0-MD1`。以每次首个 MD 完成为零点，三次平均时间线如下：

| System | 最后 MD 完成 (s) | FP 注册 (s) | FP 启动 (s) |
|---:|---:|---:|---:|
| 0 | 0.000 | 10.746 | 11.290 |
| 1 | 122.720 | 133.469 | 134.011 |
| 2 | 242.801 | 253.671 | 254.217 |
| 3 | 362.118 | 372.939 | 373.478 |
| 4 | 482.477 | 493.257 | 493.796 |
| 5 | 601.894 | 612.711 | 613.249 |
| 6 | 720.867 | 731.698 | 732.233 |
| 7 | 840.147 | 850.900 | 851.442 |

任务执行跨度均值为 `1009.15 s`（标准差 `7.09 s`），Adapter 从首次 operation 到 finalize 完成的端到端跨度均值为 `1033.21 s`。ETA MAPE 均值为 `40.70%`，每次有 3 个冷启动样本。原始生命周期、Adapter 事件、ETA 误差、SQLite、RNG/record 和 transfer/step 元数据均已保留在 `tie_fix/`；完整计算目录仍保留在曙光：

```text
/public/home/scnethpc26111/stageweave_p3b/run_1166835/joint_1
/public/home/scnethpc26111/stageweave_p3b/run_1166836/joint_2
/public/home/scnethpc26111/stageweave_p3b/run_1166837/joint_3
```

本次验证证明了平局处理修复改变了首轮选择并消除了 S7 先占用两张 DCU 的确定性偏置；它没有预设或证明 Joint 必然优于 FIFO。策略收益仍需在相同测量口径下另行比较。

# P7：找出策略差异 → 指导调度算法设计

目标：先构造一个能让调度策略拉开差距的实验，再用差距的来源决定下一步要设计的调度算法。

方法：**先离线、后上集群**。`taskbridge.simulation` 在虚拟时钟上运行生产代码（引擎、策略、NodeLedger、DependencyManager/DynamicGraph），只把执行替换成标定过的耗时模型；Adapter 的控制操作按实际情况串行阻塞调度循环。在仿真里扫描负载与分配形态，挑出差异大且稳健的场景，再上曙光实测，验证仿真的预测。

## 脚本

- `scripts/dpgen_sim.py`：DP-GEN 工作流仿真（每轮 Train → MD.system<s> → Select → FP.system<s> → post_fp）、耗时模型 `CostModel`、原型策略 `critical_path`。
- `scripts/sweep.py`：场景 × 策略 × 5 个噪声种子（对数正态 σ=0.15），输出 `results/sweep.json`。
- `scripts/fp_calib.py`、`fp_calib.sbatch`：在曙光上标定 FP 耗时模型（Si16–Si128，8/16 rank，单节点 vs 均分两节点）。

## 耗时模型标定（P6 Job 1376489）

| 项 | 实测 | 模型 |
|---|---|---|
| Train（200 步） | 75.6–77.0 s | 76.5 s |
| MD（500 步，16/32/54 原子） | 53.7–64.8 s，与原子数基本无关（容器启动主导） | 55 s |
| FP（8 rank，单节点） | Si16 6 s、Si32 22 s、Si54 75 s | 6·(n/16)^2.08 |
| rank 扩展 | Si16 np4 12.8 s vs np8 8.3 s | Amdahl，串行比例 0.10 |
| 跨节点惩罚（ob1/TCP） | 未直接测 | 1.25（待 `fp_calib` 校正） |
| Adapter 控制操作 | 每次约 4.7 s，串行阻塞 | 4.7 s |

仿真复现：P6 toy 负载 fifo 598.9 s（实测 608 s，误差 < 2%）；fifo 与 joint 无差别，与实测一致。

## 仿真结论（`results/sweep.json`，5 种子均值，相对 fifo）

| 场景 | fifo | joint+relayout | critical_path | critical_path+relayout |
|---|---|---|---|---|
| A toy（P6） | 629 s | +0% | −14% | −14% |
| B 异构，CPU 充足（2×32 CPU，2 DCU） | 1706 s | +5.5% | −13% | −7% |
| C CPU 紧张（2×24 CPU，2 DCU） | 2552 s | −15.5% | −15% | **−27%** |
| D DCU 充足（2×32 CPU，8 DCU） | 1583 s | +6% | −9% | −7% |
| E FP 主导（24 rank FP） | 3956 s | −1% | −9% | −15% |

`dag_priority` 与 `joint`（不开 relayout）在所有场景都在 fifo 的 ±3% 以内；EMA 与 oracle 预测相差至多约 3%。

1. **H1：下游代价感知。** 选择 MD 时，引擎看不到它解锁的 FP 的代价（FP 在 Select 之后才存在）。按 `eta + attrs.downstream_s` 排序（最长剩余路径优先）在所有场景下稳定提升 9–15%，与跨节点惩罚无关。
2. **H2：relayout 需要代价感知的“拆分 vs 等待”决策。** 当前规则是“单节点放不下就立即拆分”：CPU 紧张时收益很大（C −27%，惩罚为 1.5 时仍有 −22%），CPU 充足时反而变差（B 在惩罚 1.5 时 +3.8%，joint+relayout 达 +11.6%）。
3. Adapter 控制操作占 toy makespan 的 19%；把它设为 0，toy 上还能再缩短约 18%（基础设施方向）。

## 发现并修复的问题

- `relayout='free'` 原先只放开每节点布局，节点数仍固定为 TaskSpec 的 `nodes`。P6 的 FP 命令是 `srun -n 8`（nodes=1），**所以 P6 joint 的 relayout 实际上不可能跨节点**。现在 `free` 同时放开节点数（`scheduling/placement.py`），并有回归测试；`MultiNodeSlurmRuntime` 对这种任务的真实跨节点启动还要在集群上验证。

## 下一步

1. `fp_calib`（Job 1376807）校正大体系 FP 耗时与跨节点惩罚，用校正后的模型重跑 sweep。
2. 设计 H2 的拆分决策：比较“现在拆分并承担惩罚”与“等单节点空出来”的预计完成时间（运行中任务的 ETA 已知）。
3. 在曙光上实测 C 类场景：fifo、joint+relayout、critical_path、critical_path+relayout（+ H2），验证仿真预测。

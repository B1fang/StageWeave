# P5-F 最后正确性边界审计

本轮没有重新提交科学作业。使用 Job `1198426` 的保存状态和本地 DP-GEN
0.14.0/DPDispatcher 1.1.0 路径做控制面审计。

## Python RNG 边界

现有检查点给出的 Python `random` index 为：

| 边界 | Native | StageWeave |
|---|---:|---:|
| `after_make_train` | 12 | 12 |
| `after_train` | 2 | 6 |
| `after_md` | 5 | 5 |
| Native `after_make_fp` / Stage `after_select_0` | 17 | 10 |
| Stage `after_select_1` / `after_selection` | — | 17 |
| `after_fp` | 2 | 17 |

因此第一次可观测差异出现在 **Train submission 完成边界**：
`make_train` 之后两条路径相同，Train Task 提交/捕获之后出现 `12 → 2`
与 `12 → 6`。Model Deviation 生成后两条路径再次回到 index 5，说明这
不是模型或 MD 科学输入差异。

最终差异来自 FP 控制粒度：Native 一次 `make_fp` 为全部系统生成并提交
FP Tasks；StageWeave 按 System 逐个执行 Select 并捕获 FP。DPDispatcher 的
`generate_jobs()` 在 `submission.py:811-813` 内执行 `random.seed(42)` 和
`random.shuffle()`，所以不同的提交集合大小和调用次数会产生不同的全局
Python RNG index，即使候选、标签和 `record.dpgen` 仍然一致。

本轮增加了观察式 `taskbridge.rngtrace.trace_submissions()`，只记录
`make_submission`、`generate_jobs` 前后的 index 和状态向量摘要，不修改 RNG。
没有用强制写回 index 的方式伪造 exactly-once 语义。当前结论是：科学输出
等价已通过，Python 全局 RNG exact equivalence 仍为 **OPEN**；后续应决定
是否把 DPDispatcher Job 分组副作用隔离到独立 RNG，或把 Adapter 的系统级
Select 与原生批量 FP 生成统一为同一控制粒度。

源码交叉检查确认这不是只存在于审计脚本中的状态差异。DP-GEN
0.14.0 `dpgen/generator/run.py` 在 `run_train` 路径的 1355--1364 行使用
全局 `random.randrange()` 生成训练种子，在 3873--3876 行对 FP 候选列表
调用全局 `random.shuffle()`；LAMMPS 生成器还在
`dpgen/generator/lib/lammps.py:186,191` 使用全局 `random.randrange()`。
DPDispatcher 1.1.0 `dpdispatcher/submission.py:811--813` 在
`Submission.generate_jobs()` 中执行 `random.seed(42)` 和
`random.shuffle()`。因此改变提交批次/调用次数确实可能影响后续 DP-GEN
科学任务生成；目前没有证据可以把 index 差异降级为无影响的实现细节。
这项影响分析不改变任何 RNG 状态，也没有宣称多轮 exact equivalence。

## 真实 DP-GEN MD Task 的 Rank Relayout 开关

本地测试直接走 `capture_tasks()` 和 DP-GEN `run_model_devi()`，将用户命令
规范化为显式：

```text
srun -N2 -n4 -c2 --mpi=pmix lmp -in input.lammps
```

DP-GEN 生成的 Restart 分支被 Adapter 解析为 `total_ranks=4`、
`cpus_per_rank=2`、`rank_relayout_supported=true`。

- OFF：`rank_relayout_enabled=false`，`PlacementRequest.total_resources=None`，
  只接受原始每节点 2 Rank × 2 CPU 的基准布局；
- ON：通过 `set_rank_relayout(task, True)` 显式打开，PlacementRequest 保留
  总资源并允许 Ledger 搜索 1+3 等合法非均匀布局；
- 未声明能力的 Train/FP/opaque Task 打开 ON 会被拒绝；
- Scheduler 不改变 `total_ranks=4`。

本地控制面回归目前为 **51/51 PASS**。这一项证明了真实 DP-GEN
`run_model_devi()` 输出经过 Adapter 后的 ON/OFF 语义；尚未再次占用 DCU
验证具体 LAMMPS Task 的 ON/OFF 科学运行结果。P5-D 的通用 1+3 LAMMPS
运行证据仍由 Job `1198060` 提供。

## 计算节点收尾作业状态

为补齐上述最后一条证据，提交了唯一的两节点真实验收作业 `1198799`。
它取得了完整的 `ReqTRES/AllocTRES=cpu=16,mem=40G,node=2,gres/dcu=2`
Allocation，但在实验脚本执行前因批处理环境漏导出既有 `SW_ROOT`，被
`cpu_env.sh` 的 `set -u` 终止；该失败原因属于作业脚本环境配置，不属于
MPI、Adapter 或科学计算失败。

修正环境变量后重新提交 `1198824`，请求和实验内容不变。目前该作业仍为
`PENDING (Priority)`，尚未产生计算节点日志，因此真实 DP-GEN Task 的
ON/OFF 计算节点验收仍是 **OPEN**，不能用 `1198060` 的通用 LAMMPS 证据
替代。不得将这两个作业标记为 ON/OFF PASS，直到出现实际的 OFF 准入结果、
ON 的 1+3 Rank 映射、LAMMPS 20 步输出和最终 Ledger 归零记录。

随后发现 `1198824` 已实际取得 Allocation 后运行 22 秒；其失败 traceback
明确是旧持久化 capture 缺少新加入的 `rank_relayout_supported` 字段，验收
脚本未补回 Adapter provenance，仍不是计算后端失败。脚本已修正并提交
`1199030`；该作业当前再次处于 `PENDING (Priority)`，尚未产生计算日志，
所以本报告仍保持 OPEN 判定。

后续真实执行记录已经完成核心 ON/OFF 验收：Job `1199434` 使用真实 DP-GEN
MD WorkDir，在 CPU 碎片 `2/6` 下得到 OFF=`admitted=false`，ON 选择
`2/6` CPU、总 MPI World=4，异构 Step 两个组件均完成，LAMMPS 输出通过，
最终两节点 Ledger 全部归零。该结果可判定 Placement/Runtime/科学执行为
PASS。为补充每个 `SLURM_PROCID` 的实际 hostname，`1199459` 因节点环境
缺少可加载的库失败，`1199569` 因固定复验节点长期 Pending 后取消；因此
Rank→Hostname 文件证据仍 OPEN，不能用组件资源账单替代。

## RNG Provider 实现状态

已新增 `taskbridge/scientific_rng.py` 与 `taskbridge/dpgen_rng.py`：Adapter
可以按 `(iteration, stage[, system_id])` 派生独立 Python RNG，并只在已审计
的 DP-GEN 模块引用范围内临时绑定；DPDispatcher 和进程全局 `random` 不会
被接管。另提供显式的模块局部 NumPy Generator 绑定，用于
`shuffle_poscar` 等 `default_rng()` 路径。

这组原语的控制面单元测试通过；尚未把它们接入历史 P5-E 的 Native/StageWeave
双进程驱动，也没有据此宣称 RNG exact equivalence。下一步需要在真实
`make_train`、MD 生成和按 System Select 调用边界分别包裹，再做 Controlled
Baseline 与 StageWeave 的两轮科学回归。

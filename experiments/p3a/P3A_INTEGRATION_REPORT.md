# P3-A 真实环境端到端集成验收

**PASS：四项验收全部通过。** 2026-11-18在曙光`hx1hdnormal01`、节点`f12r1n19`、Allocation **1160474**实际运行。Slurm最终状态`COMPLETED / 0:0`，总占用17分12秒，16 CPU / 40 GiB / 2 DCU。本报告不宣称性能优化收益。

- [x] Adapter→Manager→FIFO→Slurm Runtime完整执行，每个实际计算Task独立Job Step。
- [x] 同system两个MD Task分别调度，完整Scope成功后才Select，FP动态注册并调度。
- [x] MD/FP真实计算重叠，原生候选、标签、训练输入、RNG与record一致。
- [x] 保留生命周期、动态DAG事件、资源分配、原始日志、时间线和复现代码。

## 实验结果

| 验证 | 实际计算 | Job Step | 结果 |
|---|---|---|---|
| T1 | 1个LAMMPS DeepMD/DCU MD | `.0` | PASS：契约文件准备/回收，原生目录科学输出检查成功 |
| T2 | 同system 2个MD，随后1个CPU ABACUS FP | `.1`、`.2`、`.3` | PASS：第二个MD先完成，不能提前完成Scope；两个均成功后才Select并发布FP |
| T3 | 2个system，各2个MD；Select后各1个FP；post_fp及下一轮训练输入 | `.10`—`.15` | PASS：动态Task数4→5→6，真实异构重叠及原生对照一致 |
| 独立原生参考 | 相同4 MD + 2 FP | `.4`—`.9` | 原生DPDispatcher执行，作为本次科学对照 |

前缀均为`1160474`。StageWeave独立执行10个真实Task，原生参考额外6个；全部Step成功，未用模拟求解替代。全部MD加载两份GPU模型，FP为CPU ABACUS。初始委员会与数据来自P0/P2，**本轮范围是MD→Select→FP→post_fp→下一轮两个训练输入准备，不包含重新执行初始/下一轮训练**。

### 动态重叠证据

以下以T3首Task启动为0秒，数值来自原始Step/应用日志：

| Task | Step | 计算区间（秒） | CPU绑定 | 物理DCU |
|---|---|---:|---|---|
| MD S0 T0 | `.10` | 45.105—57.682 | 112–115 | 5 |
| MD S0 T1 | `.11` | 44.395—57.020 | 96–99 | 6 |
| MD S1 T0 | `.12` | 100.959—239.191 | 112–115 | 5 |
| MD S1 T1 | `.13` | 102.823—252.468 | 96–99 | 6 |
| FP S0 | `.14` | 77.857—164.467 | 100–103 | 无 |
| FP S1 | `.15` | 274.523—312.673 | 96–99 | 无 |

FP S0于约70.693秒启动Task/71.031秒进入Step，当时S1两个MD仍在执行；与MD S1 T0的**计算区间交集63.508秒**。LAMMPS边界使用原生Loop time并锚定输出观测时间；ABACUS使用SCF迭代打印耗时之和，排除初始化，存在输出缓冲及显示精度误差。该值不等同于高精度设备内核追踪，但原始Step与应用区间共同确认了真实并发。

T2的Manager事件为：成员T1成功seq1→成员T0成功seq2→MD Scope完成seq3→FP成功seq5→FP Scope完成seq7。T3同样通过每个成员成功事件早于Scope完成事件的检查。FP S0完成不是Select S1的依赖；两者控制边界只由system完成、原生Select/RNG顺序决定。本次S1较长，实际FP S0自然先于S1完成，不把此特定时间顺序误认为控制串行依赖。

![T3真实时间线及动态Task数](figures/p3a_task_timeline.png)

### 科学一致性

`verify.py`在真实环境执行并通过，原始归档下载后又本地独立复验通过：

- 原生参考与T3的4份MD输入逐字节一致，model_devi数值满足`atol=1e-8, rtol=1e-7`。
- candidate.shuffled报告、所选POSCAR与FP INPUT逐字节一致。
- 两份真实FP的coords/cells/energies/forces/virials最大绝对差**全部为0**；回收训练数据同样通过数值比较。
- 下一轮两模型完整`input.json`对象一致，包括三个数据集的顺序及batch设置。
- MD完整提交后、全部Select后、FP完整提交后及final的Python/NumPy RNG检查点逐字节一致；`record.dpgen`逐字节一致。
- 每个成功Task都检查backward契约及科学输出：MD最终步/完整轨迹/有限值/两GPU模型，FP CPU设备标识/SCF收敛/完整有限标签。进程退出0不足以触发成功。

训练数据顺序使用**本次新原生参考实际产生的顺序**显式保存并在原型原生make_train枚举时遵守，校验集合完整。该顺序是本次对照实验的外部科学控制契约，不能推广为任意独立运行天然确定的原生文件系统枚举顺序。

## 实现与隔离

通用Manager保持原实现。`taskbridge/slurm.py`新增FIFO与SlurmRuntime；`scripts/integration.py`维护DP-GEN科学状态，`control.py`隔离运行原生make/run/post及捕获。实际捕获原生Task，不将整个run_model_devi/run_fp当成单Task。

FIFO按SQLite任务插入顺序选Ready Task，跳过暂时不满足空闲配额的请求，支持并发；本轮每Task 4 CPU / 8 GiB，MD额外1 DCU。每个Task启动独立`srun --exclusive --exact --mpi=none --cpu-bind=cores`，CPU FP显式`--gres=none`且禁用设备可见性。并发Step实际CPU集合互斥，MD物理`SLURM_STEP_GPUS`互斥；T3各Step有效memory cgroup上限均8 GiB。Slurm分配实际核/设备，FIFO维护节点配额，不伪称自行指定了某张物理卡。

Runtime每Task独立staging，父目录common files、子目录forward files，解引用链接，保留相对模型关系；完成后严格回收所有backward匹配项，再由Adapter科学校验。当前支持单节点共享文件系统和相对子路径/通配符契约，缺失项失败。复用已验证Singularity/DTK环境；**无Docker、root、系统修改、显式/dev设备绑定，未引入MPI ABI混用**。原型Task命令为容器内计算入口，外层Runtime唯一启动srun，不嵌套旧E3的含srun包装。

依赖表示为“sealed Scope成功→持久事件→Adapter原生Select→动态发布新Task”，不是预生成所有FP。Manager不解释RNG/原子结构；Adapter保存system游标、事件cursor、科学操作日志与RNG文件。FP尚未产生时没有Manager节点；未给已经满足的依赖补写伪执行边。动态图证据须结合Manager SQLite/snapshots与Adapter事件阅读。

## 管理成本与限制

10个StageWeave Task的输入准备累计0.668秒；Step结束后的轮询/回收/校验合计6.432秒，**不是纯文件复制耗时**。T3首Task启动至最后Task回收313.246秒，尚不包括前置计划/捕获及后置finalize。T3八个科学控制子进程操作累计40.182秒，包括Python/依赖初始化，不视为纯调度成本。初始化明显，当前未做性能优化或稳定收益结论。

本地9项控制/捕获/文件契约/FIFO测试通过；不与16个真实求解Task混作计算证据。原生未关闭cur_job.json的ResourceWarning仍保留，未修改公共DP-GEN包。

本次仅正常路径。SQLite幂等发布与科学状态快照**不代表跨科学文件/数据库exactly-once保证**；崩溃恢复、重复科学操作、外部Step重认领、多控制器、多节点/其他Workflow尚未验收。仍以源码SHA固定DP-GEN 0.14.0/DPDispatcher 1.1.0的generate_jobs RNG兼容逻辑，不泛化到其他版本。

## 证据与复现

- [独立验收JSON](results/run_1160474/P3A_VERDICT.json)、[最终Slurm账单](results/run_1160474/accounting_final.txt)、[本地复验日志](results/local_verification.log)。
- [任务统计](results/run_1160474/task_summary.json)、[生命周期CSV](results/run_1160474/task_lifecycle.csv)、[控制操作成本](results/run_1160474/control_operation_costs.json)。
- 每个T1/T2/T3目录含`manager.sqlite`、`lifecycle.jsonl`、`adapter_events.jsonl`、`adapter_state.json`及每Task的Step/文件传输证据；原生参考和全部科学文件一并保留。
- [原始完整归档](artifacts/p3a_run_1160474.tar.gz)，SHA256 `b4942f7ec62c015089484126c0e02efd8dd4ab41a5aa0b79bedf2fa3c7047393`。
- [实际执行源码快照](artifacts/p3a_execution_source.tar.gz)，SHA256 `5c79f96a8b2863051558265097a92b17cfb831228cfac5aa2181f693a2f4655a`。包含T1/T2初版，以及T3前增强观测/验收后的最终源码，时间说明见[实验协议](EXPERIMENT_PROTOCOL.md)。
- 操作说明见[README](README.md)。远端证据目录`/public/home/scnethpc26111/stageweave_p3a/run_1160474`；P0/P2未覆盖。

作业已释放。退出trap按本作业ID清理两个节点临时目录，其退出前记录占用合计10.643 GiB；保留约32 MiB原始科学证据及压缩归档，没有为释放少量空间删除科学结果。

**结论：在本次真实DP-GEN E3范围内，动态Adapter→通用Manager→独立并发FIFO→Slurm Runtime链路已获得实测验证，可以作为后续调度策略研究的运行基础。尚未证明更广泛Workflow、多节点或生产恢复能力；也不以本轮集成验收宣称Makespan优化收益。**

# StageWeave P2 可行性验证

**结论：DP-GEN具备通过跨Stage异构Task共置缩短Workflow Makespan的实际潜力。** 已实测证明独立Task共置收益，并在限定路径上证明保持科学计算结果与下一轮训练输入的跨Stage重叠；完整多迭代Workflow的稳定加速仍未实测。

| 实验 | 结果 | 依据 |
|---|---|---|
| E1资源互补性 | PASS | 6变体各3次，18个正式Task；CPU Train与DCU FP128形成稳定资源需求差异 |
| E2共置收益 | PASS | 3组合各3次配对，36个Task；输入/配额相同，54个E1/E2正式Task数值复核通过 |
| E3安全跨Stage重排 | PASS（限定范围及修复条件） | 原生与最终原型候选、标签、下一轮训练输入、RNG及record一致，真实计算重叠85.59秒 |

E2三组串行→共置平均完成时间：DCU Train+CPU FP为185.67→95.92秒（1.936×）；DCU MD+CPU FP为148.78→90.57秒（1.643×）；CPU Train+DCU FP128为178.69→102.62秒（1.741×）。最大单次正向计算耗时变化4.46%，不能据小样本认为无干扰。Train/MD在本规模DCU利用率低，不能将所有收益归因于典型GPU密集计算互补。

E3从同一模型检查点比较MD→FP→下一轮训练输入准备，原生参考324.90秒，最终原型305.18秒，观测缩短6.07%。原生基线保留Stage内部并行，原型仅提前释放完整system的FP，并保持全部标签汇总后的训练屏障。该结果只有一次且跨时段，不代表完整Workflow加速比。

首轮严格验收发现原生未排序glob导致下一轮训练数据顺序不同，故该轮未判PASS。最终原型显式保留本次原生参考的数据集次序，严格核对完整input.json，未将顺序忽略为集合；还保留DPDispatcher全局RNG副作用。008曾因控制器错误假设glob仅查询一次而退出，失败日志、数值输出与修正协议均保留。未改变FP筛选结果、使用不完整训练集或模拟计算。

源码分析支持：默认LAMMPS固定阈值路径的不同system可分别汇总，但共享RNG要求原生顺序；同system部分MD不能安全提前筛选。Train所需完整委员会及下一轮训练所需完整FP数据属于真实依赖。该结论未覆盖Calypso全局配额等分支。

仍待验证的假设：较大真实训练集/模型、更多system、多轮完整Workflow、通用依赖释放、共享硬件干扰模型与Makespan策略能否取得稳定收益。E2的Train+FP独立Task收益不证明它们在同一迭代中可合法重叠。当前只是机制原型，没有开发正式调度器。

环境：Slurm24.05.8，hx1hdnormal01，Allocation1146607，f12r1n08，16CPU/40GiB/2DCU；每计算Task4CPU/8GiB，DCU任务1卡，CPU任务GRES=none。复用P0/P1环境，通过Singularity运行，不使用root、Docker或修改系统配置；串行求解器与--mpi=none避免混用MPI ABI。CPU绑定、内存cgroup和物理DCU身份均有原始证据。未获得可用GB/s带宽指标。

作业于19:06正常结束（COMPLETED，0:0，1:56:16）。清理本作业/tmp运行副本共约10.64GiB，删除后检查通过；P0/P1运行包和科学结果保留。原始数据、全部校准/失败、配置、脚本、源码与复现说明均在本目录。

详见 [E1](E1_RESOURCE_COMPLEMENTARITY.md)、[E2](E2_COLOCATION_BENEFIT.md)、[E3](E3_CROSS_STAGE_FEASIBILITY.md)、[复现说明](REPRODUCE.md)。

归档已下载并校验SHA256（results/RAW_ARCHIVE_SHA256.json，3115条目）。超算共享盘另外清理了约119.81MiB的重复阶段压缩包与上传临时包；完整原始归档、历史输入包、科学结果和P0/P1仍保留。

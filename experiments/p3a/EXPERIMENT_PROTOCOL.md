# P3-A：真实端到端验证协议

目标是验证独立Task执行与动态DAG闭环，不比较调度收益。E3及P2结果只读复用，DependencyManager不重构。实际科学运算入口仍由原生DP-GEN生成，阶段控制保留原生Select/post函数。

资源：hx1hdnormal01，单节点16CPU、40GiB、2DCU，90分钟上限。每计算Task4CPU、8GiB；MD分配1DCU，ABACUS FP分配0DCU。FIFO按SQLite rowid注册顺序，允许跳过暂不能满足资源的Task、允许并发。Slurm分配实际CPU与DCU，Runtime记录每Step身份、CPU affinity与TRES。

- T1：一个Si32/1200步真实MD；验证捕获、Manager、FIFO、独立Step、forward/backward与科学输出。
- T2：同Si32 system两个温度（20/25K）MD，各1200步，分别独立Step。两个成功回收并检查后才能完成scope、调用原生Select；本实现还实际执行所释放的CPU FP，检查动态生产链路。
- T3：两个system，每system两个MD（20/25K）。system0 Si32/1200步，system1 应变Si16/24000步，dt=1e-5ps。每system原生FP上限1，CPU ABACUS 30Ry/Gamma/128bands/1e-6。所有参数在新运行的原生参考与Task级流程一致，不与旧E3的单MD/system算例混作对照。

初始模型复用P0已验证委员会，初始数据复用P2真实SCF data16。E3范围保持不变：MD→Select→FP→post_fp→下一轮两个训练input.json准备，本阶段不重新执行初始训练或下一轮训练，不验收势函数精度。

原生参考走原生DPDispatcher + E3已验证srun包装。Task级运行的machine command改为容器内部计算入口；原生DP-GEN仍生成LAMMPS restart分支、命令及文件清单，Runtime单独启动srun，禁止再次调用E3含srun的包装。

Runtime在独立stage父目录复制common files，子目录复制forward files（解除符号链接，保持../graph关系），成功退出后按每Task backward契约回收目录与文件。每项模式必须匹配；不静默忽略缺失项。随后Adapter检查MD最终步、所有预期轨迹、两模型GPU载入、有限数值；FP要求CPU设备标识、SCF收敛及完整有限标签。退出0不足以成功。

科学控制：完整MD原生generate_jobs计划保留RNG副作用；按原生system顺序Select。FP实际执行不影响下一个selector状态。全部FP汇总后，调用完整FP分组计划恢复原生RNG副作用，再原生post_fp/make_train。训练数据顺序从本次原生参考完整input.json显式记录，原型在make_train目录枚举时遵守该顺序，并逐项严格比较最终两个input.json，不以集合相等代替顺序相等。

Adapter状态以原子JSON快照与操作开始/完成事件保存；Manager任务、Scope、事件在SQLite。第一轮仅验证正常路径，不声明跨科学文件/SQLite事务的exactly-once、故障恢复或多控制器安全。

最终verify.py必须检查10个StageWeave独立Job Step（T1=1、T2=3、T3=6），无失败Task；同system两MD完成时间早于FP注册；原生候选报告/选中结构/输入、MD数值、FP标签、回收数据、训练输入、RNG、record一致，且T3有真实MD1/FP0计算区间重叠与CPU隔离。计算区间沿用P2原生日志方法，存在stdout缓冲及计时显示精度误差。未满足不得标PASS。

日志：manager.sqlite、lifecycle.jsonl（启动/完成/分配/graph_snapshot）、adapter_events.jsonl、adapter_state.json、runtime/Task/attempt/{step_spec,step,transfer}.json、srun.log、原生任务目录以及逐阶段控制日志。失败完整保留，结束清理节点运行包临时副本，P0/P1/P2及科学结果保留。

执行中增强的观测项：T1/T2通过后、T3启动前，为Step元数据补充memory cgroup各层限制及有效上限；验收增加并发Step的物理SLURM_STEP_GPUS互斥、CPU集合互斥和scope事件序号晚于所有成员成功事件。该变更不改求解命令、参数或调度决策，初版源码包与最终源码均保留。

本轮使用“Scope完成→Adapter控制操作→动态发布Task”的依赖表达：FP在scope事件前尚未生成，不预先放入Manager等待。Manager数据库保存集合成员与完成事件，Adapter保存科学控制依赖；不向通用Manager塞入RNG/Select知识，也不为已经满足的MD依赖补写伪造执行记录。显式depends_on接口的通用行为仍由本地测试覆盖。

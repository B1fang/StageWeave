# P2 实验配置与校准记录

远端独立目录 `/public/home/scnethpc26111/stageweave_p2`，固定 Allocation **1146607 / f12r1n08**，16 CPU / 40GiB / 2 DCU，2小时上限。P0/P1运行包、镜像和模型只读复用，未修改Perfbench、系统、驱动、Slurm或公共软件。使用Singularity默认设备挂载、宿主HYHAL只读挂载和项目可写hylog，无Docker/root，无显式/dev设备绑定。

每个应用Step固定4 CPU / 8GiB，DCU变体1张卡，CPU变体GRES=none；`srun --exclusive --exact --mpi=none --cpu-bind=cores`。显式单线程；不把4核配额当作4核实际使用。整个Allocation资源在serial/colocate之间保持不变。LAMMPS和ABACUS均单进程，不混用MPI ABI。

| 正式变体 | 输入与参数 | 画像来源 |
|---|---|---|
| Train DCU | Si16，se_e2_a，descriptor[16,32,64]、fitting[64,64,64]，batch2，固定seed，2000steps | 003b三次 |
| Train CPU | 与上述GPU Train相同训练输入和2000steps，通过设备可见性选择CPU | 003b rep2/3、003c补测 |
| MD DCU | Si16，真实P0/P1双模型DeepMD，1200steps，dt1e-5ps，20K NVE | 003三次 |
| FP CPU | Si32，PW/Gamma/30Ry/128bands，SCF阈值1e-6，最多80iterations | 003三次 |
| FP DCU | Si128，PW/Gamma/30Ry/512bands，其余同上 | 003b三次 |
| FP DCU短窗对照 | Si32/128bands，SCF仅约4.4秒，不作为稳定GPU密集画像 | 003三次 |

最终训练标签来自本次001校准的真实Si16 CPU/DCU收敛SCF，2帧、仅1个独立几何，见inputs/training_data_provenance.json。初始校准的周期复制标签不计正式训练结果；不同后端同一几何的两次求解也不声称独立统计样本。模型/数据仅用于机制验证，不验收物理精度。

采样：0.5秒/proc进程树CPU核当量、RSS sum；1秒hy-smi HCU利用率、memory use、VRAM。RSS可能重复统计共享页，CPU采样末段误差不超过一个周期，未包含监控进程自身。利用率为驱动报告，非SM occupancy。内存带宽未取得，系统范围perf读取被拒绝，未改权限。

计算区间：Train按原生日志Start to train→结束；MD按Loop time锚定输出时刻；FP为SCF迭代TIME/s之和。MD/FP时间区间有stdout缓冲及显示精度限制。另保留应用时间、Slurm Step端到端时间与整个组合端到端时间；计算区间并集不是剥离初始化后重新执行所得Makespan。

E1通过后才提交E2。E2三组：GPU Train+CPU FP、GPU MD+CPU FP、CPU Train+GPU FP128，各3次配对，rep1/3先serial、rep2先colocate。Task输入逐文件及共享训练数据SHA256核对，配额和命令一致；共置CPU集合必须不相交。

E3在E2正确性门禁通过后执行。两system的正常原生配置（Si32短MD1200步、1%应变Si16长MD24000步），同一已验证模型检查点恢复，原生基线允许MD内部并行和FP内部并行；原型仅提前释放完整system的FP。两种模式计算参数完全相同，无sleep延时制造并行。下一轮只准备完整训练输入，不声称在E3重新训练完成。

## 保留的校准与失败

| 阶段 | 情况与处理 |
|---|---|
| 资源申请 | 16CPU/64GiB被平台memory:CPU策略拒绝，改40GiB成功 |
| 001 | Si16/120步MD，约6.75秒loop；Si16 FP约15秒，确定需扩展 |
| 002 | 旧尺度重复，作为校准保留，不计正式E1 |
| 003 | MD扩到1200步、FP扩到Si32；GPU Train当时仍用派生标签，后被真实SCF标签训练替代 |
| 003b rep1 CPU | 20000-step过大pilot，测得约29秒/1000步后明确取消1146607.31，返回137；日志完整保留，不计有效重复 |
| 003b/003c | CPU正式回到2000steps、补足三次成功重复；GPU FP扩至Si128，约72秒SCF且DCU均值约64% |

E1 gate 003d已验证18个有效Task；取消pilot和短窗不足均单独记录，不能用Allocation总状态掩盖。节点/tmp临时环境将在会话退出时清理，原始结果保留。

## E3 实际修正历史

首轮005使用安装包原生make_train，006严格验收因data.000/data.001枚举顺序相反失败，不能算PASS。第二轮008在两个模式中仅对make_train查询历史FP数据目录时固定排序；selector、求解器、完整数据屏障和随机数状态协议不变。009同时比较两种模式和005原始未修复原生参考的完整训练input.json。先于复测记录的协议见E3_PROTOCOL_V2.json。

本Allocation不是整节点独占，只分配单节点16/128核、2/8卡。独立CPU集合与DCU隔离不等于完全排除节点带宽、存储及其他作业干扰。E2 n=3，E3每版n=1，均属机制可行性实验。

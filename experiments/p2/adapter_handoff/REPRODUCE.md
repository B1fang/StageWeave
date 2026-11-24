# 复现与证据使用

本次原始证据固定在 `results/run_1146607/`；报告的历史结果不等同于下述整理后的脚本已再次全量执行。不要把校准脚本003b中的历史20000-step压缩包覆盖到最终输入。

## 运行前提

曙光账号内保留P0/P1根 `/public/home/scnethpc26111/stageweave-p0-20261116`：vendor_hygon.sqsh、vendor_python.tar.gz、gpu_closure_1145823/gpu_native_runtime.tar.gz、cpu_runtime_v2.tar.gz、openbabel320.tar.gz、sqlite_runtime.tar.gz、runtime_env.sh、runtime_lib，以及gpu_closure_1145823/case的两模型检查点和赝势。P2复用已构建的LAMMPS/DeepMD/ABACUS，计算节点无需外网。

使用最终 `inputs/` 和 `scripts/`，按 inputs.sha256.json 校验；其中Train数据是本次真实SCF，不要重新执行prepare_inputs.py后遗漏make_actual_training_data.py。最稳妥的复现入口是归档中固定的最终inputs。原始试验中各Task的input.json、INPUT、input.lammps及执行脚本副本均保留。

## 新Allocation

在远端P2目录提交（此命令会真实申请16CPU/40GiB/2DCU）：

```bash
cd /public/home/scnethpc26111/stageweave_p2
sbatch scripts/session.sbatch
```

会话将运行包暂存到节点/tmp，检查镜像完整性；退出时清理本次/tmp。active_run.txt给出run目录。新会话不自动运行全部实验，按E1→E2→E3逐项提交和验收，避免遇到根本问题仍消耗资源。

计算节点侧入队示例（JOBID替换为新作业号）：

```bash
srun --jobid=JOBID --overlap --mpi=none -n1 -c1 --mem=1G bash -c '
  p2=/public/home/scnethpc26111/stageweave_p2
  cp "$p2/scripts/formal_e1.sh" "$p2/run_JOBID/queue/001.ready"
  mv "$p2/run_JOBID/queue/001.ready" "$p2/run_JOBID/queue/001.sh"
'
```

这样在计算节点侧创建最终文件名，避免共享存储跨节点名称缓存导致迟迟不可见。formal_e1.sh直接使用最终5个主要变体，各3次；它是整理后的复现脚本，未额外重跑本次已完成的实验。原始E1校准与补测分布请看EXPERIMENT_CONFIG.md。

E1验收后同法入队004_e2.sh；E2结束后入队004b_validate_e2.sh，使用analyze_e2.py与validate_e1_e2.py复核。当前汇总脚本保留原始试验目录布局；若采用全新formal_e1布局，资源汇总用summarize_profiles.py指定该目录，不能把旧run的E1记录混入新实验。

本次实际执行：E2门禁004b.exit=0后运行004c_two_gpu_probe.sh。两个真实GPU探测均成功，但原始检查脚本错误比较容器内逻辑编号，返回1；004d_validate_physical_dcu.sh复用原始探测结果，以不同UUID、PCI、Slurm物理设备号和CPU集合确认隔离。随后运行005r_e3.sh与006_validate_e3.sh；005r要求004b和004d成功，切换task_exec.e3.sh并将输出写入results/005，以转发原生LAMMPS启动/重启参数。初次005/005b仅因前置门禁退出，没有执行数值计算，原始exit记录保留。005c的门禁曾因队列字典序先于005r执行而退出，数值验证最终用相同脚本以006键入队，保留该次编排失败。E2执行期间的原脚本副本保留在results/004/executed_scripts。E3从相同已有训练检查点比较MD→FP→下一轮训练输入准备；它未覆盖初始训练前缀或完整多迭代工作流计时，不支持把其中子流程速度直接当作完整Workflow加速比。

完成后在计算节点侧touch新run目录的STOP，会话正常退出并释放Allocation。不要取消其他作业，不要删除P0/P1运行包或原始结果。

## 数据解释

- resources.jsonl：epoch秒、CPU核当量、RSS sum、应用进程树PID；不是节点总体CPU负载。
- gpu_timeseries.jsonl：驱动原始JSON返回、返回码、错误及采样时刻；只有分配给本Allocation的卡，DCU百分比不是带宽或SM occupancy。
- metadata.json：真实进程开始/结束、退出码、CPU affinity、设备掩码与cgroup。
- output_timestamps.jsonl：原始应用输出附接收时刻；MD/FP有缓冲和计时显示精度误差。
- Task输入SHA256、共享数据SHA256、两种模式一致性检查必须共同通过。
- correctness_e1_e2.json、e3_correctness.json为数值门禁，Slurm总作业0:0不代替逐Task验收。

失败和取消的pilot保留，不计有效重复。遇到共享盘实时追加文件的半行可延后读取；最终封闭归档按严格JSON解析，不静默丢弃损坏数据。

## E3 数据集次序修正复测

首轮005在006严格门禁失败，原因与修复见E3报告。先保留005作为未修复原生参考，再入队008_e3_deterministic_order.sh和009_validate_e3_v2.sh（队列键008、009）。008两个模式采用同一个仅用于make_train数据集枚举的确定性修复；其余数值任务、参数、选择器与RNG协议不变。009额外比对005/native_barrier原始训练input.json，不能省略此参考或将训练数据顺序比较改成集合比较。

010_cleanup_and_release.sh只在008/009都通过后执行，记录本作业两个/tmp目录大小与删除后不存在的检查，再创建STOP；它不删除共享结果、P0/P1运行包或其他作业目录。

最终有效原型入口为011_e3_order_fixed.sh，012_validate_e3_final.sh验收，013_cleanup_and_release.sh清理释放。011显式引用005/native_barrier作为已完成原生参考，并重跑全部原型数值任务。008因检查脚本错误预期glob只查询一次而失败（实际两次）；其完整数值输出及已生成训练输入保留。最终协议见E3_PROTOCOL_V3.json，不能将008当作完整成功运行。

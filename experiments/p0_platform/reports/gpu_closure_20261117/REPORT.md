# DP-GEN 全 DCU 最小闭环：PASS

2026-11-17，Allocation 1145823 / f11r2n20 / 8 CPU / 24GB / 1 DCU。

[机器可读判据](case/gpu_closure_verdict.json) 为 passed=true。迭代 0 的两模型训练、LAMMPS DeepMD 探索和 ABACUS GPU 标注全部成功，新增 1 帧投入迭代 1 两模型训练。record.dpgen 完成 0:0–8、1:0–2。训练均使用 cuda:0；实际闭环探索 HIP kernel launch 成功计数 2627、FP 6102。

控制层为 CPU，三类计算由单卡 DCU 执行，所有 Step 均在固定 Allocation 内。不是多卡并发性能测试。没有 Docker、root、驱动或 Slurm 管理配置修改，也未修改 Perfbench。

软件、修复和局限见[主报告](../DP-GEN_on_Sugon_Feasibility_Report.md)。results 下保留原始成功与失败任务；case 保留完整输入输出、模型、数据和轨迹；Slurm 记账在 final_accounting.txt。运行包与 evidence_archive.sha256 对应持久文件可用于追踪；清理记录在 cleanup 相关文件。

复用依赖：远端根 vendor_hygon.sqsh、vendor_python.tar.gz、cpu_runtime_v2.tar.gz、openbabel320.tar.gz、sqlite_runtime.tar.gz、runtime_lib 和运行脚本，另加本次 gpu_native_runtime.tar.gz。replay.sbatch 已整理并完成语法检查，未重新提交第二次完整工作流。

Allocation 最终 COMPLETED / 0:0，运行 29 分钟，资源已释放。节点 /tmp 中本次两个暂存目录共 12,114,312 KiB（约 11.55 GiB）已删除。共享盘中不完整的 cpu_runtime 残留（约 127 MiB）也已删除，完整包保留，见 cleanup_20261117.txt。共享 /public 的 90% 使用率属于文件系统总体，清理本项目不能保证消除整体容量压力。

证据归档 SHA256：e7a67f106a437f151d9de5135233065493cabc3220c4c7af5ecba36afe415723；运行包 SHA256：c98c4aafed78031bebeba96a399c3822dc73a05837bab00e57a0f0f97c316c3d。

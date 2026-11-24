# 2026-11-17 恢复验证

用户要求继续；SSH 新主连接 /tmp/stageweave-sugon-resume-20261117。

1145658：原生 HIP 成功；显式绑定 /dev/kfd、/dev/mkfd、/dev/dri 时，Singularity 3.7.3 和 Apptainer 1.3.4 内设备 open 返回 EACCES，HIP 100/0。顶层 COMPLETED 不代表各子项通过。

1145679：移除显式设备绑定，保留默认 /dev 挂载、宿主机 HYHAL 只读挂载和 Slurm 实际设备掩码后，Singularity 默认模式和 --userns 模式均通过 PyTorch HIP 双精度张量运算：BW gfx936，1 张设备，结果 690880。Slurm 设备 cgroup 对未分配设备的访问仍返回 EPERM，不修改系统隔离策略。

1145704：使用上述默认设备挂载方案，DeePMD 3.1.2 PyTorch 后端已训练 20 步并输出 checkpoint；冻结及两帧推理成功，最终 COMPLETED 0:0 / 2:55，整体通过。

没有使用 Docker 或 root；没有修改 Perfbench、驱动、设备权限或 Slurm 配置。

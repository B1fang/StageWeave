# P5-E / P5-F 执行状态

## 已完成

- P5-D 能力冻结：Job `1197960`（2+2）和 `1198060`（1+3）保持 PASS，
  不再修改 MPI Placement 基础设施。
- 三阶段捕获结果现在保留统一 TaskSpec 所需的 `scientific`、
  `resource_context`、`execution.provenance`、`task_request_source` 和
  DP-GEN 模板标识。Stage Budget 与 Task 级执行拓扑分开。
- MultiNodeSlurmRuntime 和单节点 step runner 使用一次性 payload script。
  原始复合 Shell 命令按完整字符串执行；Restart 分支仍在 staged WorkDir
  中选择，解析出的 MPI Launcher 不会被重复启动。
- Forward/Backward staging、Restart marker、每个异构 Step component 的
  `--chdir` 继续由原有 Runtime 管理。
- P5-E 脚本改为项目级缓存 vendor 镜像，避免每次作业复制 8.1 GiB。
- 本地测试 48/48 通过；曙光可运行环境中的执行解析、MultiNode 和 Slurm
  相关测试 32/32 通过；DP-GEN、DPDispatcher、DPData 导入成功。

## 真实计算状态

新版闭环已由 Slurm Job `1198426` 完成，实际 Allocation 为两节点
`f12r1n14,f12r2n20`、16 CPU、40 GiB、2 DCU。作业共生成并成功回收 8 个
独立 Job Step：2 Train、4 MD、2 动态 FP；`post_fp` 正常完成，作业退出码为
0，最终 Ledger 归零。

远程复核结果：候选和 FP 输入一致，`record.dpgen` 一致；能量、力、virial
标签均在 `1e-8` 容差内，NumPy RNG 一致。Python `random` 的 MT 向量一致但
内部 index 仍为 Native=2、StageWeave=17，因此 Python RNG 还不能宣称
exactly equal。这是当前唯一遗留的科学控制状态问题。

完整原始结果保留在曙光：
`/public/home/scnethpc26111/stageweave_p5/results/p5e_1198426`。

## 进入条件

下一次获得可运行的两节点 Allocation 后，只需执行一次短闭环，验收
Train/MD/FP 的 TaskSpec、复合命令、文件契约、资源账本和科学输出。不要在
队列预计长期 Pending 时重复提交。

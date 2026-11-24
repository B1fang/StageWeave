> 2026-11-17 更新：DeePMD DCU 训练、冻结、推理已补测通过，原 P0/P1 结果仍有效。当前结论见 ../DP-GEN_on_Sugon_Feasibility_Report.md。以下为此前进度快照。

> 已按用户要求暂停。CPU 闭环、基础调度及共置通过；后续 DeePMD DCU 测试未通过，当前结论请以 ../DP-GEN_on_Sugon_Feasibility_Report.md 为准。

# DP-GEN on Sugon — full validation progress

2026-11-16。用户授权完成全部验证；尚在继续 DeePMD 的 DCU 后端工作，不把 CPU 验证冒充 DCU 验证。

已完成的固定 Allocation：1135892，f11r2n19，4 CPU、12GB、1 DCU，最终 COMPLETED 0:0，运行 25:31，已主动结束并释放。连接复用 `/tmp/stageweave-sugon-p0-20261116-b5cf23e48fd44eb4bf6e05712eab959cbc791517`，SSH 前台主会话仍保持。

| 项目 | 真实结果 |
| --- | --- |
| FP 求解器 | 公共 ABACUS 3.9.0.2 Singularity 镜像在计算节点启动并完成两个 Si2 SCF，真实能量/力有限且收敛 |
| DeePMD CPU | 3.1.2，真实 FP 数据训练 20 步、冻结模型、对两帧执行推理均成功；精度未验收 |
| CPU/DCU 共置 | CPU DeePMD 训练与 DCU HIP LAMMPS lj/cut 同时成功；重叠 6.418785268 秒；CPU [48,49] / [50,51] |
| 设备可见性 | CPU Step --gres=none 枚举 0 DCU，DCU Step --gres=dcu:1 枚举 1 DCU |
| DP-GEN 闭环 | DP-GEN 0.14.0 → DPDispatcher 1.1.0 Shell/LocalContext → srun；两模型训练、DeepMD LAMMPS 探索、候选选择、ABACUS 标注、回收 1 新帧，并进入带新帧的下一轮训练 |
| 迭代记录 | record.dpgen 包含 (0,0)..(0,8) 及 (1,0)..(1,2)，workflow_verdict.json passed=true |
| 新标注几何 | 所选探索帧来自 MD 第 5 步，POSCAR 与 SCF 输出保留；DP-GEN 默认清理了原始 traj 链接目标 |
| 计算节点外网 | PyPI DNS 解析失败，curl 返回 6；已实际使用离线包运行 |
| DeePMD DCU | 当前 CPU 环境 TF 不支持 ROCm、torch.version.hip 为 null；继续准备海光官方镜像，不判 PASS |

环境补足均在独立用户目录和本次节点临时目录完成，未修改系统驱动、集群配置、公共镜像或 Perfbench。

遇到并保留了这些失败/限制：Step 未指定内存导致串行（已复测修正）；OpenMPI 默认启动接口不通（--mpi=pmix 已复测修正）；分区拒绝零 DCU Allocation；共享文件系统解包慢、跨节点 rename 名称缓存不及时；独立推理使用旧 SQLite Python DB-API 不兼容（项目内 pysqlite3-binary 兼容层后已成功）。仅预加载新 SQLite 动态库不足以修复旧 Python 扩展的编译期限制。

CPU 运行包：702MiB，SHA256 `2b9929bdb499e7b784c3444101c867756e8e989523449700793eaec38a6d2916`。源码/依赖版本及安装日志在工作区 `provisioning/`。运行时解包到 `/tmp/sw_p0_1135892/site`；共享目录中的 `cpu_runtime` 解包已中止且不完整，不应直接使用。持久化的 tar 包可在新 Allocation 中重新暂存。

证据包：`full_validation_1135892.tar.gz`，SHA256 `3e04eab5697bb5bd7c1305ea336da0bde1fc7b9dd14ac96b5315fb8755aab58d`，已取回并展开在本目录。原始成功/失败日志均保留，尤其 `004_train_colocate` 的共置成功不等于其中后续旧 DB-API 推理成功；成功推理证据位于 `006c_inference_backend`。

DCU 后端后续路线：官方海光公开镜像 `image.sourcefind.cn:5000/dcu/admin/base/custom:pytorch2.9.1-ubuntu22.04-dtk26.04-0130-py3.10-20260204-qwen3_5` 已确认可匿名获取 manifest（常规 Bearer token 交换，无私有凭据）。约 7.42GB 压缩层正在按 SHA256 校验下载；计划用 rootless umoci 解包与 SquashFS 创建可供已有 Singularity 3.7.3 执行的镜像，不运行 Docker。DeePMD 原版源码正在用官方构建开关关闭不匹配的预编译扩展，准备 PyTorch Python 后端的真实 GPU 训练/推理验证。

参考：[海光官方 PyTorch 适配仓库](https://github.com/HYGON-AI/pytorch-das)、[DeePMD 安装说明](https://docs.deepmodeling.com/projects/deepmd/en/stable/install/easy-install.html)、[Singularity 3.7 支持的镜像格式](https://docs.sylabs.io/guides/3.7/user-guide/cli/singularity_exec.html)。

# DeePMD DCU 后端补充验证（2026-11-17 已通过）

**最新结论：1145704 在 f11r2n19 完成 20 步 DCU 训练、冻结及两帧推理。证据见 [最终判据](resume_20261117/vendor_job_1145704/deepmd_dcu_verdict.json) 和 [Slurm 记账](resume_20261117/accounting_resume_20261117.txt)。使用默认设备挂载解决此前显式绑定造成的设备访问问题；不再处于暂停状态。以下保留准备过程及历史失败记录。**

目标是验证海光 BW/gfx936 上真实 DeePMD 训练与推理。CPU 闭环及 CPU/DCU 共置的既有通过结果见主报告。

使用公开海光 DTK 26.04 镜像，匿名拉取 OCI 后逐层校验，通过 rootless umoci 和 gzip SquashFS 转成 Singularity 可执行格式。未使用 Docker、root、驱动修改或 HSA_OVERRIDE_GFX_VERSION。

镜像 tag 中的 2.9.1 不能当作实际 PyTorch 版本：镜像内 version.py 为 2.9.0，__hcu_version__ 为 2.9.0+das.opt1.dtk2604，HIP 6.3.26024。运行结果仍需以计算节点 torch_smoke.json 为准。

DeePMD 3.1.2 源码使用官方构建开关关闭 TF 和 PyTorch 自定义 C++ 扩展，以原版 Python PyTorch 后端加载镜像自带海光 Torch；未改 vendor 源码。未压缩 se_e2_a 模型可走纯 Torch 路径；这条路径不证明 C++ LAMMPS GPU 接口可用，也不能将该 Python wheel 当作 LAMMPS GPU 插件。

预定判据：HIP 非空、枚举恰好一张 DCU、实际张量计算数值正确；DeePMD 真实 FP 帧训练 20 步并冻结；推理参数位于 cuda 设备、HIP synchronize 成功、能量/力/virial 有限、设备内存分配量大于零。PyTorch HIP 使用 cuda API 命名，不意味着运行在 NVIDIA CUDA 上。

镜像源与构建追溯在 provenance.json；本地镜像校验和在 image.sha256；Python 离线包 SHA256 为 ee33334785492fc4fb58f0b482896b8a990e5703707b2bfd9ea8cc33747b4f2f。脚本位于 ../../preflight/vendor_*.{sh,py,sbatch}。

镜像先复制到计算节点 /tmp，再核对完整 SHA256 后执行。登录节点全量校验因共享存储读取慢而中止，不计为成功校验；最终以作业内 image_integrity.txt 为准。

第一轮 1136729（f11r2n18，34 秒，FAILED 1:0）：镜像完整 SHA256 校验通过，但 Torch 导入缺少 librocm_smi64.so.2。镜像 /opt/hyhal 为空，DTK 随附用户态库位于 /opt/dtk/.hyhal；已显式加入 .hyhal/lib、.hyhal/lib64、.hyhal/rocm_smi/lib 后提交 1136786 复测。第一轮环境原文及哈希单独保留。

第二轮 1136786：Torch 已能导入，但设备初始化因缺少 libhydmi.so 而失败。按镜像随附 hydmi_env.sh 补充 .hyhal/hydm/lib 和 HYDMI_LIB 后继续复测。每轮失败均不计 PASS。

第三轮 1136829（f11r2n18，29 秒，FAILED 1:0）：补齐用户态库后仍返回 torch.cuda.is_available()=false，无缺库报错。后续根据 [xLLM 的海光部署文档](https://docs.xllm-ai.com/en/hardware/hygon_dcu/) 补充 /dev/mkfd 透传；第四轮 1136893 增加原生 HIP 设备枚举与容器运行时诊断，再次真机验证。

用户要求暂停，停止后续测试。最后作业 1136968 的原生 HIP 设备可见性通过，但容器 HIP 返回 100 / 0 设备；vendor_dtk 分支 Torch 报 /dev/urandom 打开失败，host_dtk 分支报 libmsgpackc.so.2 缺失。DCU 训练、冻结、推理均未取得通过结果。后续日志保留远端，未继续归档。

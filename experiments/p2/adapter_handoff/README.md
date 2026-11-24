# E3 原型 → DP-GEN Adapter 交接材料

这里收录已实测的最终v3源码、原生运行时源码副本与验证证据。不是新开发的Adapter，也不触发超算作业。先读原型，再读接入建议。

| 优先级 | 素材 | 阅读目的 |
|---|---|---|
| P0 | [原型逐段说明](PROTOTYPE_WALKTHROUGH.md) | 如何判定system完成、生成FP、合并与提交状态 |
| P0 | [最终driver](scripts/e3_driver_v3.py)、[worker](scripts/e3_native_worker_v3.py) | 已执行的控制逻辑与原生函数调用 |
| P0 | [E3原始报告](E3_CROSS_STAGE_FEASIBILITY.md) | 科学依赖边界、RNG、数据顺序及失败记录 |
| P0 | [v1→最终v3差异](prototype_v1_to_verified_v3.diff) | 检查点复用及数据枚举修复；不是对上游DP-GEN的Git补丁 |
| P1 | [调用链与接入建议](ADAPTER_INTEGRATION.md) | Task生成与执行分离的位置，可复用与待实现部分 |
| P1 | [严格验证器](scripts/validate_e3.py)、[验收入口](scripts/012_validate_e3_final.sh) | 实际断言、额外原生训练输入比较 |
| P1 | [验收结果](evidence/e3_correctness.json)、[时间线](figures/e3_execution_timelines.png) | 实测安全性与计算重叠 |

源码按实际文件SHA256固定，见SOURCE_MANIFEST.json；DP-GEN运行文件哈希为a4c322638e977816a461741921f1e28b249cf7ef3a0efdeb8d9aaa7158b78fe7。不要只凭包版本推断与其他安装的源码完全一致。

完整实验原始目录仍为 ../results/run_1146607/。本包是源码审阅包，不含7.6GB容器、全部轨迹、训练检查点及离线运行时；运行依赖与历史目录约束见REPRODUCE.md，不能将011入口当作通用一键Adapter示例。

已实测：固定双system、每system一个MD，CPU FP与DCU MD计算重叠85.59秒，原生参考324.90秒→最终原型305.18秒（跨时段n=1）。候选、标签、下一轮输入及控制状态核对通过。下一轮训练只生成输入，没有在E3中执行。原型不支持通用完成事件、崩溃恢复或任意分支。
